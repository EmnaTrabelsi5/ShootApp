"""Métiers IA avancés pour le module Équipes :
- Jumeau Tactique & Style de jeu (StandardScaler + PCA + Similarité Cosinus sur StatistiqueMatch & EvenementMatch)
- Stratège « Chemin Optimal » (Optimisation combinatoire MILP via scipy.optimize.milp + K-Means)
"""
from collections import defaultdict

import numpy as np
from django.db.models import Avg, Count
from scipy.optimize import Bounds, LinearConstraint, milp
from sklearn.decomposition import PCA
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.preprocessing import StandardScaler

from competitionApp.models import EvenementMatch, Match, StatistiqueMatch
from entraineurApp.models import Entraineur
from joueurApp.models import Joueur, Performance
from scoutApp.services import collecter_candidats, recommander_joueurs

from .ia import (
    POSTE_LIBELLES,
    _appliquer_kmeans,
    _calculer_metriques_et_score,
    _collecter_donnees_globales,
)
from .models import Equipe

# ───────────────────────────────────────────────────────────────────────────
# 1. MÉTIER IA #4 : JUMEAU TACTIQUE & STYLE DE JEU
# ───────────────────────────────────────────────────────────────────────────

TACTIQUE_LABELS = [
    ("possession", "Possession", "%"),
    ("tirs_match", "Tirs / match", ""),
    ("precision_tirs", "Précision de tirs", "%"),
    ("passes_match", "Passes / match", ""),
    ("precision_passes", "Précision de passes", "%"),
    ("corners_match", "Corners / match", ""),
    ("fautes_match", "Fautes / match", ""),
    ("cartons_match", "Cartons pondérés / match", ""),
    ("buts_tardifs_pct", "Buts après 70'", "%"),
]


def _extraire_vecteurs_tactiques():
    """Construit le profil tactique complet de chaque équipe ayant des statistiques de match."""
    equipes = list(Equipe.objects.order_by("nom"))
    stats_par_eq = {
        r["equipe_id"]: r
        for r in StatistiqueMatch.objects.values("equipe_id").annotate(
            n=Count("id"),
            pos=Avg("possession"),
            tirs=Avg("tirs"),
            tc=Avg("tirs_cadres"),
            passes=Avg("passes"),
            pr=Avg("passes_reussies"),
            fautes=Avg("fautes"),
            cor=Avg("corners"),
        )
    }

    matchs_par_eq = defaultdict(int)
    for m in Match.objects.filter(statut=Match.Statut.TERMINE).only("equipe_domicile_id", "equipe_exterieur_id"):
        matchs_par_eq[m.equipe_domicile_id] += 1
        matchs_par_eq[m.equipe_exterieur_id] += 1

    evts = defaultdict(lambda: {"buts": 0, "buts_tardifs": 0, "cj": 0, "cr": 0})
    for ev in EvenementMatch.objects.filter(
        type_evenement__in=[
            EvenementMatch.TypeEvenement.BUT,
            EvenementMatch.TypeEvenement.PENALTY,
            EvenementMatch.TypeEvenement.CARTON_JAUNE,
            EvenementMatch.TypeEvenement.CARTON_ROUGE,
        ]
    ).only("equipe_id", "type_evenement", "minute"):
        d = evts[ev.equipe_id]
        if ev.type_evenement in (EvenementMatch.TypeEvenement.BUT, EvenementMatch.TypeEvenement.PENALTY):
            d["buts"] += 1
            if (ev.minute or 0) >= 70:
                d["buts_tardifs"] += 1
        elif ev.type_evenement == EvenementMatch.TypeEvenement.CARTON_JAUNE:
            d["cj"] += 1
        else:
            d["cr"] += 1

    profils = []
    for eq in equipes:
        s = stats_par_eq.get(eq.pk)
        if not s or not s["n"]:
            continue
        nb_m = max(1, matchs_par_eq.get(eq.pk) or s["n"])
        tirs = float(s["tirs"] or 0.0)
        tc = float(s["tc"] or 0.0)
        passes = float(s["passes"] or 0.0)
        pr = float(s["pr"] or 0.0)
        ev = evts[eq.pk]

        prec_tirs = (tc / tirs * 100.0) if tirs > 0 else 0.0
        prec_passes = (pr / passes * 100.0) if passes > 0 else 0.0
        cartons_m = (ev["cj"] + 2.0 * ev["cr"]) / nb_m
        buts_tardifs = (ev["buts_tardifs"] / ev["buts"] * 100.0) if ev["buts"] > 0 else 0.0

        valeurs = {
            "possession": round(float(s["pos"] or 0.0), 1),
            "tirs_match": round(tirs, 1),
            "precision_tirs": round(prec_tirs, 1),
            "passes_match": round(passes, 0),
            "precision_passes": round(prec_passes, 1),
            "corners_match": round(float(s["cor"] or 0.0), 1),
            "fautes_match": round(float(s["fautes"] or 0.0), 1),
            "cartons_match": round(cartons_m, 2),
            "buts_tardifs_pct": round(buts_tardifs, 1),
        }
        vecteur = [
            float(s["pos"] or 0.0),
            tirs,
            prec_tirs,
            passes,
            prec_passes,
            float(s["cor"] or 0.0),
            float(s["fautes"] or 0.0),
            cartons_m,
            buts_tardifs,
        ]
        profils.append({
            "equipe_id": eq.pk,
            "equipe_nom": eq.nom,
            "nb_matchs_stats": int(s["n"]),
            "valeurs": valeurs,
            "vecteur": vecteur,
        })
    return profils


