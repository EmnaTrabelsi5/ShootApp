"""Pipeline d'analyse IA non supervisée des équipes (K-Means + Score /100 + Alertes).

Exclusivement réservé au module Équipes (`equipeApp`) pour l'Administrateur et le Président.
Aucune prédiction supervisée : uniquement clustering non supervisé (StandardScaler + KMeans),
scoring explicable sur 4 piliers (/100) et détection d'alertes avec recommandations issues de la base.
"""
from collections import defaultdict

import numpy as np
from django.db.models import Count
from django.urls import reverse
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler

from competitionApp.models import EvenementMatch, Match
from entraineurApp.models import Entrainement, Entraineur
from joueurApp.models import Joueur, Performance
from presidentApp.models import President
from scoutApp.models import RapportScouting, Recommandation, Scout
from staffApp.models import Staff
from training.models import Seance

from .models import Equipe

POSTES = ("GB", "DEF", "MIL", "ATT")
POSTE_LIBELLES = {
    "GB": "Gardien (GB)",
    "DEF": "Défenseur (DEF)",
    "MIL": "Milieu (MIL)",
    "ATT": "Attaquant (ATT)",
}


def _safe_int_ids(raw_ids):
    """Convertit ``Seance.joueurs_ids`` en ensemble d'entiers sans échouer sur des valeurs invalides."""
    ids = set()
    for val in raw_ids or []:
        try:
            ids.add(int(val))
        except (TypeError, ValueError):
            continue
    return ids


def _collecter_donnees_globales():
    """Pré-charge en quelques requêtes les données réelles nécessaires au pipeline IA."""
    matchs_termines = list(
        Match.objects.filter(statut=Match.Statut.TERMINE).only(
            "id", "equipe_domicile_id", "equipe_exterieur_id", "score_domicile", "score_exterieur"
        )
    )

    perf_par_equipe = defaultdict(lambda: {"count": 0, "buts": 0, "passes": 0, "cj": 0, "cr": 0})
    for p in Performance.objects.select_related("joueur").only(
        "buts", "passes_decisives", "cartons_jaunes", "cartons_rouges", "joueur__equipe_id"
    ):
        eq_id = p.joueur.equipe_id if p.joueur_id else None
        if eq_id:
            d = perf_par_equipe[eq_id]
            d["count"] += 1
            d["buts"] += p.buts or 0
            d["passes"] += p.passes_decisives or 0
            d["cj"] += p.cartons_jaunes or 0
            d["cr"] += p.cartons_rouges or 0

    evt_cartons_par_equipe = defaultdict(lambda: {"cj": 0, "cr": 0})
    for ev in EvenementMatch.objects.filter(
        type_evenement__in=[EvenementMatch.TypeEvenement.CARTON_JAUNE, EvenementMatch.TypeEvenement.CARTON_ROUGE]
    ).only("equipe_id", "type_evenement"):
        if ev.type_evenement == EvenementMatch.TypeEvenement.CARTON_JAUNE:
            evt_cartons_par_equipe[ev.equipe_id]["cj"] += 1
        else:
            evt_cartons_par_equipe[ev.equipe_id]["cr"] += 1

    entrainements_par_equipe = defaultdict(int)
    for ent in Entrainement.objects.exclude(statut=Entrainement.Statut.ANNULE).select_related("entraineur").only(
        "id", "entraineur__equipe_id"
    ):
        eq_id = ent.entraineur.equipe_id if ent.entraineur_id else None
        if eq_id:
            entrainements_par_equipe[eq_id] += 1

    seances_ids = [_safe_int_ids(s.joueurs_ids) for s in Seance.objects.only("id", "joueurs_ids")]

    rapports_par_equipe = defaultdict(set)
    for rap in RapportScouting.objects.select_related("joueur", "scout").prefetch_related("scout__equipes"):
        if rap.joueur_id and rap.joueur.equipe_id:
            rapports_par_equipe[rap.joueur.equipe_id].add(rap.pk)
        if rap.scout_id:
            for eq_id in rap.scout.equipes.values_list("pk", flat=True):
                rapports_par_equipe[eq_id].add(rap.pk)

    recommandations = list(
        Recommandation.objects.exclude(statut=Recommandation.Statut.REJETEE)
        .select_related("joueur", "joueur__equipe")
        .order_by("-score_compatibilite")
    )
    reco_par_equipe = defaultdict(int)
    for rec in recommandations:
        if rec.joueur_id and rec.joueur.equipe_id:
            reco_par_equipe[rec.joueur.equipe_id] += 1

    return {
        "matchs_termines": matchs_termines,
        "perf_par_equipe": perf_par_equipe,
        "evt_cartons_par_equipe": evt_cartons_par_equipe,
        "entrainements_par_equipe": entrainements_par_equipe,
        "seances_ids": seances_ids,
        "rapports_par_equipe": rapports_par_equipe,
        "recommandations": recommandations,
        "reco_par_equipe": reco_par_equipe,
        "presidents_libres": list(President.objects.filter(equipes__isnull=True, is_active=True).order_by("nom", "prenom")),
        "presidents_actifs": list(
            President.objects.filter(is_active=True).annotate(nb_eq=Count("equipes")).order_by("nb_eq", "nom", "prenom")
        ),
        "entraineurs_libres": list(Entraineur.objects.filter(equipe__isnull=True, is_active=True).order_by("nom", "prenom")),
        "joueurs_libres": list(
            Joueur.objects.filter(equipe__isnull=True, is_active=True, statut=Joueur.Statut.DISPONIBLE).order_by(
                "poste", "nom", "prenom"
            )
        ),
        "staff_actifs": list(Staff.objects.filter(is_active=True).order_by("nom", "prenom")),
        "scouts_actifs": list(Scout.objects.filter(is_active=True).order_by("nom", "prenom")),
    }


