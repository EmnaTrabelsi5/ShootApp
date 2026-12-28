"""Joueurs similaires : trouve les profils statistiques les plus proches d'un joueur (IA locale, sans clé API).

Les étapes :
1. construire_profils : résume chaque joueur à partir de ses matchs VALIDÉS (moyennes par 90 minutes…).
2. On garde les joueurs du même poste avec un échantillon suffisant (5 apparitions et 450 minutes).
3. StandardScaler met tous les critères sur la même échelle, puis NearestNeighbors (k plus proches
   voisins) cherche les profils les plus proches.
4. La distance devient un indice de similarité de 0 à 100, et on montre les critères qui rapprochent
   ou séparent les deux joueurs.

L'indice compare des statistiques : ce n'est ni une note de niveau, ni une probabilité de réussite.
"""
import math

from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import StandardScaler

from joueurApp.models import Joueur, Performance

APPARITIONS_MIN = 5
MINUTES_MIN = 450

LIBELLES = {
    "buts": "Buts / 90 min",
    "passes": "Passes décisives / 90 min",
    "tirs": "Tirs / 90 min",
    "cartons": "Cartons jaunes / 90 min",
    "titulaire": "Titularisations (%)",
    "minutes": "Minutes par match",
    "encaisses": "Buts encaissés par l'équipe / match",
    "sans_but": "Matchs sans but encaissé (%)",
}

_JEU = ("titulaire", "minutes")
_ATTAQUE = ("buts", "passes", "tirs")
_DEFENSE = ("encaisses", "sans_but")

# Critères comparés selon le poste : les buts d'un gardien ne disent rien de lui
CRITERES = {
    Joueur.Poste.GARDIEN: _DEFENSE + _JEU,
    Joueur.Poste.DEFENSEUR: _DEFENSE + _ATTAQUE + ("cartons",) + _JEU,
    Joueur.Poste.MILIEU: _ATTAQUE + ("cartons",) + _JEU,
    Joueur.Poste.ATTAQUANT: _ATTAQUE + ("cartons",) + _JEU,
}


def construire_profils(poste):
    """{id du joueur: profil} pour les joueurs actifs du poste ayant joué des matchs validés."""
    totaux = {}
    performances = Performance.objects.filter(
        joueur__poste=poste,
        joueur__is_active=True,
        match__valide_par__isnull=False,
        minutes_jouees__gt=0,
    ).values_list(
        "joueur_id", "joueur__equipe_id", "minutes_jouees", "titulaire", "buts", "passes_decisives", "tirs",
        "cartons_jaunes", "match__equipe_domicile_id", "match__equipe_exterieur_id",
        "match__score_domicile", "match__score_exterieur",
    )
    for (joueur_id, equipe_id, minutes, titulaire, buts, passes, tirs, cartons,
         domicile_id, exterieur_id, score_domicile, score_exterieur) in performances:
        t = totaux.setdefault(joueur_id, dict.fromkeys(
            ("apparitions", "minutes", "titulaire", "buts", "passes", "tirs", "cartons",
             "matchs_equipe", "encaisses", "sans_but"), 0))
        t["apparitions"] += 1
        t["minutes"] += minutes
        t["titulaire"] += int(titulaire)
        t["buts"] += buts
        t["passes"] += passes
        t["tirs"] += tirs
        t["cartons"] += cartons

        # Un match joué avec un ancien club ne permet pas de savoir quel score était « contre » lui
        if equipe_id == domicile_id:
            contre = score_exterieur
        elif equipe_id == exterieur_id:
            contre = score_domicile
        else:
            contre = None
        if contre is not None:
            t["matchs_equipe"] += 1
            t["encaisses"] += contre
            t["sans_but"] += int(contre == 0)

    profils = {}
    for joueur_id, t in totaux.items():
        par_90 = 90 / t["minutes"]
        connus = t["matchs_equipe"]
        profils[joueur_id] = {
            "apparitions": t["apparitions"],
            "minutes_totales": t["minutes"],
            "buts": t["buts"] * par_90,
            "passes": t["passes"] * par_90,
            "tirs": t["tirs"] * par_90,
            "cartons": t["cartons"] * par_90,
            "titulaire": 100 * t["titulaire"] / t["apparitions"],
            "minutes": t["minutes"] / t["apparitions"],
            "encaisses": t["encaisses"] / connus if connus else None,
            "sans_but": 100 * t["sans_but"] / connus if connus else None,
        }
    return profils