def _nommer_style(z_row):
    """Associe un label tactique clair aux z-scores d'une équipe."""
    z_pos, z_tirs, z_prec_t, z_passes, z_prec_p, z_cor, z_fautes, z_cart, z_tard = z_row
    contrôle = (z_pos + z_passes + z_prec_p) / 3.0
    offensif = (z_tirs + z_cor + z_prec_t) / 3.0
    pressing = (z_fautes + z_cart - 0.5 * z_pos) / 2.0
    direct = (-z_pos + z_tirs + z_prec_t) / 2.5

    scores = [
        (contrôle, "Contrôle & Possession"),
        (offensif, "Offensif & Grand volume"),
        (pressing, "Pressing intense & Duel"),
        (direct, "Transition rapide & Jeu direct"),
    ]
    meilleur_val, meilleur_style = max(scores, key=lambda x: x[0])
    if meilleur_val < 0.35:
        return "Jeu équilibré & Polyvalent"
    if z_tard >= 0.8 and meilleur_val < 0.9:
        return f"{meilleur_style} · Fort en fin de match"
    return meilleur_style


def analyser_jumeaux_tactiques(equipe_id=None):
    """Calcule la matrice de similarité tactique (StandardScaler + PCA + Cosinus) pour les équipes."""
    profils = _extraire_vecteurs_tactiques()
    if len(profils) < 2:
        return {
            "disponible": False,
            "nb_equipes": len(profils),
            "cible": None,
            "ligue": None,
        }

    X = np.array([p["vecteur"] for p in profils], dtype=float)
    scaler = StandardScaler()
    Z = scaler.fit_transform(X)

    # Remplacer éventuels écarts-types nuls par 0
    Z = np.nan_to_num(Z, nan=0.0, posinf=0.0, neginf=0.0)
    sim_mat = cosine_similarity(Z)

    n_comp = min(2, Z.shape[0], Z.shape[1])
    pca_var = 0.0
    if n_comp >= 1:
        pca = PCA(n_components=n_comp, random_state=42)
        coords = pca.fit_transform(Z)
        pca_var = round(float(np.sum(pca.explained_variance_ratio_) * 100.0), 1)
    else:
        coords = np.zeros((len(profils), 2))

    moyennes_ligue = {
        cle: round(float(np.mean(X[:, idx])), 1)
        for idx, (cle, _lbl, _unit) in enumerate(TACTIQUE_LABELS)
    }

    for idx, p in enumerate(profils):
        p["z"] = Z[idx]
        p["style"] = _nommer_style(Z[idx])
        p["pca"] = (round(float(coords[idx, 0]), 2), round(float(coords[idx, 1]) if coords.shape[1] > 1 else 0.0, 2))

        # Top 3 caractéristiques marquantes vs moyenne de la ligue
        traits = []
        for f_idx, (cle, lbl, unit) in enumerate(TACTIQUE_LABELS):
            z_val = float(Z[idx, f_idx])
            if abs(z_val) >= 0.45:
                tendance = "au-dessus" if z_val > 0 else "en dessous"
                traits.append((abs(z_val), f"{lbl} : {p['valeurs'][cle]}{unit} ({tendance} moy. {moyennes_ligue[cle]}{unit})"))
        traits.sort(key=lambda x: -x[0])
        p["traits"] = [t[1] for t in traits[:3]]

    # Paires les plus proches de toute la ligue
    meilleure_paire = None
    meilleur_score_paire = -2.0
    for i in range(len(profils)):
        for j in range(i + 1, len(profils)):
            s_val = float(sim_mat[i, j])
            if s_val > meilleur_score_paire:
                meilleur_score_paire = s_val
                meilleure_paire = (profils[i], profils[j], round((s_val + 1.0) * 50.0, 1))

    # Résumé global ligue
    top_pos = max(profils, key=lambda p: p["valeurs"]["possession"])
    top_off = max(profils, key=lambda p: p["valeurs"]["tirs_match"])
    top_agg = max(profils, key=lambda p: p["valeurs"]["fautes_match"])
    top_late = max(profils, key=lambda p: p["valeurs"]["buts_tardifs_pct"])

    ligue = {
        "nb_equipes": len(profils),
        "pca_variance_pct": pca_var,
        "moyennes": moyennes_ligue,
        "top_possession": {"equipe_id": top_pos["equipe_id"], "nom": top_pos["equipe_nom"], "val": top_pos["valeurs"]["possession"]},
        "top_offensif": {"equipe_id": top_off["equipe_id"], "nom": top_off["equipe_nom"], "val": top_off["valeurs"]["tirs_match"]},
        "top_pressing": {"equipe_id": top_agg["equipe_id"], "nom": top_agg["equipe_nom"], "val": top_agg["valeurs"]["fautes_match"]},
        "top_fin_match": {"equipe_id": top_late["equipe_id"], "nom": top_late["equipe_nom"], "val": top_late["valeurs"]["buts_tardifs_pct"]},
        "paire_jumelle": (
            {
                "a": meilleure_paire[0]["equipe_nom"],
                "a_id": meilleure_paire[0]["equipe_id"],
                "b": meilleure_paire[1]["equipe_nom"],
                "b_id": meilleure_paire[1]["equipe_id"],
                "similarite_pct": meilleure_paire[2],
            }
            if meilleure_paire
            else None
        ),
    }

    cible = None
    if equipe_id is not None:
        idx_cible = next((i for i, p in enumerate(profils) if p["equipe_id"] == int(equipe_id)), None)
        if idx_cible is not None:
            p_cible = profils[idx_cible]
            voisins = []
            for j, p_autre in enumerate(profils):
                if j == idx_cible:
                    continue
                sim_pct = round((float(sim_mat[idx_cible, j]) + 1.0) * 50.0, 1)
                voisins.append((sim_pct, p_autre))
            voisins.sort(key=lambda x: (-x[0], x[1]["equipe_nom"]))

            jumeaux = []
            for sim_pct, p_v in voisins[:3]:
                # 2 différences principales avec ce jumeau
                diffs = []
                for f_idx, (cle, lbl, unit) in enumerate(TACTIQUE_LABELS):
                    ecart_z = abs(float(p_cible["z"][f_idx] - p_v["z"][f_idx]))
                    diffs.append((ecart_z, f"{lbl} ({p_cible['valeurs'][cle]}{unit} vs {p_v['valeurs'][cle]}{unit})"))
                diffs.sort(key=lambda x: -x[0])
                jumeaux.append({
                    "equipe_id": p_v["equipe_id"],
                    "equipe_nom": p_v["equipe_nom"],
                    "style": p_v["style"],
                    "similarite_pct": sim_pct,
                    "differences": [d[1] for d in diffs[:2]],
                })

            sim_opp, p_opp = voisins[-1]
            cible = {
                "equipe_id": p_cible["equipe_id"],
                "equipe_nom": p_cible["equipe_nom"],
                "nb_matchs_stats": p_cible["nb_matchs_stats"],
                "style": p_cible["style"],
                "valeurs": p_cible["valeurs"],
                "traits": p_cible["traits"],
                "jumeaux": jumeaux,
                "style_oppose": {
                    "equipe_id": p_opp["equipe_id"],
                    "equipe_nom": p_opp["equipe_nom"],
                    "style": p_opp["style"],
                    "similarite_pct": sim_opp,
                },
            }

    return {
        "disponible": True,
        "nb_equipes": len(profils),
        "cible": cible,
        "ligue": ligue,
    }


