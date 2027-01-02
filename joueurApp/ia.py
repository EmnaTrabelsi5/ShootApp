"""Fiche IA du joueur : forme, fatigue et remplaçants, calculés sans API externe.

Trois blocs, tous explicables (chaque chiffre vient de la base) :

1. FORME (note /10) : chaque match joué reçoit une note à partir de la Performance
   (minutes, buts, passes décisives, tirs, cartons), du résultat de l'équipe et, pour les
   gardiens et défenseurs, des buts encaissés. La forme est la moyenne pondérée des
   5 derniers matchs (le plus récent compte le plus). La tendance est la pente d'une
   régression linéaire sur ces 5 notes.

2. FATIGUE (ratio charge aiguë / chronique, « ACWR ») : la charge d'une journée est
   minutes × RPE (méthode sRPE de Foster). Un match compte RPE_MATCH ; une séance du planning
   compte sa durée × son RPE, si le joueur y était convoqué.
   Charge aiguë = 7 derniers jours ; charge chronique = moyenne par semaine sur 28 jours.
   ACWR > 1,5 : risque de blessure élevé ; 0,8 à 1,3 : zone optimale ; < 0,8 : sous-charge.

3. REMPLAÇANTS (si le joueur est blessé ou dispensé) : les coéquipiers disponibles sont
   classés par un score /100 = forme (45 %) + ressemblance de profil (30 %) + fraîcheur (25 %).
   La ressemblance réutilise le module « Joueurs similaires » du scouting (scoutApp/similarite.py) :
   profils des matchs validés, StandardScaler puis NearestNeighbors (scikit-learn), appliqués aux coéquipiers.

Ce fichier ne modifie jamais la base : lecture seule.
"""
from collections import defaultdict
from datetime import date, datetime, timedelta

import numpy as np
from django.utils import timezone
from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import StandardScaler

from .models import Joueur, Performance

NB_FORME = 5                 # matchs utilisés pour la forme
NB_REMPLACANTS = 3
RPE_MATCH = 8                # effort perçu d'un match officiel (échelle de Borg CR-10)
DUREE_SEANCE_DEFAUT = 60     # minutes, si la séance n'a pas d'horaires
JOURS_AIGU, JOURS_CHRONIQUE = 7, 28
SEUIL_TENDANCE = 0.15        # points de note par match

# Zones de l'ACWR (Gabbett, 2016)
ZONES_FATIGUE = [
    # (borne haute exclue, code, libellé, conseil)
    (0.8, "SOUS_CHARGE", "Sous-charge", "Charge faible ces 7 derniers jours : le joueur manque de rythme."),
    (1.3, "OPTIMAL", "Zone optimale", "Charge bien dosée : aucune précaution particulière."),
    (1.5, "VIGILANCE", "Vigilance", "La charge monte vite : alléger la prochaine séance."),
    (float("inf"), "RISQUE", "Risque élevé", "Charge trop forte par rapport à l'habitude : risque de blessure, prévoir du repos."),
]


# ---------------------------------------------------------------------------
# 1. Forme
# ---------------------------------------------------------------------------

def _resultat(perf, equipe_id):
    """(buts marqués, buts encaissés) par l'équipe du joueur, ou None si inconnu."""
    m = perf.match
    if m is None or m.score_domicile is None or m.score_exterieur is None:
        return None
    if m.equipe_domicile_id == equipe_id:
        return m.score_domicile, m.score_exterieur
    if m.equipe_exterieur_id == equipe_id:
        return m.score_exterieur, m.score_domicile
    return None


def note_match(perf, poste, equipe_id):
    """Note /10 d'une performance (3 à 10). Un match sans minute jouée n'est pas noté."""
    if not perf.minutes_jouees:
        return None
    note = 6.0
    note += min(perf.minutes_jouees, 90) / 90 * 0.5 - 0.25      # temps de jeu
    note += perf.buts * (1.2 if poste == Joueur.Poste.ATTAQUANT else 1.5)
    note += perf.passes_decisives * 0.9
    note += min(perf.tirs * 0.1, 0.5)
    note -= perf.cartons_jaunes * 0.4 + perf.cartons_rouges * 1.5
    score = _resultat(perf, equipe_id)
    if score:
        pour, contre = score
        note += 0.4 if pour > contre else -0.4 if pour < contre else 0
        if poste in (Joueur.Poste.GARDIEN, Joueur.Poste.DEFENSEUR):
            if contre == 0:
                note += 1.0 if poste == Joueur.Poste.GARDIEN else 0.8
            elif contre >= 3:
                note -= 0.6
    return round(max(3.0, min(10.0, note)), 1)