def _calculer_metriques_et_score(equipe, globaux):
    """Calcule les variables réelles et le score /100 (4 piliers) pour une équipe."""
    entraineur = getattr(equipe, "entraineur", None)
    staff_list = list(equipe.staff.all())
    scouts_list = list(equipe.scouts.all())
    joueurs_list = list(equipe.joueurs.all())

    # 1. Pilier Encadrement (/25)
    a_president = 1 if equipe.president_id else 0
    a_entraineur = 1 if entraineur else 0
    nb_staff = len(staff_list)
    nb_scouts = len(scouts_list)
    score_encadrement = (
        (7.0 if a_president else 0.0)
        + (8.0 if a_entraineur else 0.0)
        + min(nb_staff, 2) * 2.5
        + min(nb_scouts, 2) * 2.5
    )

    # 2. Pilier Effectif & santé (/25)
    nb_joueurs = len(joueurs_list)
    nb_disponibles = sum(1 for j in joueurs_list if j.statut == Joueur.Statut.DISPONIBLE)
    nb_blesses = sum(1 for j in joueurs_list if j.statut == Joueur.Statut.BLESSE)
    nb_dispenses = sum(1 for j in joueurs_list if j.statut == Joueur.Statut.DISPENSE)
    taux_dispo = (nb_disponibles / nb_joueurs) if nb_joueurs > 0 else 0.0

    postes_tot = {p: 0 for p in POSTES}
    postes_dispo = {p: 0 for p in POSTES}
    for j in joueurs_list:
        if j.poste in postes_tot:
            postes_tot[j.poste] += 1
            if j.statut == Joueur.Statut.DISPONIBLE:
                postes_dispo[j.poste] += 1

    couverture_postes = sum(1 for p in POSTES if postes_tot[p] > 0)
    score_taille = min(nb_joueurs / 11.0, 1.0) * 9.0
    score_sante = taux_dispo * 8.0
    score_postes = sum(
        (1.5 if postes_tot[p] > 0 else 0.0) + (0.5 if postes_dispo[p] > 0 else 0.0)
        for p in POSTES
    )
    score_effectif = min(25.0, score_taille + score_sante + score_postes)

    # 3. Pilier Performance en match (/30)
    victoires = nuls = defaites = buts_pour = buts_contre = matchs_joues = 0
    for m in globaux["matchs_termines"]:
        if m.score_domicile is None or m.score_exterieur is None:
            continue
        if m.equipe_domicile_id == equipe.pk:
            gf, ga = m.score_domicile, m.score_exterieur
        elif m.equipe_exterieur_id == equipe.pk:
            gf, ga = m.score_exterieur, m.score_domicile
        else:
            continue
        matchs_joues += 1
        buts_pour += gf
        buts_contre += ga
        if gf > ga:
            victoires += 1
        elif gf == ga:
            nuls += 1
        else:
            defaites += 1

    diff_buts = buts_pour - buts_contre
    taux_victoires = (victoires / matchs_joues) if matchs_joues > 0 else 0.0

    perf = globaux["perf_par_equipe"][equipe.pk]
    evt_c = globaux["evt_cartons_par_equipe"][equipe.pk]
    cj_total = max(perf["cj"], evt_c["cj"])
    cr_total = max(perf["cr"], evt_c["cr"])

    if matchs_joues > 0:
        ppg = (3 * victoires + nuls) / matchs_joues
        score_bilan = (ppg / 3.0) * 14.0
        diff_moy_bornee = max(-2.0, min(2.0, diff_buts / matchs_joues))
        score_diff = ((diff_moy_bornee + 2.0) / 4.0) * 6.0
    else:
        score_bilan = 0.0
        score_diff = 0.0

    if perf["buts"] > 0 or perf["passes"] > 0:
        score_off = min(perf["buts"] * 1.0 + perf["passes"] * 0.8, 10.0) / 10.0 * 7.0
    elif matchs_joues > 0:
        score_off = min((buts_pour / matchs_joues) / 2.5, 1.0) * 4.5
    else:
        score_off = 0.0

    if matchs_joues > 0 or perf["count"] > 0:
        penalite = (cj_total * 0.15 + cr_total * 0.6) / max(1, matchs_joues)
        score_disc = max(0.0, 3.0 - penalite)
    else:
        score_disc = 0.0

    score_performance = min(30.0, score_bilan + score_diff + score_off + score_disc)

    # 4. Pilier Préparation & scouting (/20)
    nb_entrainements = globaux["entrainements_par_equipe"][equipe.pk]
    joueur_ids = {j.pk for j in joueurs_list}
    nb_seances = (
        sum(1 for s_ids in globaux["seances_ids"] if s_ids & joueur_ids)
        if joueur_ids
        else 0
    )
    total_seances = nb_entrainements + nb_seances
    score_seances = min(total_seances / 12.0, 1.0) * 12.0

    nb_rapports = len(globaux["rapports_par_equipe"][equipe.pk])
    nb_recommandations = globaux["reco_par_equipe"][equipe.pk]
    score_scouting = min(nb_scouts, 2) * 1.0 + min(nb_rapports + nb_recommandations, 6) * 1.0
    score_preparation = min(20.0, score_seances + score_scouting)

    score_global = round(
        min(100.0, score_encadrement + score_effectif + score_performance + score_preparation),
        1,
    )

    diff_moy_raw = (diff_buts / matchs_joues) if matchs_joues > 0 else 0.0
    vecteur_kmeans = [
        float(a_president),
        float(a_entraineur),
        float(nb_staff),
        float(nb_scouts),
        float(nb_joueurs),
        float(taux_dispo),
        float(couverture_postes),
        float(taux_victoires),
        float(diff_moy_raw),
        float(perf["buts"] + perf["passes"]),
        float(cj_total + 2 * cr_total),
        float(total_seances),
        float(nb_rapports + nb_recommandations),
    ]

    return {
        "equipe": equipe,
        "id": equipe.pk,
        "nom": equipe.nom,
        "ville": equipe.ville,
        "pays": equipe.pays,
        "niveau": equipe.niveau or "Équipe",
        "logo_url": equipe.logo.url if equipe.logo else "",
        "initiales": equipe.initiales,
        "detail_url": reverse("equipes:detail", args=[equipe.pk]),
        "score_global": score_global,
        "piliers": {
            "encadrement": round(score_encadrement, 1),
            "effectif": round(score_effectif, 1),
            "performance": round(score_performance, 1),
            "preparation": round(score_preparation, 1),
        },
        "metriques": {
            "a_president": bool(a_president),
            "president_nom": equipe.president.nom_complet if equipe.president else None,
            "a_entraineur": bool(a_entraineur),
            "entraineur_nom": f"{entraineur.prenom} {entraineur.nom}" if entraineur else None,
            "nb_staff": nb_staff,
            "nb_scouts": nb_scouts,
            "staff_ids": {s.pk for s in staff_list},
            "scout_ids": {sc.pk for sc in scouts_list},
            "nb_joueurs": nb_joueurs,
            "nb_disponibles": nb_disponibles,
            "nb_blesses": nb_blesses,
            "nb_dispenses": nb_dispenses,
            "taux_dispo_pct": round(taux_dispo * 100),
            "postes_tot": postes_tot,
            "postes_dispo": postes_dispo,
            "couverture_postes": couverture_postes,
            "matchs_joues": matchs_joues,
            "victoires": victoires,
            "nuls": nuls,
            "defaites": defaites,
            "buts_pour": buts_pour,
            "buts_contre": buts_contre,
            "diff_buts": diff_buts,
            "perf_buts": perf["buts"],
            "perf_passes": perf["passes"],
            "cj_total": cj_total,
            "cr_total": cr_total,
            "nb_entrainements": nb_entrainements,
            "nb_seances": nb_seances,
            "total_seances": total_seances,
            "nb_rapports": nb_rapports,
            "nb_recommandations": nb_recommandations,
        },
        "vecteur_kmeans": vecteur_kmeans,
    }


