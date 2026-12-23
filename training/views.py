import re
from datetime import date, datetime, timedelta

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.urls import reverse

from .forms import SeanceForm
from .matchs import get_matchs
from .joueurs import POSTES, get_joueurs
from .models import Atelier, Seance, TableauTactique
import json
from .exercices import EXERCICES, PAR_ID
from .materiel import MATERIEL, materiel_affiche
from . import agent_tactique, regles
from utilisateurApp.roles import (   # droits d'accès centralisés (séances par équipe)
    equipe_de_l_entraineur, joueurs_convocables_ids, peut_planifier_seances, peut_voir_seances,
    seances_modifiables, seances_visibles,
)

# Taille de l'effectif pro (sert au calcul de la disponibilité)
EFFECTIF_TOTAL = 24   # valeur de secours si le module Joueurs est vide
# Objectif hebdomadaire de temps de terrain, en minutes (16h)
OBJECTIF_TERRAIN_MIN = 16 * 60

JOURS = ["LUN", "MAR", "MER", "JEU", "VEN", "SAM", "DIM"]
JOURS_LONGS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
        "août", "septembre", "octobre", "novembre", "décembre"]
MOIS_COURTS = ["Jan", "Fév", "Mar", "Avr", "Mai", "Juin", "Juil",
               "Août", "Sep", "Oct", "Nov", "Déc"]
COULEURS_ATELIER = ["green", "blue", "orange", "slate"]
TYPES_TRAVAIL = ("ENTRAINEMENT", "DECRASSAGE")
OBJECTIFS = dict(Seance.OBJECTIF_CHOICES)
OBJECTIFS_COURTS = {"TACTIQUE": "Tactique", "TECHNIQUE": "Technique", "PHYSIQUE": "Physique",
                    "FINITION": "Finition", "RECUPERATION": "Récup."}


def _lundi(jour):
    return jour - timedelta(days=jour.weekday())


def _semaine_demandee(request):
    """Lundi de la semaine affichée (?semaine=AAAA-MM-JJ, sinon semaine en cours)."""
    valeur = request.GET.get("semaine")
    if valeur:
        try:
            return _lundi(datetime.strptime(valeur, "%Y-%m-%d").date())
        except ValueError:
            pass
    return _lundi(date.today())


def _libelle_semaine(lundi):
    dimanche = lundi + timedelta(days=6)
    if lundi.month == dimanche.month:
        debut = f"{lundi.day}"
    elif lundi.year == dimanche.year:
        debut = f"{lundi.day} {MOIS[lundi.month - 1].upper()}"
    else:
        debut = f"{lundi.day} {MOIS[lundi.month - 1].upper()} {lundi.year}"
    return f"SEMAINE DU {debut} AU {dimanche.day} {MOIS[dimanche.month - 1].upper()} {dimanche.year}"


def _debut_saison(jour):
    """Une saison commence en juillet."""
    return jour.year if jour.month >= 7 else jour.year - 1


def _hm(minutes):
    h, m = divmod(int(minutes), 60)
    return f"{h}h {m:02d}m" if m else f"{h}h"


def _heure(t):
    return t.strftime("%H:%M") if t else ""


def _url_ajout(jour, type_seance=None):
    url = reverse("admin:training_seance_add") + f"?date={jour.isoformat()}"
    if type_seance:
        url += f"&type_seance={type_seance}"
    return url


def _carte_match(carte, jour, match):
    """Carte d'un jour de match (lecture seule : géré par le module Match)."""
    carte.update({
        "type": "match",
        "titre": match.adversaire,
        "horaire": _heure(match.heure) or "Horaire à venir",
        "lieu": match.lieu or "—",
        "competition": match.competition,
        "logo": match.adversaire_logo,
    })
    return carte