def _tendance(notes):
    """Pente de la droite de régression sur les notes (de la plus ancienne à la plus récente)."""
    if len(notes) < 3:
        return 0.0
    pente = np.polyfit(np.arange(len(notes)), np.array(notes, dtype=float), 1)[0]
    return float(pente)


def forme(joueur, perfs):
    """perfs : Performances du joueur, du plus ancien au plus récent."""
    notes = [(p, note_match(p, joueur.poste, joueur.equipe_id)) for p in perfs]
    notes = [(p, n) for p, n in notes if n is not None]
    if not notes:
        return {"note": None, "matchs": 0, "message": "Aucun match joué cette saison."}

    recentes = notes[-NB_FORME:]
    poids = np.arange(1, len(recentes) + 1)
    note = float(np.average([n for _, n in recentes], weights=poids))
    saison = float(np.mean([n for _, n in notes]))
    pente = _tendance([n for _, n in recentes])
    sens = "HAUSSE" if pente > SEUIL_TENDANCE else "BAISSE" if pente < -SEUIL_TENDANCE else "STABLE"
    return {
        "note": round(note, 1),
        "saison": round(saison, 1),
        "ecart": round(note - saison, 1),
        "tendance": sens,
        "pente": round(pente, 2),
        "matchs": len(notes),
        "fiable": len(notes) >= 3,
        "derniers": [
            {
                "note": n,
                "date": p.match.date_heure.date().isoformat() if p.match else "",
                "adversaire": _adversaire(p, joueur.equipe_id),
                "buts": p.buts, "passes": p.passes_decisives, "minutes": p.minutes_jouees,
            }
            for p, n in recentes
        ],
    }


def _adversaire(perf, equipe_id):
    m = perf.match
    if m is None:
        return ""
    autre = m.equipe_exterieur if m.equipe_domicile_id == equipe_id else m.equipe_domicile
    return str(autre) if autre else ""


# ---------------------------------------------------------------------------
# 2. Fatigue (ACWR)
# ---------------------------------------------------------------------------

def _duree_seance(s):
    if s.heure_debut and s.heure_fin:
        debut = datetime.combine(date.min, s.heure_debut)
        fin = datetime.combine(date.min, s.heure_fin)
        minutes = (fin - debut).total_seconds() / 60
        if minutes > 0:
            return minutes
    return DUREE_SEANCE_DEFAUT


def charges_par_jour(joueur_ids, perfs_par_joueur, seances):
    """{id joueur: {date: charge}} : matchs (minutes × RPE_MATCH) + séances convoquées (durée × RPE)."""
    charges = defaultdict(lambda: defaultdict(float))
    for jid in joueur_ids:
        for p in perfs_par_joueur.get(jid, []):
            if p.match and p.minutes_jouees:
                jour = timezone.localtime(p.match.date_heure).date()
                charges[jid][jour] += p.minutes_jouees * RPE_MATCH
    ids = set(joueur_ids)
    for s in seances:
        charge = _duree_seance(s) * s.rpe
        for jid in s.joueurs_ids or []:
            if isinstance(jid, int) and jid in ids:
                charges[jid][s.date] += charge
    return charges


def date_reference(charges_equipe, aujourd_hui):
    """Aujourd'hui si le club a eu une activité dans les 7 derniers jours ; sinon le jour de sa
    dernière activité (trêve, fin de saison : la charge « d'aujourd'hui » serait toujours nulle)."""
    jours = [j for c in charges_equipe.values() for j in c if j <= aujourd_hui]
    if not jours:
        return aujourd_hui, False
    dernier = max(jours)
    if (aujourd_hui - dernier).days < JOURS_AIGU:
        return aujourd_hui, False
    return dernier, True