def _appliquer_kmeans(items):
    """Normalise (StandardScaler) et regroupe les équipes avec KMeans (scikit-learn)."""
    n = len(items)
    if n == 0:
        return {"k": 0, "algorithme": "StandardScaler + KMeans (scikit-learn)"}

    if n == 1:
        s = items[0]["score_global"]
        if s >= 65:
            label, css = "Élite structurée", "elite"
        elif s >= 40:
            label, css = "En progression", "progression"
        else:
            label, css = "Sous-encadrée / Fragile", "fragile"
        items[0]["cluster_id"] = 0
        items[0]["cluster_label"] = label
        items[0]["cluster_css"] = css
        return {"k": 1, "algorithme": "StandardScaler + KMeans (scikit-learn)"}

    X = np.array([item["vecteur_kmeans"] for item in items], dtype=float)
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X)

    n_distinct = len({tuple(row) for row in np.round(X_scaled, 6)})
    k = min(3, n, max(1, n_distinct))

    kmeans = KMeans(n_clusters=k, random_state=42, n_init=10)
    labels = kmeans.fit_predict(X_scaled)

    # Associer les clusters bruts à des profils lisibles ordonnés par score moyen décroissant
    scores_par_cluster = defaultdict(list)
    for item, cid in zip(items, labels):
        scores_par_cluster[int(cid)].append(item["score_global"])

    clusters_tries = sorted(
        scores_par_cluster.keys(),
        key=lambda c: sum(scores_par_cluster[c]) / len(scores_par_cluster[c]),
        reverse=True,
    )

    if k >= 3:
        profils = [
            ("Élite structurée", "elite"),
            ("En progression", "progression"),
            ("Sous-encadrée / Fragile", "fragile"),
        ]
    elif k == 2:
        moy_bas = sum(scores_par_cluster[clusters_tries[1]]) / len(scores_par_cluster[clusters_tries[1]])
        profils = [
            ("Élite structurée", "elite"),
            ("En progression", "progression") if moy_bas >= 50 else ("Sous-encadrée / Fragile", "fragile"),
        ]
    else:
        moy_unique = sum(scores_par_cluster[clusters_tries[0]]) / len(scores_par_cluster[clusters_tries[0]])
        if moy_unique >= 65:
            profils = [("Élite structurée", "elite")]
        elif moy_unique >= 40:
            profils = [("En progression", "progression")]
        else:
            profils = [("Sous-encadrée / Fragile", "fragile")]

    mapping = {cid: profils[idx] for idx, cid in enumerate(clusters_tries)}

    for item, cid in zip(items, labels):
        lbl, css = mapping[int(cid)]
        item["cluster_id"] = int(cid)
        item["cluster_label"] = lbl
        item["cluster_css"] = css

    return {"k": k, "algorithme": "StandardScaler + KMeans (scikit-learn)"}