def _carte_jour(jour, seances, aujourdhui, match=None):
    """Construit la carte d'un jour du calendrier (match prioritaire sur les séances)."""
    carte = {
        "jour": JOURS[jour.weekday()],
        "date": f"{jour.day} {MOIS_COURTS[jour.month - 1]}",
        "iso": jour.isoformat(),
        "url_ajout": _url_ajout(jour),
        "autres": max(len(seances) - 1, 0),
        "aujourdhui": jour == aujourdhui,
        "passe": jour < aujourdhui,   # jour passé : on ne peut plus y programmer de séance
    }

    if match:
        return _carte_match(carte, jour, match)

    if not seances:
        carte["type"] = "libre"
        return carte

    seance = seances[0]
    carte.update({
        "titre": seance.titre,
        "horaire": (f"{_heure(seance.heure_debut)} – {_heure(seance.heure_fin)}"
                    if seance.heure_debut else "Horaire libre"),
        "joueurs": f"{seance.nb_joueurs} joueur{'s' if seance.nb_joueurs > 1 else ''}",
        "lieu": seance.terrain or "—",
        "pk": seance.pk,
        "objectif": seance.objectif,
        "objectif_label": OBJECTIFS_COURTS.get(seance.objectif, ""),
        "objectifs_jour": " ".join(sorted({x.objectif for x in seances})),   # pour le filtre
        "exercices": [i for i in seance.exercices or [] if i in PAR_ID],
        "url_modif": reverse("admin:training_seance_change", args=[seance.pk]),
        "url_suppr": reverse("admin:training_seance_delete", args=[seance.pk]),
    })

    carte["type"] = "repos" if seance.type_seance == "REPOS" else "seance"
    return carte


def _minutes(seances):
    return sum(s.duree_minutes() or 0 for s in seances if s.type_seance != "MATCH")


def _kpi(seances_semaine, seances_prec):
    minutes = _minutes(seances_semaine)
    delta = minutes - _minutes(seances_prec)

    travail = [s for s in seances_semaine if s.type_seance in TYPES_TRAVAIL]
    travail_prec = [s for s in seances_prec if s.type_seance in TYPES_TRAVAIL]
    rpe = sum(s.rpe for s in travail) / len(travail) if travail else None
    rpe_prec = sum(s.rpe for s in travail_prec) / len(travail_prec) if travail_prec else None
    effectif = len(get_joueurs()) or EFFECTIF_TOTAL   # effectif réel du module Joueurs
    dispo = min(max((s.nb_joueurs for s in travail), default=0), effectif)

    if rpe is None:
        charge = "Aucune séance"
    elif rpe >= 7:
        charge = "Charge Haute"
    elif rpe >= 5:
        charge = "Charge Modérée"
    else:
        charge = "Charge Faible"

    return {
        "terrain": _hm(minutes),
        "terrain_delta": ("+" if delta >= 0 else "−") + _hm(abs(delta)) + " vs S-1",
        "terrain_pct": min(100, round(minutes * 100 / OBJECTIF_TERRAIN_MIN)),
        "objectif": _hm(OBJECTIF_TERRAIN_MIN),
        "dispo_pct": f"{dispo * 100 / effectif:.1f}",
        "dispo": dispo,
        "effectif": effectif,
        "absents": effectif - dispo,
        "rpe": f"{rpe:.1f}" if rpe is not None else "–",
        "rpe_pct": round(rpe * 10) if rpe is not None else 0,
        "rpe_prec": f"{rpe_prec:.1f}" if rpe_prec is not None else "–",
        "charge": charge,
    }


def _prochain_match(aujourdhui):
    matchs = get_matchs(date_debut=aujourdhui)
    if not matchs:
        return None
    match = matchs[0]
    adversaire = re.sub(r"^(vs\.?|contre)\s+", "", match.adversaire.strip(), flags=re.I) or match.adversaire
    j = (match.date - aujourdhui).days
    heure = _heure(match.heure)
    return {
        "titre": match.adversaire,
        "j": "Jour J" if j == 0 else f"J-{j}",
        "heure": heure,
        "quand": f"{JOURS_LONGS[match.date.weekday()]} {match.date.day} {MOIS_COURTS[match.date.month - 1]}"
                 + (f" {heure}" if heure else ""),
        "terrain": match.lieu,
        "description": match.description,
        "competition": match.competition,
        "jour_court": f"{JOURS[match.date.weekday()]} {match.date.day} {MOIS_COURTS[match.date.month - 1]}",
        "adversaire": adversaire,
        "logo": match.adversaire_logo,
        "initiales": "".join(m[0] for m in adversaire.split()[:2]).upper() or "?",
    }