# ───────────────────────────────────────────────────────────────────────────
# 2. MÉTIER IA #6 : STRATÈGE « CHEMIN OPTIMAL » (MILP scipy.optimize.milp)
# ───────────────────────────────────────────────────────────────────────────

def _scores_joueurs_reels(joueurs_ids):
    """Calcule un score de qualité sportive (0..10) depuis les performances réelles en match."""
    if not joueurs_ids:
        return {}
    agg = defaultdict(lambda: {"minutes": 0, "buts": 0, "passes": 0, "tirs": 0})
    for p in Performance.objects.filter(joueur_id__in=joueurs_ids).only(
        "joueur_id", "minutes_jouees", "buts", "passes_decisives", "tirs"
    ):
        d = agg[p.joueur_id]
        d["minutes"] += p.minutes_jouees or 0
        d["buts"] += p.buts or 0
        d["passes"] += p.passes_decisives or 0
        d["tirs"] += p.tirs or 0

    scores = {}
    for jid, d in agg.items():
        if d["minutes"] <= 0:
            scores[jid] = 0.5
        else:
            contrib_90 = (d["buts"] * 1.2 + d["passes"]) * 90.0 / d["minutes"]
            scores[jid] = round(min(10.0, 2.0 + contrib_90 * 5.0), 2)
    return scores