def _recommandations_joueurs(equipe, poste_cible, globaux, limite=4):
    """Construit des recommandations de joueurs libres (jamais de joueurs d'autres équipes)."""
    recos = []
    deja_ids = set()

    # 1. Profils libres recommandés dans scoutApp.Recommandation triés par score_compatibilite
    recs_triees = sorted(
        globaux["recommandations"],
        key=lambda r: (
            0 if (poste_cible and r.joueur.poste == poste_cible) else 1,
            -r.score_compatibilite,
        ),
    )
    for r in recs_triees:
        j = r.joueur
        if j.equipe_id is not None or j.pk in deja_ids:
            continue
        if poste_cible and j.poste != poste_cible:
            continue
        recos.append({
            "categorie": "Scouting IA",
            "titre": f"{j.prenom} {j.nom} ({j.get_poste_display()})",
            "detail": f"Compatibilité {r.score_compatibilite:.0f}% · Libre"
            + (f" — {r.justification[:90]}" if r.justification else ""),
            "score": round(r.score_compatibilite, 1),
        })
        deja_ids.add(j.pk)
        if len(recos) >= limite:
            return recos

    # 2. Joueurs libres disponibles en base correspondant au poste
    for j in globaux["joueurs_libres"]:
        if j.pk in deja_ids:
            continue
        if poste_cible and j.poste != poste_cible:
            continue
        recos.append({
            "categorie": "Joueur libre",
            "titre": f"{j.prenom} {j.nom} ({j.get_poste_display()})",
            "detail": f"Disponible immédiatement (sans équipe) · {j.nationalite or 'Nationalité non précisée'}",
            "score": None,
        })
        deja_ids.add(j.pk)
        if len(recos) >= limite:
            return recos

    return recos