def _ateliers(aujourdhui, base=None):
    """Ateliers de la prochaine séance qui en a (sinon de la dernière)."""
    base = Seance.objects.all() if base is None else base
    avec_ateliers = base.exclude(type_seance="MATCH").filter(ateliers__isnull=False).distinct()
    seance = (avec_ateliers.filter(date__gte=aujourdhui).order_by("date", "heure_debut").first()
              or avec_ateliers.order_by("-date", "-heure_debut").first())
    ateliers, materiel = [], ""
    if seance:
        for i, a in enumerate(Atelier.objects.filter(seance=seance).order_by("numero")):
            ateliers.append({
                "numero": a.numero, "titre": a.titre, "description": a.description,
                "duree_minutes": a.duree_minutes, "couleur": COULEURS_ATELIER[i % len(COULEURS_ATELIER)],
            })
            materiel = materiel or a.materiel
    return seance, ateliers, materiel


def _joueurs_data(ids=None):
    """Effectif pour le sélecteur visuel (envoyé en JSON au navigateur) ; ids = joueurs convocables."""
    return [j.__dict__ for j in get_joueurs() if ids is None or j.id in ids]


def _validation_data(aujourdhui, base=None):
    """Données pour la validation en direct dans la popup (le serveur revérifie tout)."""
    fin = aujourdhui + timedelta(days=regles.JOURS_MAX_AVANCE)
    base = Seance.objects.all() if base is None else base
    seances = base.exclude(type_seance="MATCH").filter(date__gte=aujourdhui)
    return {
        "regles": regles.pour_js(),
        "aujourdhui": aujourdhui.isoformat(),
        "matchs": {m.date.isoformat(): m.adversaire for m in get_matchs(aujourdhui, fin)},
        "seances": [{"id": x.pk, "date": x.date.isoformat(), "titre": x.titre,
                     "debut": _heure(x.heure_debut), "fin": _heure(x.heure_fin)} for x in seances],
    }



# ---------------------------------------------------------------- tableau : joueurs de la prochaine séance
# Pions du tableau (identifiant, position par défaut en %, poste attendu, classe CSS) : 4-3-3 classique
PIONS = [
    ("p1", 6, 50, "GARDIEN", "gk"), ("p2", 20, 84, "DEFENSE", ""), ("p4", 17, 62, "DEFENSE", ""),
    ("p5", 17, 38, "DEFENSE", ""), ("p3", 20, 16, "DEFENSE", ""), ("p6", 32, 50, "MILIEU", ""),
    ("p8", 40, 30, "MILIEU", ""), ("p10", 40, 70, "MILIEU", ""), ("p7", 60, 18, "ATTAQUE", ""),
    ("p9", 66, 50, "ATTAQUE", ""), ("p11", 60, 82, "ATTAQUE", ""),
]


def _seance_tableau(aujourdhui, base=None):
    """Prochain entraînement (pas décrassage, repos ou match) qui a des joueurs convoqués, et ses joueurs."""
    par_id = {j.id: j for j in get_joueurs()}
    base = Seance.objects.all() if base is None else base
    prochaines = (base.filter(date__gte=aujourdhui, type_seance="ENTRAINEMENT")
                  .order_by("date", "heure_debut"))
    for seance in prochaines:
        joueurs = [par_id[i] for i in (seance.joueurs_ids or []) if i in par_id]
        if joueurs:
            return seance, joueurs
    return None, []