def fatigue(charges, reference, decale=False):
    """charges : {date: charge} d'un joueur."""
    def somme(nb_jours):
        debut = reference - timedelta(days=nb_jours - 1)
        return sum(v for j, v in charges.items() if debut <= j <= reference)

    aigue = somme(JOURS_AIGU)
    chronique = somme(JOURS_CHRONIQUE) / (JOURS_CHRONIQUE / JOURS_AIGU)
    base = {
        "aigue": round(aigue), "chronique": round(chronique),
        "reference": reference.isoformat(), "decale": decale,
        "jours_actifs_7j": sum(1 for j in charges if reference - timedelta(days=JOURS_AIGU - 1) <= j <= reference),
    }
    if chronique == 0:
        if aigue == 0:
            return {**base, "acwr": None, "zone": "AUCUNE", "libelle": "Pas de charge récente",
                    "conseil": "Aucun match ni séance enregistré sur les 4 dernières semaines."}
        return {**base, "acwr": None, "zone": "RISQUE", "libelle": "Reprise brutale",
                "conseil": "Première charge après 4 semaines sans activité : reprendre progressivement."}
    acwr = aigue / chronique
    for borne, code, libelle, conseil in ZONES_FATIGUE:
        if acwr < borne:
            return {**base, "acwr": round(acwr, 2), "zone": code, "libelle": libelle, "conseil": conseil}


# ---------------------------------------------------------------------------
# 3. Remplaçants
# ---------------------------------------------------------------------------

def ressemblances(cible, candidats):
    """{id: (indice 0..100, points communs)} pour les candidats du même poste que la cible.

    Réutilise le module « Joueurs similaires » du scouting (scoutApp/similarite.py) : mêmes profils
    (matchs validés, moyennes par 90 minutes), mêmes critères par poste, même indice de similarité.
    Seule différence : ici on compare la cible à ses COÉQUIPIERS (le scouting cherche dans les autres clubs).
    L'échelle (StandardScaler) est apprise sur tous les joueurs comparables du poste.
    """
    from scoutApp.similarite import CRITERES, LIBELLES, construire_profils, est_comparable, indice_similarite

    criteres = CRITERES[cible.poste]
    profils = construire_profils(cible.poste)
    complet = lambda pr: pr is not None and all(pr[c] is not None for c in criteres)
    profil_cible = profils.get(cible.pk)
    meme_poste = [j.pk for j in candidats if j.poste == cible.poste and complet(profils.get(j.pk))]
    if not complet(profil_cible) or not meme_poste:
        return {}
    base = [pk for pk, pr in profils.items() if est_comparable(pr, cible.poste)]
    if len(base) < 2:
        base = [cible.pk] + meme_poste
    echelle = StandardScaler().fit([[profils[pk][c] for c in criteres] for pk in base])
    vecteur = lambda pk: echelle.transform([[profils[pk][c] for c in criteres]])[0]
    v_cible = vecteur(cible.pk)

    # Plus proches voisins de la cible parmi ses coéquipiers du même poste
    vecteurs = np.array([vecteur(pk) for pk in meme_poste])
    voisins = NearestNeighbors(n_neighbors=len(meme_poste)).fit(vecteurs)
    distances, positions = voisins.kneighbors([v_cible])
    resultat = {}
    for distance, position in zip(distances[0], positions[0]):
        pk = meme_poste[position]
        ecarts = np.abs(vecteurs[position] - v_cible)
        communs = [LIBELLES[criteres[i]] for i in np.argsort(ecarts)[:2]]
        resultat[pk] = (indice_similarite(distance, len(criteres)), communs)
    return resultat


FRAICHEUR = {"OPTIMAL": 1.0, "SOUS_CHARGE": 0.75, "AUCUNE": 0.6, "VIGILANCE": 0.55, "RISQUE": 0.25}