def _generer_alertes_equipe(item, globaux, est_admin):
    """Détecte les anomalies Critiques (Rouge) et Moyennes (Orange) avec recommandations réelles."""
    eq = item["equipe"]
    m = item["metriques"]
    cluster_css = item.get("cluster_css", "progression")
    cluster_label = item.get("cluster_label", "En progression")
    alertes = []

    def ajouter(code, priorite, titre, diagnostic, recommandations):
        alertes.append({
            "id": f"eq-{eq.pk}-{code}",
            "code": code,
            "equipe_id": eq.pk,
            "equipe_nom": eq.nom,
            "equipe_url": item["detail_url"],
            "edit_url": None,
            "cluster_label": cluster_label,
            "cluster_css": cluster_css,
            "priorite": priorite,
            "priorite_label": "Critique" if priorite == "CRITIQUE" else "Moyenne",
            "titre": titre,
            "diagnostic": diagnostic,
            "recommandations": recommandations,
        })

    # ── ALERTES CRITIQUES (ROUGE) ──
    if m["nb_joueurs"] == 0:
        ajouter(
            "effectif-vide",
            "CRITIQUE",
            "Effectif vide (0 joueur)",
            f"L'équipe {eq.nom} ne compte aucun joueur enregistré.",
            _recommandations_joueurs(eq, None, globaux, limite=4)
            or [{"categorie": "Action", "titre": "Recruter des joueurs", "detail": "Affecter des joueurs libres dans les 4 postes.", "score": None}],
        )
    elif m["nb_joueurs"] < 5:
        ajouter(
            "effectif-insuffisant",
            "CRITIQUE",
            f"Effectif insuffisant ({m['nb_joueurs']} joueurs)",
            f"Seulement {m['nb_joueurs']} joueur(s) affecté(s) à {eq.nom}, en dessous du seuil minimal opérationnel.",
            _recommandations_joueurs(eq, None, globaux, limite=4)
            or [{"categorie": "Action", "titre": "Renforcer l'effectif", "detail": "Affecter des joueurs disponibles depuis la base.", "score": None}],
        )

    if m["nb_joueurs"] > 0 and m["postes_dispo"]["GB"] == 0:
        motif = (
            "Aucun gardien enregistré dans l'effectif."
            if m["postes_tot"]["GB"] == 0
            else f"{m['postes_tot']['GB']} gardien(s) enregistré(s), mais aucun disponible."
        )
        ajouter(
            "sans-gardien",
            "CRITIQUE",
            "Aucun gardien (GB) disponible",
            f"{eq.nom} n'a aucun gardien prêt à jouer. {motif}",
            _recommandations_joueurs(eq, "GB", globaux, limite=4)
            or [{"categorie": "Recrutement", "titre": "Affecter un gardien (GB)", "detail": "Aucun gardien libre trouvé : lancer un recrutement scout.", "score": None}],
        )

    if m["nb_joueurs"] > 0 and (m["nb_blesses"] / m["nb_joueurs"]) >= 0.30:
        taux_bl = round((m["nb_blesses"] / m["nb_joueurs"]) * 100)
        ajouter(
            "taux-blesses",
            "CRITIQUE",
            f"Taux élevé de blessés ({taux_bl}%)",
            f"{m['nb_blesses']} joueur(s) blessé(s) sur {m['nb_joueurs']} ({m['taux_dispo_pct']}% de disponibilité globale).",
            _recommandations_joueurs(eq, None, globaux, limite=3)
            + [{"categorie": "Médical & Récupération", "titre": "Adapter la charge d'entraînement", "detail": "Planifier une séance Décrassage / Repos actif et mobiliser le staff médical.", "score": None}],
        )

    if not m["a_president"]:
        recos_pres = [
            {
                "categorie": "Président libre",
                "titre": p.nom_complet,
                "detail": f"Sans équipe · En poste depuis {p.date_debut_presidence:%d/%m/%Y}" if p.date_debut_presidence else "Président libre disponible",
                "score": None,
            }
            for p in globaux["presidents_libres"][:3]
        ]
        if not recos_pres:
            recos_pres = [
                {
                    "categorie": "Président disponible",
                    "titre": p.nom_complet,
                    "detail": f"Dirige actuellement {p.nb_eq} équipe(s) · Peut superviser {eq.nom}.",
                    "score": None,
                }
                for p in globaux["presidents_actifs"][:2]
            ]
        ajouter(
            "sans-president",
            "CRITIQUE",
            "Absence de président",
            f"L'équipe {eq.nom} n'a aucun président assigné pour la direction du club.",
            recos_pres,
        )

    if not m["a_entraineur"]:
        recos_coach = [
            {
                "categorie": "Entraîneur libre",
                "titre": f"{e.prenom} {e.nom}",
                "detail": f"{e.get_type_display() or 'Entraîneur'} · {e.get_specialite_display() or 'Polyvalent'}",
                "score": None,
            }
            for e in globaux["entraineurs_libres"][:3]
        ] or [{"categorie": "Action", "titre": "Nommer un entraîneur principal", "detail": "Aucun entraîneur libre actuellement : créer un nouveau compte entraîneur.", "score": None}]
        ajouter(
            "sans-entraineur",
            "CRITIQUE",
            "Absence d'entraîneur",
            f"Aucun entraîneur principal n'encadre {eq.nom}.",
            recos_coach,
        )

    # ── ALERTES MOYENNES (ORANGE) ──
    if m["nb_joueurs"] > 0:
        postes_manquants = [p for p in ("DEF", "MIL", "ATT") if m["postes_dispo"][p] == 0]
        if postes_manquants:
            labels_manquants = ", ".join(POSTE_LIBELLES[p] for p in postes_manquants)
            details_postes = []
            for p_code in postes_manquants:
                tot_p = m["postes_tot"][p_code]
                if tot_p > 0:
                    details_postes.append(f"{POSTE_LIBELLES[p_code]} ({tot_p} blessé(s)/dispensé(s) sur cette période)")
                else:
                    details_postes.append(f"{POSTE_LIBELLES[p_code]} (aucun joueur enregistré)")
            recos_postes = []
            for p_code in postes_manquants:
                recos_postes.extend(_recommandations_joueurs(eq, p_code, globaux, limite=2))
            ajouter(
                "desequilibre-postes",
                "MOYENNE",
                f"Manque de {labels_manquants} ({'/'.join(postes_manquants)})",
                f"Aucun joueur disponible sur cette période — {' ; '.join(details_postes)}.",
                recos_postes[:4] or [{"categorie": "Effectif", "titre": f"Poste vacant : {labels_manquants}", "detail": "Aucun joueur libre disponible à ce poste pour le moment : prévoir un recrutement.", "score": None}],
            )

    if m["nb_staff"] == 0 or m["nb_scouts"] == 0:
        manque = []
        recos_enc = []
        if m["nb_staff"] == 0:
            manque.append("staff technique")
            for s in globaux["staff_actifs"]:
                if s.pk not in m["staff_ids"]:
                    recos_enc.append({
                        "categorie": "Staff disponible",
                        "titre": f"{s.prenom} {s.nom}",
                        "detail": "Membre du staff technique affectable à l'équipe.",
                        "score": None,
                    })
                    if len(recos_enc) >= 2:
                        break
        if m["nb_scouts"] == 0:
            manque.append("scout")
            for sc in globaux["scouts_actifs"]:
                if sc.pk not in m["scout_ids"]:
                    recos_enc.append({
                        "categorie": "Scout disponible",
                        "titre": f"{sc.prenom} {sc.nom}",
                        "detail": f"{sc.type or 'Scout'} · {sc.specialite_scout or 'Détection'}",
                        "score": None,
                    })
                    if len(recos_enc) >= 4:
                        break
        ajouter(
            "manque-encadrement",
            "MOYENNE",
            f"Manque de {' & '.join(manque)}",
            f"Encadrement incomplet pour {eq.nom} ({m['nb_staff']} staff, {m['nb_scouts']} scout).",
            recos_enc or [{"categorie": "Encadrement", "titre": "Compléter l'encadrement", "detail": "Assigner au moins 1 staff et 1 scout.", "score": None}],
        )

    penalite_cartons = m["cj_total"] + 2 * m["cr_total"]
    if m["cr_total"] >= 1 or (m["matchs_joues"] > 0 and penalite_cartons >= max(8, int(m["matchs_joues"] * 1.5))):
        ajouter(
            "indiscipline",
            "MOYENNE",
            f"Indiscipline ({m['cj_total']} CJ, {m['cr_total']} CR)",
            f"Accumulation de cartons pour {eq.nom} sur {m['matchs_joues']} match(s) terminé(s).",
            [
                {
                    "categorie": "Discipline",
                    "titre": "Briefing tactique et maîtrise émotionnelle",
                    "detail": "Analyser les fautes récurrentes avec l'entraîneur et ajuster l'intensité du pressing.",
                    "score": None,
                },
                {
                    "categorie": "Rotation effectif",
                    "titre": "Prévoir des remplaçants disponibles",
                    "detail": "Éviter les suspensions en doublant les postes exposés.",
                    "score": None,
                },
            ],
        )

    if m["matchs_joues"] >= 3 and ((m["victoires"] / m["matchs_joues"]) < 0.35 or m["diff_buts"] < -2):
        recos_perf = _recommandations_joueurs(eq, None, globaux, limite=3)
        recos_perf.append({
            "categorie": "Préparation",
            "titre": "Renforcer les séances tactiques et finition",
            "detail": f"Bilan actuel : {m['victoires']}V-{m['nuls']}N-{m['defaites']}D (différence de buts {m['diff_buts']:+d}).",
            "score": None,
        })
        ajouter(
            "faible-serie",
            "MOYENNE",
            "Faible série en matchs",
            f"{eq.nom} affiche {m['victoires']} victoire(s) sur {m['matchs_joues']} match(s) (diff {m['diff_buts']:+d}).",
            recos_perf,
        )

    if m["total_seances"] < 2 or (m["nb_scouts"] > 0 and m["nb_rapports"] == 0 and m["total_seances"] < 4):
        ajouter(
            "faible-activite",
            "MOYENNE",
            "Faible activité séances / scouting",
            f"{m['total_seances']} séance(s) d'entraînement et {m['nb_rapports']} rapport(s) de scouting enregistrés pour {eq.nom}.",
            [
                {
                    "categorie": "Planification",
                    "titre": "Programmer des séances ciblées",
                    "detail": "Convoquer les joueurs de l'équipe sur des séances Tactique / Finition.",
                    "score": None,
                },
                {
                    "categorie": "Scouting",
                    "titre": "Produire des rapports d'évaluation",
                    "detail": "Mobiliser les scouts pour évaluer l'effectif et recommander des renforts.",
                    "score": None,
                },
            ],
        )

    # Aligner la séparation Critiques (Sous-encadrée / Fragile) vs Moyennes (En progression)
    if cluster_css == "fragile":
        critiques_only = [a for a in alertes if a["priorite"] == "CRITIQUE"]
        if critiques_only:
            return critiques_only
        for a in alertes:
            a["priorite"] = "CRITIQUE"
            a["priorite_label"] = "Critique"
        if not alertes:
            ajouter(
                "fragilite-globale",
                "CRITIQUE",
                "Sous-encadrement global (profil Fragile)",
                f"{eq.nom} est classée « Sous-encadrée / Fragile » (score {item['score_global']}/100) et nécessite un renforcement prioritaire.",
                _recommandations_joueurs(eq, None, globaux, limite=3)
                + [{"categorie": "Encadrement", "titre": "Renforcer le staff et la préparation", "detail": "Assigner staff/scouts et planifier des séances régulières.", "score": None}],
            )
    elif cluster_css == "elite":
        return [a for a in alertes if a["priorite"] == "CRITIQUE" or a["code"] == "desequilibre-postes"]

    return alertes