def _construire_pool_milp(item_cible, globaux):
    """Construit les variables binaires candidates et leurs gains marginaux pour MILP."""
    eq = item_cible["equipe"]
    m = item_cible["metriques"]
    variables = []

    # 1. Président (+7.0 pts si absent)
    if not m["a_president"]:
        cands_p = list(globaux["presidents_libres"][:3])
        if not cands_p:
            cands_p = [p for p in globaux["presidents_actifs"] if p.pk != eq.president_id][:2]
        for idx, p in enumerate(cands_p):
            est_libre = p in globaux["presidents_libres"]
            variables.append({
                "groupe": "president",
                "action_type": "assign_president",
                "target_id": p.pk,
                "label": p.nom_complet,
                "badge": "Président libre" if est_libre else "Président disponible",
                "raison": (
                    "Sans équipe actuellement — apporte +7.0 pts immédiats."
                    if est_libre
                    else f"Dirige {p.nb_eq} équipe(s) — le moins chargé."
                ),
                "confirm_text": f"Affecter {p.nom_complet} comme président de {eq.nom} ?",
                "gain": 7.0,
                "qualite": (3.0 if est_libre else 1.5) - idx * 0.05,
                "poste": None,
                "disponible": True,
            })

    # 2. Entraîneur (+8.0 pts si absent)
    if not m["a_entraineur"]:
        for idx, e in enumerate(globaux["entraineurs_libres"][:3]):
            est_princ = e.type == Entraineur.TypeEntraineur.PRINCIPAL
            type_lbl = e.get_type_display() or "Entraîneur"
            spec_lbl = e.get_specialite_display() or "Polyvalent"
            variables.append({
                "groupe": "entraineur",
                "action_type": "assign_entraineur",
                "target_id": e.pk,
                "label": f"{e.prenom} {e.nom}",
                "badge": "Entraîneur principal libre" if est_princ else f"{type_lbl} libre",
                "raison": f"{type_lbl} · {spec_lbl} — apporte +8.0 pts immédiats.",
                "confirm_text": f"Affecter {e.prenom} {e.nom} comme entraîneur de {eq.nom} ?",
                "gain": 8.0,
                "qualite": (4.0 if est_princ else 2.0) - idx * 0.05,
                "poste": None,
                "disponible": True,
            })

    # 3. Scouts (+3.5 pts chacun jusqu'à 2 : 2.5 encadrement + 1.0 préparation)
    besoin_scout = max(0, 2 - m["nb_scouts"])
    if besoin_scout > 0:
        dispo_sc = [sc for sc in globaux["scouts_actifs"] if sc.pk not in m["scout_ids"]]
        for idx, sc in enumerate(dispo_sc[: min(4, besoin_scout + 1)]):
            variables.append({
                "groupe": "scout",
                "action_type": "add_scout",
                "target_id": sc.pk,
                "label": f"{sc.prenom} {sc.nom}",
                "badge": "Scout disponible",
                "raison": f"{sc.type or 'Scout'} · {sc.specialite_scout or 'Détection'} (+2.5 encadrement, +1.0 prép).",
                "confirm_text": f"Affecter le scout {sc.prenom} {sc.nom} à {eq.nom} ?",
                "gain": 3.5,
                "qualite": 2.5 - idx * 0.05,
                "poste": None,
                "disponible": True,
            })

    # 4. Staff (+2.5 pts chacun jusqu'à 2)
    besoin_staff = max(0, 2 - m["nb_staff"])
    if besoin_staff > 0:
        dispo_st = [st for st in globaux["staff_actifs"] if st.pk not in m["staff_ids"]]
        for idx, st in enumerate(dispo_st[: min(4, besoin_staff + 1)]):
            variables.append({
                "groupe": "staff",
                "action_type": "add_staff",
                "target_id": st.pk,
                "label": f"{st.prenom} {st.nom}",
                "badge": "Staff disponible",
                "raison": "Membre du staff technique actif (+2.5 pts encadrement).",
                "confirm_text": f"Ajouter {st.prenom} {st.nom} au staff technique de {eq.nom} ?",
                "gain": 2.5,
                "qualite": 2.0 - idx * 0.05,
                "poste": None,
                "disponible": True,
            })

    # 5. Joueurs ciblés uniquement si effectif < 11 ou poste non couvert ou taux blessés >= 30 %
    postes_manquants = [p for p in ("GB", "DEF", "MIL", "ATT") if m["postes_dispo"][p] == 0]
    besoin_taille = max(0, 11 - m["nb_joueurs"])
    taux_bl = (m["nb_blesses"] / m["nb_joueurs"]) if m["nb_joueurs"] > 0 else 0.0

    if postes_manquants or besoin_taille > 0 or taux_bl >= 0.30:
        cands_j = globaux["joueurs_candidats"]
        # Prioriser les joueurs sans club pour éviter les transferts inutiles si des joueurs libres existent
        cands_libres = [j for j in cands_j if j.equipe_id is None]
        cands_source = cands_libres if len(cands_libres) >= max(4, len(postes_manquants)) else cands_j
        perf_scores = _scores_joueurs_reels([j.pk for j in cands_source if j.equipe_id != eq.pk])
        recos_par_poste = []
        deja_j = set()

        for p_code in postes_manquants:
            for r in recommander_joueurs(eq, p_code, cands_source, globaux["recommandations"], limite=2):
                if r["id"] not in deja_j:
                    deja_j.add(r["id"])
                    recos_par_poste.append((p_code, True, r))

        if besoin_taille > len(postes_manquants):
            for r in recommander_joueurs(eq, None, cands_source, globaux["recommandations"], limite=6):
                if r["id"] not in deja_j:
                    deja_j.add(r["id"])
                    recos_par_poste.append((None, False, r))

        joueurs_by_id = {j.pk: j for j in cands_source}
        for p_code, est_poste_manquant, r in recos_par_poste:
            j = joueurs_by_id.get(r["id"])
            if not j or j.statut != Joueur.Statut.DISPONIBLE:
                continue
            gain_taille = (9.0 / 11.0) if besoin_taille > 0 else 0.0
            gain_poste = 2.0 if (m["postes_tot"].get(j.poste, 0) == 0) else (0.5 if m["postes_dispo"].get(j.poste, 0) == 0 else 0.0)
            gain_estime = round(gain_taille + gain_poste + (0.4 if taux_bl >= 0.30 else 0.0), 2)
            if gain_estime <= 0.1:
                continue
            perf_q = perf_scores.get(j.pk, 0.5)
            scout_q = (r["score"] / 20.0) if r.get("score") is not None else 0.0
            libre_q = 1.5 if j.equipe_id is None else 0.0
            qualite = libre_q + perf_q + scout_q
            detail_perf = f"Note perf match {perf_q:.1f}/10" if j.pk in perf_scores else "Profil disponible"
            variables.append({
                "groupe": f"joueur_{j.poste}" if est_poste_manquant else "joueur_libre",
                "action_type": "add_joueur",
                "target_id": j.pk,
                "label": f"{j.prenom} {j.nom} ({j.get_poste_display()})",
                "badge": f"{j.get_poste_display()} libre" if j.equipe_id is None else f"{j.get_poste_display()} · autre club",
                "raison": f"{detail_perf} · {POSTE_LIBELLES.get(j.poste, j.poste)} (+~{gain_estime:.1f} pts).",
                "confirm_text": (
                    f"Affecter {j.prenom} {j.nom} ({j.get_poste_display()}) à {eq.nom} ?"
                    if j.equipe_id is None
                    else f"Attention : {j.prenom} {j.nom} appartient à {j.equipe}. Confirmer son transfert vers {eq.nom} ?"
                ),
                "gain": gain_estime,
                "qualite": qualite,
                "poste": j.poste,
                "disponible": True,
            })

    return variables, besoin_scout, besoin_staff, postes_manquants, besoin_taille