def remplacants(joueur, coequipiers, formes, fatigues):
    """Les NB_REMPLACANTS meilleurs coéquipiers disponibles, avec un score /100 et des raisons."""
    candidats = [j for j in coequipiers if j.pk != joueur.pk and j.statut == Joueur.Statut.DISPONIBLE]
    if not candidats:
        return []
    ress = ressemblances(joueur, candidats)
    resultats = []
    for j in candidats:
        f = formes[j.pk]
        note = f["note"] if f["note"] is not None else 5.0
        fat = fatigues[j.pk]
        indice, communs = ress.get(j.pk, (None, []))
        r = indice / 100 if indice is not None else None
        score = 0.45 * (note / 10) + 0.30 * (r if r is not None else 0.5) + 0.25 * FRAICHEUR.get(fat["zone"], 0.6)
        meme_poste = j.poste == joueur.poste
        if not meme_poste:
            score *= 0.7
        raisons = ["Même poste" if meme_poste else f"Hors poste ({j.get_poste_display().lower()})"]
        if f["note"] is None:
            raisons.append("Aucun match joué : forme inconnue")
        else:
            sens = {"HAUSSE": ", en hausse", "BAISSE": ", en baisse"}.get(f["tendance"], "")
            raisons.append(f"Forme {str(f['note']).replace('.', ',')}/10{sens}")
        if indice is not None and indice >= 50:
            raisons.append(f"Profil proche à {indice} % ({', '.join(c.lower() for c in communs)})")
        raisons.append(f"Fatigue : {fat['libelle'].lower()}")
        resultats.append({
            "id": j.pk, "nom": f"{j.prenom} {j.nom}".strip(), "numero": j.numero_maillot,
            "poste": j.get_poste_display(), "meme_poste": meme_poste,
            "score": round(score * 100), "forme": f["note"], "zone": fat["zone"], "similarite": indice,
            "raisons": raisons,
        })
    resultats.sort(key=lambda r: (-r["score"], r["nom"]))
    return resultats[:NB_REMPLACANTS]


# ---------------------------------------------------------------------------
# Point d'entrée
# ---------------------------------------------------------------------------

def _seances():
    from training.models import Seance      # lecture seule, comme training/joueurs.py
    return list(Seance.objects.exclude(type_seance="REPOS"))


def _perfs_jouees(ids, aujourd_hui):
    """{id joueur: [performances de match déjà jouées, dans l'ordre]} en une seule requête."""
    perfs_par_joueur = defaultdict(list)
    qs = (Performance.objects.filter(joueur_id__in=ids, match__isnull=False)
          .select_related("match", "match__equipe_domicile", "match__equipe_exterieur")
          .order_by("match__date_heure"))
    for p in qs:
        if timezone.localtime(p.match.date_heure).date() <= aujourd_hui:
            perfs_par_joueur[p.joueur_id].append(p)
    return perfs_par_joueur


def _etat_groupe(groupe, perfs_par_joueur, seances, aujourd_hui):
    """Forme et fatigue de chaque joueur d'un même groupe (une équipe, ou un joueur sans équipe).
    La date de référence de la fatigue est commune au groupe : la fiche d'un joueur et
    l'analyse de l'effectif donnent donc exactement les mêmes chiffres."""
    ids = [j.pk for j in groupe]
    charges = charges_par_jour(ids, perfs_par_joueur, seances)
    reference, decale = date_reference({i: charges[i] for i in ids if i in charges}, aujourd_hui)
    formes = {j.pk: forme(j, perfs_par_joueur.get(j.pk, [])) for j in groupe}
    fatigues = {j.pk: fatigue(charges.get(j.pk, {}), reference, decale) for j in groupe}
    return formes, fatigues


def fiche_ia(joueur, aujourd_hui=None):
    """Tout le bloc IA d'un joueur (un dictionnaire prêt pour le JSON)."""
    aujourd_hui = aujourd_hui or timezone.localdate()
    if joueur.equipe_id:
        equipe = list(Joueur.objects.filter(equipe_id=joueur.equipe_id))
    else:
        equipe = [joueur]
    perfs_par_joueur = _perfs_jouees([j.pk for j in equipe], aujourd_hui)
    formes, fatigues = _etat_groupe(equipe, perfs_par_joueur, _seances(), aujourd_hui)

    absent = joueur.statut != Joueur.Statut.DISPONIBLE
    return {
        "joueur": joueur.pk,
        "forme": formes[joueur.pk],
        "fatigue": fatigues[joueur.pk],
        "absent": absent,
        "statut": joueur.get_statut_display(),
        "remplacants": remplacants(joueur, equipe, formes, fatigues) if absent else [],
        "methode": "Note par match, régression linéaire, ratio charge aiguë/chronique (sRPE), "
                   "StandardScaler + NearestNeighbors (scikit-learn).",
    }