def _pions(joueurs):
    """Place les convoqués sur les 11 pions selon leur poste ; le reste va sur le banc."""
    libres = sorted(joueurs, key=lambda j: (j.statut == "BLESSE", j.numero))
    libres = [j for j in libres if j.statut != "BLESSE"]
    choix = {}
    for pid, _x, _y, poste, _c in PIONS:                       # 1er passage : le bon poste
        j = next((j for j in libres if j.poste == poste), None)
        if j:
            choix[pid] = j
            libres.remove(j)
    for pid, *_ in PIONS:                                      # 2e passage : on complète
        if pid not in choix and libres and pid != "p1":
            choix[pid] = libres.pop(0)
    pions = []
    for pid, x, y, _poste, classe in PIONS:
        j = choix.get(pid)
        pions.append({
            "id": pid, "x": x, "y": y, "classe": classe,
            "numero": (j.numero or "") if j else pid[1:],
            "nom": f"{j.prenom[:1]}. {j.nom}" if j else "",
            "photo": j.photo if j else "",
            "complet": f"{j.prenom} {j.nom}" if j else "",
        })
    return pions, libres


def _vue_demandee(request, lundi):
    """Vue du calendrier (?vue=semaine|mois|annee) et date de référence de la période affichée."""
    vue = request.GET.get("vue", "semaine")
    if vue not in ("semaine", "mois", "annee"):
        vue = "semaine"
    ref = lundi + timedelta(days=3)          # le jeudi décide du mois/année d'une semaine (ISO)
    if vue == "mois":
        try:
            ref = datetime.strptime(request.GET.get("mois", ""), "%Y-%m").date()
        except ValueError:
            ref = ref.replace(day=1) if "semaine" in request.GET else date.today().replace(day=1)
        ref = ref.replace(day=1)
    elif vue == "annee":
        try:
            ref = date(int(request.GET.get("annee", "")), 1, 1)
        except ValueError:
            ref = date(ref.year if "semaine" in request.GET else date.today().year, 1, 1)
    return vue, ref