def _resoudre_milp_k(variables, besoin_scout, besoin_staff, postes_manquants, besoin_taille, budget_k):
    """Résout le programme linéaire mixte (MILP) pour choisir les <= K actions optimales."""
    n = len(variables)
    if n == 0 or budget_k <= 0:
        return []

    # Objectif : maximiser (gain + petit bonus qualité) -> minimiser -(gain + 0.05 * qualite)
    c = np.array([-(v["gain"] + 0.05 * v["qualite"]) for v in variables], dtype=float)
    integrality = np.ones(n, dtype=int)
    bounds = Bounds(np.zeros(n), np.ones(n))

    rows = []
    upper = []

    def add_cap(indices, max_val):
        if indices:
            row = np.zeros(n, dtype=float)
            row[indices] = 1.0
            rows.append(row)
            upper.append(float(max_val))

    # Budget total <= K
    add_cap(list(range(n)), budget_k)
    # Caps par catégorie
    add_cap([i for i, v in enumerate(variables) if v["groupe"] == "president"], 1)
    add_cap([i for i, v in enumerate(variables) if v["groupe"] == "entraineur"], 1)
    add_cap([i for i, v in enumerate(variables) if v["groupe"] == "scout"], max(0, besoin_scout))
    add_cap([i for i, v in enumerate(variables) if v["groupe"] == "staff"], max(0, besoin_staff))

    for p_code in postes_manquants:
        add_cap([i for i, v in enumerate(variables) if v["groupe"] == f"joueur_{p_code}"], 1)

    joueurs_idx = [i for i, v in enumerate(variables) if v["action_type"] == "add_joueur"]
    max_joueurs = max(len(postes_manquants), besoin_taille, 2 if joueurs_idx else 0)
    add_cap(joueurs_idx, min(max_joueurs, 4))

    A = np.vstack(rows)
    constraints = LinearConstraint(A, -np.inf * np.ones(len(upper)), np.array(upper, dtype=float))

    res = milp(c=c, integrality=integrality, bounds=bounds, constraints=constraints)
    if not res.success or res.x is None:
        return []

    choisis = [variables[i] for i, val in enumerate(res.x) if val > 0.5]
    choisis.sort(key=lambda v: (-v["gain"], -v["qualite"]))
    return choisis