# ---------------------------------------------------------------------------
# Analyse de tout l'effectif (bouton « Analyse IA » de la page Joueurs)
# ---------------------------------------------------------------------------

ORDRE_RISQUE = {"RISQUE": 0, "VIGILANCE": 1, "SOUS_CHARGE": 2, "AUCUNE": 3, "OPTIMAL": 4}


def analyse_effectif(joueurs, aujourd_hui=None):
    """Forme et fatigue de tous les joueurs visibles, calculées comme dans leur fiche.

    joueurs : les joueurs que l'utilisateur a le droit de voir. Pour que les chiffres soient les
    mêmes que dans la fiche, chaque joueur est calculé avec toute son équipe (même date de référence).
    """
    aujourd_hui = aujourd_hui or timezone.localdate()
    joueurs = list(joueurs)
    equipes = {j.equipe_id for j in joueurs if j.equipe_id}
    groupes = defaultdict(list)
    for j in Joueur.objects.filter(equipe_id__in=equipes).select_related("equipe"):
        groupes[j.equipe_id].append(j)
    for j in joueurs:
        if not j.equipe_id:
            groupes[("seul", j.pk)] = [j]

    tous = [j for g in groupes.values() for j in g]
    perfs_par_joueur = _perfs_jouees([j.pk for j in tous], aujourd_hui)
    seances = _seances()
    visibles = {j.pk for j in joueurs}

    lignes = []
    for groupe in groupes.values():
        formes, fatigues = _etat_groupe(groupe, perfs_par_joueur, seances, aujourd_hui)
        for j in groupe:
            if j.pk not in visibles:
                continue
            f, fa = formes[j.pk], fatigues[j.pk]
            lignes.append({
                "id": j.pk,
                "nom": f"{j.prenom} {j.nom}".strip(),
                "numero": j.numero_maillot,
                "poste": j.poste,
                "poste_libelle": j.get_poste_display(),
                "equipe": str(j.equipe) if j.equipe_id else "Sans équipe",
                "statut": j.get_statut_display(),
                "disponible": j.statut == Joueur.Statut.DISPONIBLE,
                "note": f["note"], "tendance": f.get("tendance"), "matchs": f["matchs"],
                "fiable": f.get("fiable", False),
                "zone": fa["zone"], "zone_libelle": fa["libelle"], "acwr": fa["acwr"],
                "conseil": fa["conseil"],
            })

    lignes.sort(key=lambda l: (ORDRE_RISQUE.get(l["zone"], 9), -(l["note"] or 0), l["nom"]))
    notes = [l["note"] for l in lignes if l["note"] is not None]
    compte = lambda cle, val: sum(1 for l in lignes if l[cle] == val)   # noqa: E731
    en_forme = sorted((l for l in lignes if l["note"] is not None and l["disponible"]),
                      key=lambda l: -l["note"])[:3]
    return {
        "date": aujourd_hui.isoformat(),
        "total": len(lignes),
        "resume": {
            "note_moyenne": round(float(np.mean(notes)), 1) if notes else None,
            "avec_note": len(notes),
            "hausse": compte("tendance", "HAUSSE"),
            "baisse": compte("tendance", "BAISSE"),
            "risque": compte("zone", "RISQUE"),
            "vigilance": compte("zone", "VIGILANCE"),
            "optimal": compte("zone", "OPTIMAL"),
            "sous_charge": compte("zone", "SOUS_CHARGE"),
            "sans_charge": compte("zone", "AUCUNE"),
            "indisponibles": sum(1 for l in lignes if not l["disponible"]),
        },
        "en_forme": [l["id"] for l in en_forme],
        "joueurs": lignes,
        "methode": "Mêmes calculs que la fiche de chaque joueur : note par match pondérée sur les "
                   f"{NB_FORME} derniers matchs, tendance par régression linéaire, fatigue par ratio "
                   "charge aiguë (7 j) / chronique (28 j).",
    }