def _points_forts_leader(leader):
    """Formule des explications lisibles des points forts de la meilleure équipe (#1)."""
    m = leader["metriques"]
    p = leader["piliers"]
    points = []
    if p["encadrement"] >= 18:
        points.append(
            f"Encadrement solide ({p['encadrement']}/25) : "
            f"président, entraîneur, {m['nb_staff']} staff et {m['nb_scouts']} scout(s)."
        )
    if p["effectif"] >= 18:
        points.append(
            f"Effectif équilibré ({p['effectif']}/25) : {m['nb_joueurs']} joueurs, "
            f"{m['taux_dispo_pct']}% disponibles, {m['couverture_postes']}/4 postes couverts."
        )
    if m["matchs_joues"] > 0:
        points.append(
            f"Performance en match ({p['performance']}/30) : {m['victoires']}V-{m['nuls']}N-{m['defaites']}D "
            f"(différence de buts {m['diff_buts']:+d})."
        )
    if m["total_seances"] > 0 or m["nb_rapports"] > 0:
        points.append(
            f"Préparation & scouting ({p['preparation']}/20) : {m['total_seances']} séance(s) "
            f"et {m['nb_rapports']} rapport(s) de scouting."
        )
    points.append(f"Profil K-Means : {leader['cluster_label']}.")
    return points