def est_comparable(profil, poste):
    """Assez de matchs, et tous les critères du poste sont connus."""
    return (
        profil is not None
        and profil["apparitions"] >= APPARITIONS_MIN
        and profil["minutes_totales"] >= MINUTES_MIN
        and all(profil[critere] is not None for critere in CRITERES[poste])
    )


def ids_comparables():
    """Joueurs qui ont assez de matchs validés pour être proposés sur la page."""
    return {
        pk
        for poste in CRITERES
        for pk, profil in construire_profils(poste).items()
        if est_comparable(profil, poste)
    }


def indice_similarite(distance, nombre_criteres):
    """Distance entre deux profils -> 0 à 100. Identiques = 100 ; un écart-type d'écart par critère = 61."""
    ecart_moyen = distance / math.sqrt(nombre_criteres)
    return round(100 * math.exp(-ecart_moyen ** 2 / 2))


def _comparer(critere, profil_cible, profil, ecart):
    decimales = 0 if critere in ("titulaire", "minutes", "sans_but") else 2
    return {
        "libelle": LIBELLES[critere],
        "cible": f"{profil_cible[critere]:.{decimales}f}".replace(".", ","),
        "candidat": f"{profil[critere]:.{decimales}f}".replace(".", ","),
        "ecart": abs(ecart),
    }


def trouver_similaires(cible, limite=6):
    """Joueurs les plus proches de `cible`, au même poste et dans une autre équipe.

    Renvoie {"profil", "resultats", "nombre_compares", "raison"} ; `raison` explique l'absence de résultat.
    """
    profils = construire_profils(cible.poste)
    profil_cible = profils.get(cible.pk)
    reponse = {"profil": profil_cible, "resultats": [], "nombre_compares": 0, "raison": ""}
    if not est_comparable(profil_cible, cible.poste):
        joues = profil_cible or {"apparitions": 0, "minutes_totales": 0}
        reponse["raison"] = (
            f"Pas assez de données pour comparer ce joueur : {joues['apparitions']} apparition(s) et "
            f"{joues['minutes_totales']} min en matchs validés "
            f"(minimum : {APPARITIONS_MIN} apparitions et {MINUTES_MIN} min)."
        )
        return reponse

    # L'échelle est apprise sur tous les joueurs comparables du poste, y compris les coéquipiers
    ids = [pk for pk, profil in profils.items() if est_comparable(profil, cible.poste)]
    criteres = CRITERES[cible.poste]
    echelle = StandardScaler().fit([[profils[pk][c] for c in criteres] for pk in ids])

    candidats = {
        joueur.pk: joueur
        for joueur in Joueur.objects.filter(pk__in=ids).exclude(pk=cible.pk).select_related("equipe")
        if cible.equipe_id is None or joueur.equipe_id != cible.equipe_id
    }
    if not candidats:
        reponse["raison"] = "Aucun autre joueur de ce poste n'a assez de matchs validés."
        return reponse

    ordre = sorted(candidats)
    vecteurs = echelle.transform([[profils[pk][c] for c in criteres] for pk in ordre])
    vecteur_cible = echelle.transform([[profil_cible[c] for c in criteres]])
    voisins = NearestNeighbors(n_neighbors=min(limite, len(ordre))).fit(vecteurs)
    distances, positions = voisins.kneighbors(vecteur_cible)

    for distance, position in zip(distances[0], positions[0]):
        pk = ordre[position]
        ecarts = vecteurs[position] - vecteur_cible[0]
        comparaison = [
            _comparer(critere, profil_cible, profils[pk], ecart)
            for critere, ecart in zip(criteres, ecarts)
        ]
        tries = sorted(comparaison, key=lambda ligne: ligne["ecart"])
        reponse["resultats"].append({
            "joueur": candidats[pk],
            "similarite": indice_similarite(distance, len(criteres)),
            "profil": profils[pk],
            "comparaison": comparaison,
            "points_communs": [ligne["libelle"] for ligne in tries[:2]],
            # Un écart d'au moins un demi écart-type mérite d'être signalé
            "difference": tries[-1]["libelle"] if tries[-1]["ecart"] >= 0.5 else "",
        })
    reponse["nombre_compares"] = len(ordre)
    return reponse
