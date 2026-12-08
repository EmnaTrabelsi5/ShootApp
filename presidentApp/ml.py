"""Modèle supervisé régularisé (StandardScaler + Ridge) pour désigner le Meilleur Président de l'année.

Exclusivement réservé à l'Administrateur sur le module Présidents (`presidentApp`).
Utilise uniquement 5 variables clés pour éviter le surapprentissage sur un petit jeu de données,
avec évaluation par validation croisée LeaveOneOut (MAE).
"""
from datetime import date

import numpy as np
from django.urls import reverse
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import LeaveOneOut
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from equipeApp.ia import _calculer_metriques_et_score, _collecter_donnees_globales

from .models import President

FEATURE_LABELS = [
    "Ancienneté de présidence (mois)",
    "Nombre d'équipes dirigées",
    "Taux d'encadrement (%)",
    "Disponibilité de l'effectif (%)",
    "Préparation & scouting (%)",
]


def _anciennete_mois(date_debut):
    if not date_debut:
        return 0.0
    today = date.today()
    if date_debut > today:
        return 0.0
    mois = (today.year - date_debut.year) * 12 + (today.month - date_debut.month)
    if today.day < date_debut.day:
        mois -= 1
    return float(max(0, min(mois, 360)))


def _points_forts_president(entry):
    points = []
    if entry["nb_equipes"] > 0:
        noms = ", ".join(entry["equipes_noms"])
        points.append(
            f"Dirige {entry['nb_equipes']} équipe(s) ({noms}) avec un score moyen actuel de {entry['score_actuel']}/100."
        )
    else:
        points.append("Aucune équipe actuellement rattachée.")

    evo = entry["evolution"]
    evo_str = f"+{evo}" if evo >= 0 else f"{evo}"
    points.append(
        f"Score projeté par le modèle Ridge : {entry['score_predit']}/100 ({evo_str} pts vs score actuel)."
    )

    f = entry["features"]
    if f["taux_encadrement"] >= 70.0:
        points.append(f"Encadrement technique solide ({f['taux_encadrement']:.0f}% de complétude).")
    if f["taux_disponibilite"] >= 75.0:
        points.append(f"Bonne gestion de l'effectif ({f['taux_disponibilite']:.0f}% de joueurs disponibles).")
    if f["taux_preparation"] >= 50.0:
        points.append(f"Forte dynamique d'entraînement et de scouting ({f['taux_preparation']:.0f}%).")
    if entry["duree_presidence"] and entry["duree_presidence"] != "Non renseignée":
        points.append(f"Expérience à la présidence : {entry['duree_presidence']}.")
    return points[:4]