def executer_analyse_equipes(est_admin=False, user=None):
    """Exécute le pipeline complet : extraction SQLite -> K-Means -> Meilleure équipe parmi Élite structurée -> Classement & Alertes."""
    equipes = list(
        Equipe.objects.select_related("president", "entraineur")
        .prefetch_related("staff", "scouts", "joueurs")
        .order_by("nom")
    )
    if not equipes:
        return {
            "equipes_count": 0,
            "meilleure_equipe": None,
            "classement": [],
            "classement_elite": [],
            "classement_autres": [],
            "clusters_resume": [],
            "alertes": [],
            "stats_alertes": {"critiques": 0, "moyennes": 0, "total": 0},
            "kmeans_info": {"k": 0, "algorithme": "StandardScaler + KMeans (scikit-learn)"},
        }

    globaux = _collecter_donnees_globales()
    items = [_calculer_metriques_et_score(eq, globaux) for eq in equipes]
    kmeans_info = _appliquer_kmeans(items)

    # Sélectionner la meilleure équipe parmi le cluster « Élite structurée », puis trier les autres équipes
    cle_tri = lambda x: (-x["score_global"], -x["piliers"]["performance"], -x["piliers"]["effectif"], x["nom"])
    elite_items = sorted([x for x in items if x["cluster_css"] == "elite"], key=cle_tri)
    autres_items = sorted([x for x in items if x["cluster_css"] != "elite"], key=cle_tri)
    items = elite_items + autres_items

    leader = items[0]
    alertes_globales = []

    for idx, item in enumerate(items, start=1):
        item["rang"] = idx
        item["ecart_global"] = round(leader["score_global"] - item["score_global"], 1)
        item["ecarts_piliers"] = {
            cle: round(leader["piliers"][cle] - item["piliers"][cle], 1)
            for cle in ("encadrement", "effectif", "performance", "preparation")
        }
        eq_alertes = _generer_alertes_equipe(item, globaux, est_admin=est_admin)
        item["nb_critiques"] = sum(1 for a in eq_alertes if a["priorite"] == "CRITIQUE")
        item["nb_moyennes"] = sum(1 for a in eq_alertes if a["priorite"] == "MOYENNE")
        alertes_globales.extend(eq_alertes)

    # Trier les alertes : Critiques (Sous-encadrée / Fragile) d'abord, puis Moyennes (En progression)
    ordre_prio = {"CRITIQUE": 0, "MOYENNE": 1}
    scores_par_id = {it["id"]: it["score_global"] for it in items}
    alertes_globales.sort(
        key=lambda a: (ordre_prio.get(a["priorite"], 2), scores_par_id.get(a["equipe_id"], 0), a["equipe_nom"])
    )

    # Isolation stricte pour le rôle Président : uniquement ses propres équipes (toutes ses alertes, sans fuite)
    if not est_admin and user is not None:
        from .acces import equipes_de

        equipes_autorisees_ids = set(equipes_de(user).values_list("pk", flat=True))
        alertes_globales = [
            a for a in alertes_globales if a.get("equipe_id") in equipes_autorisees_ids
        ]
        for item in items:
            if item["id"] not in equipes_autorisees_ids:
                item["nb_critiques"] = 0
                item["nb_moyennes"] = 0
            else:
                eq_als = [a for a in alertes_globales if a.get("equipe_id") == item["id"]]
                item["nb_critiques"] = sum(1 for a in eq_als if a["priorite"] == "CRITIQUE")
                item["nb_moyennes"] = sum(1 for a in eq_als if a["priorite"] == "MOYENNE")

    # Résumé des clusters K-Means (sans afficher les scores, ordonné Élite -> En progression -> Fragile)
    ordre_clusters = [("Élite structurée", "elite"), ("En progression", "progression"), ("Sous-encadrée / Fragile", "fragile")]
    membres_par_cluster = defaultdict(list)
    for item in items:
        membres_par_cluster[(item["cluster_label"], item["cluster_css"])].append(item["nom"])

    clusters_resume = []
    for lbl, css in ordre_clusters:
        if (lbl, css) in membres_par_cluster or len(items) >= 3:
            noms = sorted(membres_par_cluster.get((lbl, css), []))
            clusters_resume.append({
                "label": lbl,
                "css": css,
                "count": len(noms),
                "equipes": noms,
            })

    # Sérialisation propre (retirer objets ORM et sets avant JSON)
    classement_serialise = []
    classement_elite = []
    classement_autres = []
    for item in items:
        met = dict(item["metriques"])
        met.pop("staff_ids", None)
        met.pop("scout_ids", None)
        entry = {
            "rang": item["rang"],
            "id": item["id"],
            "nom": item["nom"],
            "ville": item["ville"],
            "pays": item["pays"],
            "niveau": item["niveau"],
            "logo_url": item["logo_url"],
            "initiales": item["initiales"],
            "detail_url": item["detail_url"],
            "score_global": item["score_global"],
            "ecart_global": item["ecart_global"],
            "piliers": item["piliers"],
            "ecarts_piliers": item["ecarts_piliers"],
            "cluster_id": item["cluster_id"],
            "cluster_label": item["cluster_label"],
            "cluster_css": item["cluster_css"],
            "nb_critiques": item["nb_critiques"],
            "nb_moyennes": item["nb_moyennes"],
            "metriques": met,
        }
        classement_serialise.append(entry)
        if item["cluster_css"] == "elite":
            classement_elite.append(entry)
        else:
            classement_autres.append(entry)

    meilleure = dict(classement_serialise[0])
    meilleure["points_forts"] = _points_forts_leader(items[0])

    nb_crit = sum(1 for a in alertes_globales if a["priorite"] == "CRITIQUE")
    nb_moy = sum(1 for a in alertes_globales if a["priorite"] == "MOYENNE")

    return {
        "equipes_count": len(classement_serialise),
        "meilleure_equipe": meilleure,
        "classement": classement_serialise,
        "classement_elite": classement_elite,
        "classement_autres": classement_autres,
        "clusters_resume": clusters_resume,
        "alertes": alertes_globales,
        "stats_alertes": {
            "critiques": nb_crit,
            "moyennes": nb_moy,
            "total": len(alertes_globales),
        },
        "kmeans_info": kmeans_info,
    }


def alertes_pour_president(user, equipe_id=None):
    """Retourne uniquement les alertes des équipes présidées par ``user``."""
    from utilisateurApp.roles import est_president

    if not est_president(user):
        return []
    res = executer_analyse_equipes(est_admin=False, user=user)
    alertes = res.get("alertes", [])
    if equipe_id is not None:
        alertes = [a for a in alertes if a.get("equipe_id") == equipe_id]
    return alertes