def _mois_decale(premier, n):
    m = premier.month - 1 + n
    return date(premier.year + m // 12, m % 12 + 1, 1)


def _fin_mois(premier):
    return _mois_decale(premier, 1) - timedelta(days=1)


def _evenement(s):
    return {
        "pk": s.pk, "titre": s.titre, "objectif": s.objectif,
        "objectif_label": OBJECTIFS_COURTS.get(s.objectif, ""),
        "horaire": _heure(s.heure_debut) or "Libre", "terrain": s.terrain, "joueurs": s.nb_joueurs,
    }


def _calendrier_mois(premier, seances, matchs, aujourdhui):
    """Grille du mois (semaines complètes du lundi au dimanche)."""
    fin = _fin_mois(premier)
    par_jour = {}
    for s in seances:
        par_jour.setdefault(s.date, []).append(s)
    semaines, jour = [], _lundi(premier)
    while jour <= fin:
        ligne = []
        for _ in range(7):
            liste = sorted(par_jour.get(jour, []), key=lambda x: (x.heure_debut is None, x.heure_debut))
            match = matchs.get(jour)
            ligne.append({
                "num": jour.day, "date": jour, "iso": jour.isoformat(), "dans_mois": jour.month == premier.month,
                "aujourdhui": jour == aujourdhui, "passe": jour < aujourdhui,
                "evenements": [_evenement(s) for s in liste],
                "match": {"adversaire": match.adversaire, "heure": _heure(match.heure)} if match else None,
            })
            jour += timedelta(days=1)
        semaines.append(ligne)
    return {"semaines": semaines, "jours": JOURS}


def _calendrier_annee(annee, seances, matchs, aujourdhui):
    """12 mois résumés : nombre de séances, durée, matchs et répartition par objectif."""
    mois = []
    for m in range(1, 13):
        liste = [s for s in seances if s.date.month == m]
        bilan = _repartition(liste)
        mois.append({
            "nom": MOIS[m - 1].capitalize(), "cle": f"{annee}-{m:02d}", "nb": bilan["nb"], "duree": bilan["duree"],
            "matchs": sum(1 for jour in matchs if jour.month == m),
            "courant": (annee, m) == (aujourdhui.year, aujourdhui.month),
            "objectifs": " ".join(sorted({s.objectif for s in liste})),
            "repartition": [o for o in bilan["objectifs"] if o["nb"]],
        })
    return {"mois": mois}


def _repartition(seances):
    """Répartition des séances de la semaine par objectif (panneau-filtre sous le calendrier)."""
    total_min = sum(s.duree_minutes() or 0 for s in seances)
    objectifs = []
    for code, label in Seance.OBJECTIF_CHOICES:
        liste = [s for s in seances if s.objectif == code]
        minutes = sum(s.duree_minutes() or 0 for s in liste)
        objectifs.append({
            "code": code, "label": label, "nb": len(liste),
            "duree": _hm(minutes) if minutes else "0h",
            "pct": round(minutes * 100 / total_min) if total_min else 0,
        })
    return {"objectifs": objectifs, "nb": len(seances), "duree": _hm(total_min) if total_min else "0h"}


def _refuser(request, message):
    """Réponse JSON 403 pour la popup ; message + retour au planning sinon."""
    if request.headers.get("x-requested-with") == "XMLHttpRequest" or request.method == "POST":
        return JsonResponse({"ok": False, "erreur": message}, status=403)
    messages.error(request, message)
    return redirect("seances:planning")


def _limiter_convocation(form, user):
    """Un entraîneur ne convoque que les joueurs de son équipe."""
    ids = joueurs_convocables_ids(user)
    if ids is not None:
        form.fields["joueurs"].choices = [c for c in form.fields["joueurs"].choices if int(c[0]) in ids]
    return form


def planning(request):
    if not peut_voir_seances(request.user):
        messages.error(request, "Le planning des séances est réservé au staff, aux entraîneurs et aux joueurs.")
        return redirect("accueil")
    aujourdhui = date.today()
    lundi = _semaine_demandee(request)
    dimanche = lundi + timedelta(days=6)

    base = seances_visibles(request.user, Seance.objects.all())   # séances du club de l'utilisateur
    seances = base.exclude(type_seance="MATCH")   # les matchs viennent du module Match
    # Filtre par objectif : appliqué dans le navigateur (filtres.js), sans recharger la page.
    # On garde ?objectif=… pour arriver sur la page avec un filtre déjà choisi.
    objectif = request.GET.get("objectif", "")
    if objectif not in OBJECTIFS:
        objectif = ""
    seances_semaine = list(seances.filter(date__range=(lundi, dimanche)).order_by("date", "heure_debut"))

    # Vue Mois / Année : période affichée, navigation et calendrier
    vue, ref = _vue_demandee(request, lundi)
    if vue == "mois":
        debut, fin = ref, _fin_mois(ref)
        prec, suiv = _mois_decale(ref, -1).strftime("%Y-%m"), _mois_decale(ref, 1).strftime("%Y-%m")
        libelle_periode = f"{MOIS[ref.month - 1].upper()} {ref.year}"
        nav = {"prec": f"?vue=mois&mois={prec}", "suiv": f"?vue=mois&mois={suiv}"}
    elif vue == "annee":
        debut, fin = ref, date(ref.year, 12, 31)
        libelle_periode = f"SAISON CALENDAIRE {ref.year}"
        nav = {"prec": f"?vue=annee&annee={ref.year - 1}", "suiv": f"?vue=annee&annee={ref.year + 1}"}
    else:
        debut, fin = lundi, dimanche
        libelle_periode = _libelle_semaine(lundi)
        nav = {"prec": f"?semaine={(lundi - timedelta(days=7)).isoformat()}",
               "suiv": f"?semaine={(lundi + timedelta(days=7)).isoformat()}"}
    seances_periode = (seances_semaine if vue == "semaine" else
                       list(seances.filter(date__range=(debut, fin)).order_by("date", "heure_debut")))
    calendrier = None
    if vue != "semaine":
        matchs_periode = {m.date: m for m in get_matchs(debut, fin)}
        calendrier = (_calendrier_mois if vue == "mois" else _calendrier_annee)(
            ref if vue == "mois" else ref.year, seances_periode, matchs_periode, aujourdhui)
    vues = {
        "semaine": f"?semaine={_lundi(ref if vue != 'semaine' else lundi).isoformat()}",
        "mois": f"?vue=mois&mois={(ref if vue != 'semaine' else lundi + timedelta(days=3)).strftime('%Y-%m')}",
        "annee": f"?vue=annee&annee={(ref if vue != 'semaine' else lundi + timedelta(days=3)).year}",
    }
    if vue == "annee":
        vues["semaine"] = f"?semaine={_lundi(aujourdhui if aujourdhui.year == ref.year else ref).isoformat()}"
        vues["mois"] = f"?vue=mois&mois={(aujourdhui if aujourdhui.year == ref.year else ref).strftime('%Y-%m')}"
    seances_prec = list(seances.filter(
        date__range=(lundi - timedelta(days=7), lundi - timedelta(days=1))))
    matchs = {m.date: m for m in get_matchs(lundi, dimanche)}

    semaine = []
    for i in range(7):
        jour = lundi + timedelta(days=i)
        semaine.append(_carte_jour(jour, [s for s in seances_semaine if s.date == jour],
                                   aujourdhui, matchs.get(jour)))

    seance_ateliers, ateliers, materiel = _ateliers(aujourdhui, base)
    # Matériel de la prochaine séance (choisi dans la popup)
    prochaine = (base.exclude(type_seance="MATCH").filter(date__gte=aujourdhui)
                 .order_by("date", "heure_debut"))
    seance_materiel = next((x for x in prochaine if x.materiel), None)
    saison = _debut_saison(lundi)
    seance_tableau, convoques = _seance_tableau(aujourdhui, base)
    pions, banc = _pions(convoques)

    context = {
        "semaine": semaine,
        "objectif_actif": objectif,
        "repartition": _repartition(seances_periode),
        "vue": vue,
        "vues": vues,
        "nav": nav,
        "libelle_periode": libelle_periode,
        "calendrier": calendrier,
        "periode_url": vues[vue],
        "periode_label": {"semaine": "cette semaine", "mois": "ce mois-ci", "annee": "cette année"}[vue],
        "joueurs_data": _joueurs_data(joueurs_convocables_ids(request.user)),
        "peut_planifier": peut_planifier_seances(request.user),
        "ids_modifiables": set(seances_modifiables(request.user, base).values_list("pk", flat=True)),
        "exercices_data": EXERCICES,
        "poste_choices": POSTES,
        "regles_type": {"objectifs": Seance.OBJECTIFS_PAR_TYPE, "rpe": Seance.RPE_PAR_TYPE},
        "lundi_iso": lundi.isoformat(),
        "libelle_semaine": _libelle_semaine(lundi),
        "semaine_prec": (lundi - timedelta(days=7)).isoformat(),
        "semaine_suiv": (lundi + timedelta(days=7)).isoformat(),
        "num_semaine": lundi.isocalendar()[1],
        "date_du_jour": f"{JOURS_LONGS[aujourdhui.weekday()]} {aujourdhui.day} {MOIS[aujourdhui.month - 1]}",
        "semaine_du_jour": aujourdhui.isocalendar()[1],
        "semaine_en_cours": lundi == _lundi(aujourdhui),
        "saison_courte": f"{saison % 100:02d}/{(saison + 1) % 100:02d}",
        "saison_longue": f"{saison}-{saison + 1}",
        "kpi": _kpi(seances_semaine, seances_prec),
        "match": _prochain_match(aujourdhui),
        "seance_ateliers": seance_ateliers,
        "ateliers": ateliers,
        "ateliers_total": sum(a["duree_minutes"] for a in ateliers),
        "materiel": materiel,
        "materiel_items": materiel_affiche(seance_materiel.materiel) if seance_materiel else [],
        "seance_materiel": seance_materiel,
        "materiel_data": MATERIEL,
        "validation_data": _validation_data(aujourdhui, base),
        "tableau_data": _tableau().positions,
        "pions": pions,
        "banc": banc,
        "seance_tableau": seance_tableau,
        "url_ajout": _url_ajout(max(aujourdhui, lundi)),
        "url_ajout_atelier": reverse("admin:training_atelier_add"),
        "form": _limiter_convocation(SeanceForm(initial={"date": max(aujourdhui, lundi)}), request.user),
    }
    return render(request, "training/planning.html", context)


@require_POST
def planifier(request):
    """Enregistre une séance depuis la popup de planification (réponse JSON)."""
    if not peut_planifier_seances(request.user):
        return _refuser(request, "Seuls les entraîneurs et l'administrateur planifient les séances.")
    form = _limiter_convocation(SeanceForm(request.POST), request.user)
    if form.is_valid():
        seance = form.save(commit=False)
        seance.equipe = equipe_de_l_entraineur(request.user)   # la séance appartient au club du coach
        seance.save()
        form.save_m2m()
        return JsonResponse({"ok": True, "semaine": _lundi(seance.date).isoformat()})
    return JsonResponse({"ok": False, "errors": form.errors.get_json_data()}, status=400)


def _seance_dict(seance):
    return {
        "id": seance.pk,
        "type_seance": seance.type_seance,
        "objectif": seance.objectif,
        "titre": seance.titre,
        "date": seance.date.isoformat(),
        "heure_debut": _heure(seance.heure_debut),
        "heure_fin": _heure(seance.heure_fin),
        "description": seance.description,
        "rpe": seance.rpe,
        "nb_joueurs": seance.nb_joueurs,
        "joueurs": seance.joueurs_ids or [],
        "exercices": seance.exercices or [],
        "materiel": seance.materiel or {},
        "terrain": seance.terrain,
        "details": _seance_details(seance),
    }


def _seance_details(seance):
    """Libellés prêts à afficher pour la fiche détail d'une séance (popup « Détails »)."""
    d = seance.date
    par_id = {j.id: j for j in get_joueurs()}
    postes = {"GARDIEN": "Gardien", "DEFENSE": "Défense", "MILIEU": "Milieu", "ATTAQUE": "Attaque"}
    joueurs = [{
        "nom": f"{j.prenom} {j.nom}", "numero": j.numero, "poste": postes.get(j.poste, j.poste),
        "photo": j.photo, "statut": j.statut, "motif": j.motif,
    } for j in (par_id.get(i) for i in seance.joueurs_ids or []) if j]
    exercices = [{
        "id": e["id"], "nom": e["nom"], "duree": e.get("duree"), "objectif": OBJECTIFS.get(e.get("objectif"), ""),
    } for e in (PAR_ID.get(i) for i in seance.exercices or []) if e]
    ateliers = [{
        "numero": a.numero, "titre": a.titre, "description": a.description,
        "duree_minutes": a.duree_minutes, "materiel": a.materiel,
    } for a in seance.ateliers.order_by("numero")]
    meme_jour = [{
        "id": x.pk, "titre": x.titre,
        "horaire": f"{_heure(x.heure_debut)}-{_heure(x.heure_fin)}" if x.heure_debut else "Horaire libre",
    } for x in Seance.objects.exclude(type_seance="MATCH").filter(date=d, equipe_id=seance.equipe_id).order_by("heure_debut")]
    duree = seance.duree_minutes()
    return {
        "type_label": seance.get_type_seance_display(),
        "objectif_label": seance.get_objectif_display(),
        "date_label": f"{JOURS_LONGS[d.weekday()]} {d.day} {MOIS[d.month - 1]} {d.year}",
        "horaire": (f"{_heure(seance.heure_debut)} - {_heure(seance.heure_fin)}"
                    if seance.heure_debut else "Horaire libre"),
        "duree": _hm(duree) if duree else "",
        "rpe": f"{seance.rpe:g}",
        "joueurs": joueurs,
        "exercices": exercices,
        "materiel": materiel_affiche(seance.materiel),
        "ateliers": ateliers,
        "ateliers_total": sum(a["duree_minutes"] for a in ateliers),
        "meme_jour": meme_jour if len(meme_jour) > 1 else [],
    }


def seance_detail(request, pk):
    """GET : données de la séance (pour pré-remplir la popup). POST : modification."""
    seance = get_object_or_404(seances_visibles(request.user, Seance.objects.all()), pk=pk)
    if request.method == "POST":
        if not seances_modifiables(request.user, Seance.objects.filter(pk=seance.pk)).exists():
            return _refuser(request, "Seuls les entraîneurs de l'équipe et l'administrateur modifient cette séance.")
        form = _limiter_convocation(SeanceForm(request.POST, instance=seance), request.user)
        if form.is_valid():
            seance = form.save()
            return JsonResponse({"ok": True, "semaine": _lundi(seance.date).isoformat()})
        return JsonResponse({"ok": False, "errors": form.errors.get_json_data()}, status=400)
    return JsonResponse(_seance_dict(seance))


@require_POST
def seance_supprimer(request, pk):
    seance = get_object_or_404(seances_visibles(request.user, Seance.objects.all()), pk=pk)
    if not seances_modifiables(request.user, Seance.objects.filter(pk=seance.pk)).exists():
        return _refuser(request, "Seuls les entraîneurs de l'équipe et l'administrateur suppriment cette séance.")
    semaine = _lundi(seance.date).isoformat()
    seance.delete()
    return JsonResponse({"ok": True, "semaine": semaine})


# ---------------------------------------------------------------- tableau tactique
ELEMENTS_TABLEAU = {f"p{i}" for i in range(1, 12)} | {"zone"}


def _tableau():
    return TableauTactique.objects.get_or_create(nom="equipe-433")[0]   # nouveau tableau : 11 joueurs, 4-3-3 par défaut


def tableau(request):
    """GET : positions du tableau tactique. POST (JSON) : enregistre les positions."""
    tab = _tableau()
    if request.method == "POST":
        if not peut_planifier_seances(request.user):
            return _refuser(request, "Seuls les entraîneurs et l'administrateur modifient le tableau tactique.")
        try:
            positions = json.loads(request.body or b"{}").get("positions", {})
        except (ValueError, AttributeError):
            return JsonResponse({"ok": False, "erreur": "Données invalides."}, status=400)
        propre = {}
        if not isinstance(positions, dict):
            return JsonResponse({"ok": False, "erreur": "Données invalides."}, status=400)
        for cle, valeur in positions.items():
            if cle not in ELEMENTS_TABLEAU:
                return JsonResponse({"ok": False, "erreur": f"Élément inconnu : {cle}."}, status=400)
            try:
                x, y = (round(min(100.0, max(0.0, float(v))), 2) for v in valeur)
            except (TypeError, ValueError):
                return JsonResponse({"ok": False, "erreur": f"Position invalide : {cle}."}, status=400)
            propre[cle] = [x, y]
        tab.positions = propre
        tab.save()
        return JsonResponse({"ok": True, "positions": propre})
    return JsonResponse({"positions": tab.positions})


# ---------------------------------------------------------------- tactique en 3D (agent IA)
def tactique(request):
    """L'entraîneur écrit une tactique et la voit jouée en 3D avant de l'appliquer sur le terrain."""
    if not peut_planifier_seances(request.user):
        return _refuser(request, "La tactique en 3D est réservée aux entraîneurs et à l'administrateur.")
    return render(request, "training/tactique.html")


@require_POST
def tactique_ia(request):
    """Un tour de l'agent tacticien : la conversation (JSON) entre, le texte de l'IA sort."""
    if not peut_planifier_seances(request.user):
        return _refuser(request, "La tactique en 3D est réservée aux entraîneurs et à l'administrateur.")
    try:
        conversation = json.loads(request.body or b"{}").get("messages")
    except (ValueError, AttributeError):
        return JsonResponse({"ok": False, "erreur": "données invalides."}, status=400)
    try:
        return JsonResponse({"ok": True, "texte": agent_tactique.repondre(conversation)})
    except agent_tactique.ErreurAgent as e:
        return JsonResponse({"ok": False, "erreur": str(e)}, status=e.statut)