def calculer_chemin_optimal_milp(equipe_id, _simuler_fn, _card_fn):
    """Calcule via MILP la combinaison optimale d'actions pour maximiser le score ou monter de groupe K-Means."""
    equipes = list(
        Equipe.objects.select_related("president", "entraineur")
        .prefetch_related("staff", "scouts", "joueurs")
        .order_by("nom")
    )
    globaux = _collecter_donnees_globales()
    items = [_calculer_metriques_et_score(eq, globaux) for eq in equipes]
    _appliquer_kmeans(items)

    item_cible = next((it for it in items if it["id"] == int(equipe_id)), None)
    if not item_cible:
        return None

    variables, besoin_scout, besoin_staff, postes_manquants, besoin_taille = _construire_pool_milp(
        item_cible, globaux
    )
    if not variables:
        return {
            "equipe_id": item_cible["id"],
            "equipe_nom": item_cible["nom"],
            "score_avant": item_cible["score_global"],
            "score_apres": item_cible["score_global"],
            "delta_score": 0.0,
            "cluster_avant": item_cible["cluster_label"],
            "cluster_apres": item_cible["cluster_label"],
            "etapes": [],
            "palier_montee": None,
            "solveur": "scipy.optimize.milp",
        }

    # Explorer la frontière de Pareto pour K = 1 .. min(7, len(variables))
    rang_cluster = {"Sous-encadrée / Fragile": 0, "En progression": 1, "Élite structurée": 2}
    rang_depart = rang_cluster.get(item_cible["cluster_label"], 1)

    max_k = min(8, len(variables))
    solutions = []
    signatures_vues = set()
    palier_montee = None

    for k in range(1, max_k + 1):
        choisis = _resoudre_milp_k(variables, besoin_scout, besoin_staff, postes_manquants, besoin_taille, k)
        if not choisis:
            continue
        sig = tuple(sorted((v["action_type"], v["target_id"]) for v in choisis))
        if sig in signatures_vues:
            continue
        signatures_vues.add(sig)

        mods = [
            {"action_type": v["action_type"], "poste": v["poste"], "disponible": v["disponible"]}
            for v in choisis
        ]
        sim = _simuler_fn(item_cible, items, mods)
        entry = {"k": len(choisis), "choisis": choisis, "sim": sim}
        solutions.append(entry)

        if palier_montee is None and rang_cluster.get(sim["cluster_apres"], 0) > rang_depart:
            palier_montee = {
                "nb_etapes": len(choisis),
                "score_apres": sim["score_apres"],
                "delta_score": sim["delta_score"],
                "cluster_apres": sim["cluster_apres"],
                "labels": [v["label"] for v in choisis],
            }

    if not solutions:
        return None

    # Prendre la combinaison donnant le meilleur score réel avec le minimum d'étapes
    meilleure = max(solutions, key=lambda s: (s["sim"]["score_apres"], -s["k"]))

    etapes_cards = [
        _card_fn(
            item_cible,
            items,
            v["action_type"],
            v["target_id"],
            v["label"],
            v["badge"],
            v["raison"],
            v["confirm_text"],
            poste=v["poste"],
            disponible=v["disponible"],
        )
        for v in meilleure["choisis"]
    ]

    return {
        "equipe_id": item_cible["id"],
        "equipe_nom": item_cible["nom"],
        "score_avant": meilleure["sim"]["score_avant"],
        "score_apres": meilleure["sim"]["score_apres"],
        "delta_score": meilleure["sim"]["delta_score"],
        "cluster_avant": meilleure["sim"]["cluster_avant"],
        "cluster_apres": meilleure["sim"]["cluster_apres"],
        "change_cluster": meilleure["sim"]["change_cluster"],
        "etapes": etapes_cards,
        "palier_montee": palier_montee,
        "solveur": "scipy.optimize.milp",
    }