def executer_classement_presidents():
    """Entraîne StandardScaler + Ridge sur 5 variables clés, évalue via LeaveOneOut (MAE) et classe les présidents."""
    presidents = list(
        President.objects.prefetch_related(
            "equipes",
            "equipes__president",
            "equipes__entraineur",
            "equipes__staff",
            "equipes__scouts",
            "equipes__joueurs",
        ).order_by("nom", "prenom")
    )

    if not presidents:
        return {
            "presidents_count": 0,
            "meilleur_president": None,
            "classement": [],
            "ml_info": {
                "algorithme": "StandardScaler + Ridge (scikit-learn)",
                "alpha": 2.0,
                "validation": "LeaveOneOut",
                "mae": None,
                "nb_variables": len(FEATURE_LABELS),
                "variables": FEATURE_LABELS,
            },
        }

    globaux = _collecter_donnees_globales()
    lignes = []

    for p in presidents:
        equipes_p = sorted(p.equipes.all(), key=lambda eq: eq.nom)
        metriques_eq = [_calculer_metriques_et_score(eq, globaux) for eq in equipes_p]
        nb_eq = len(metriques_eq)
        anc_mois = _anciennete_mois(p.date_debut_presidence)

        if nb_eq > 0:
            score_actuel = round(sum(m["score_global"] for m in metriques_eq) / nb_eq, 1)
            taux_enc = round(sum((m["piliers"]["encadrement"] / 25.0) * 100.0 for m in metriques_eq) / nb_eq, 1)
            taux_dispo = round(
                sum(
                    (m["metriques"]["nb_disponibles"] / m["metriques"]["nb_joueurs"]) * 100.0
                    if m["metriques"]["nb_joueurs"] > 0
                    else 0.0
                    for m in metriques_eq
                )
                / nb_eq,
                1,
            )
            taux_prep = round(sum((m["piliers"]["preparation"] / 20.0) * 100.0 for m in metriques_eq) / nb_eq, 1)
        else:
            score_actuel = 0.0
            taux_enc = 0.0
            taux_dispo = 0.0
            taux_prep = 0.0

        vecteur = [anc_mois, float(nb_eq), taux_enc, taux_dispo, taux_prep]

        lignes.append({
            "id": p.pk,
            "nom_complet": p.nom_complet,
            "initiales": p.initiales,
            "photo_url": p.photo.url if p.photo else "",
            "detail_url": reverse("presidents:detail", args=[p.pk]),
            "nationalite": p.nationalite or "Non renseignée",
            "duree_presidence": p.duree_presidence,
            "nb_equipes": nb_eq,
            "equipes_noms": [eq.nom for eq in equipes_p],
            "score_actuel": score_actuel,
            "score_predit": score_actuel,
            "evolution": 0.0,
            "vecteur": vecteur,
            "features": {
                "anciennete_mois": round(anc_mois, 1),
                "nb_equipes": nb_eq,
                "taux_encadrement": taux_enc,
                "taux_disponibilite": taux_dispo,
                "taux_preparation": taux_prep,
            },
        })

    # Entraînement supervisé sur les présidents ayant au moins une équipe (ou tous si < 2 avec équipe)
    indices_train = [i for i, l in enumerate(lignes) if l["nb_equipes"] > 0]
    if len(indices_train) < 2 and len(lignes) >= 2:
        indices_train = list(range(len(lignes)))

    mae_cv = None
    if len(indices_train) >= 2:
        X_train = np.array([lignes[i]["vecteur"] for i in indices_train], dtype=float)
        y_train = np.array([lignes[i]["score_actuel"] for i in indices_train], dtype=float)

        # Validation croisée LeaveOneOut
        loo = LeaveOneOut()
        y_pred_loo = []
        y_true_loo = []
        for tr_idx, te_idx in loo.split(X_train):
            modele_cv = make_pipeline(StandardScaler(), Ridge(alpha=2.0))
            modele_cv.fit(X_train[tr_idx], y_train[tr_idx])
            pred = float(np.clip(modele_cv.predict(X_train[te_idx])[0], 0.0, 100.0))
            y_pred_loo.append(pred)
            y_true_loo.append(float(y_train[te_idx][0]))
        mae_cv = round(float(mean_absolute_error(y_true_loo, y_pred_loo)), 2)

        # Ajustement final régularisé sur le sous-ensemble d'entraînement
        modele_final = make_pipeline(StandardScaler(), Ridge(alpha=2.0))
        modele_final.fit(X_train, y_train)

        for l in lignes:
            if l["nb_equipes"] == 0 and len([x for x in lignes if x["nb_equipes"] > 0]) >= 2:
                l["score_predit"] = 0.0
                l["evolution"] = 0.0
            else:
                pred_val = float(
                    np.clip(modele_final.predict(np.array([l["vecteur"]], dtype=float))[0], 0.0, 100.0)
                )
                l["score_predit"] = round(pred_val, 1)
                l["evolution"] = round(l["score_predit"] - l["score_actuel"], 1)

    # Classement : présidents avec équipe(s) en premier, triés par score prédit puis score actuel
    lignes.sort(
        key=lambda l: (
            0 if l["nb_equipes"] > 0 else 1,
            -l["score_predit"],
            -l["score_actuel"],
            -l["features"]["anciennete_mois"],
            l["nom_complet"],
        )
    )

    classement = []
    for idx, l in enumerate(lignes, start=1):
        item = dict(l)
        item.pop("vecteur", None)
        item["rang"] = idx
        classement.append(item)

    meilleur = dict(classement[0])
    meilleur["points_forts"] = _points_forts_president(meilleur)

    return {
        "presidents_count": len(classement),
        "meilleur_president": meilleur,
        "classement": classement,
        "ml_info": {
            "algorithme": "StandardScaler + Ridge (scikit-learn)",
            "alpha": 2.0,
            "validation": "LeaveOneOut",
            "mae": mae_cv,
            "nb_variables": len(FEATURE_LABELS),
            "variables": FEATURE_LABELS,
        },
    }
