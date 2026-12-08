"""Étape « TRANSFORMER » de l'import (2/2) : contrôles qualité et comparaison.

`controler()` reçoit le format commun (voir importation.py) et des informations
déjà lues dans la base, et renvoie trois listes :
  - erreurs        : bloquantes, l'import ne peut pas être confirmé ;
  - avertissements : l'import est possible, mais l'utilisateur doit vérifier ;
  - differences    : valeur actuelle ↔ valeur du fichier, quand des stats existent déjà.

Comme importation.py, ce fichier ne touche pas à la base : il se teste en Python pur.
"""
from .importation import CHAMPS_STATS

LIBELLES = {
    "possession": "Possession (%)",
    "tirs": "Tirs",
    "tirs_cadres": "Tirs cadrés",
    "passes": "Passes",
    "passes_reussies": "Passes réussies",
    "corners": "Corners",
    "fautes": "Fautes",
}
# Mêmes limites que les champs de StatistiqueMatch
MAXIMUMS = {
    "possession": 100, "tirs": 99, "tirs_cadres": 99, "passes": 2000,
    "passes_reussies": 2000, "corners": 50, "fautes": 99,
}
# Valeur anormale : plus du double ou moins de la moitié de la moyenne de l'équipe,
# calculée sur au moins 3 matchs (sinon la moyenne n'est pas assez fiable)
MATCHS_MINIMUM_MOYENNE = 3
FACTEUR_ANORMAL = 2


def controler(donnees, match, correspondances, stats_actuelles=None, moyennes=None, deja_importe=False):
    """
    donnees         : format commun (2 équipes)
    match           : dict {"modifiable", "equipe_domicile_id", "equipe_exterieur_id",
                            "score_domicile", "score_exterieur", "noms": {id: nom}}
    correspondances : {nom dans le fichier: identifiant de l'équipe choisie}
    stats_actuelles : {identifiant d'équipe: {champ: valeur}} pour les stats déjà en base
    moyennes        : {identifiant d'équipe: {champ: moyenne, "nb_matchs": n}}
    deja_importe    : ce même fichier a déjà été appliqué à ce match
    """
    stats_actuelles = stats_actuelles or {}
    moyennes = moyennes or {}
    erreurs, avertissements, differences = [], [], []
    noms = match.get("noms", {})

    # 1. Le match doit pouvoir recevoir des statistiques
    if not match["modifiable"]:
        erreurs.append(
            "Ce match n'accepte pas de statistiques : il doit être « Terminé » "
            "et son résultat ne doit pas encore être validé."
        )

    # 2. Chaque équipe du fichier doit correspondre à une équipe différente du match
    equipes_match = {match["equipe_domicile_id"], match["equipe_exterieur_id"]}
    choisies = [correspondances.get(e["nom"]) for e in donnees["equipes"]]
    if None in choisies:
        manquants = [e["nom"] for e in donnees["equipes"] if correspondances.get(e["nom"]) is None]
        erreurs.append(f"Équipe(s) du fichier sans correspondance : {', '.join(manquants)}.")
    elif set(choisies) != equipes_match:
        erreurs.append("Les deux équipes du fichier doivent correspondre aux deux équipes de ce match, une chacune.")

    # 3. Règles sur les valeurs (mêmes règles que la saisie manuelle)
    for equipe in donnees["equipes"]:
        s, nom = equipe["stats"], equipe["nom"]
        for champ in CHAMPS_STATS:
            if s[champ] > MAXIMUMS[champ]:
                erreurs.append(f"{nom} : {LIBELLES[champ]} = {s[champ]}, maximum autorisé {MAXIMUMS[champ]}.")
        if s["tirs_cadres"] > s["tirs"]:
            erreurs.append(f"{nom} : plus de tirs cadrés ({s['tirs_cadres']}) que de tirs ({s['tirs']}).")
        if s["passes_reussies"] > s["passes"]:
            erreurs.append(f"{nom} : plus de passes réussies ({s['passes_reussies']}) que de passes ({s['passes']}).")
    total = sum(e["stats"]["possession"] for e in donnees["equipes"])
    if total != 100:
        erreurs.append(f"La possession des deux équipes doit faire 100 % (total : {total} %).")

    if erreurs:  # inutile de comparer des données invalides ou mal associées
        return {"erreurs": erreurs, "avertissements": avertissements, "differences": differences}

    par_equipe = {correspondances[e["nom"]]: e for e in donnees["equipes"]}

    # 4. Score : les buts du fichier doivent correspondre au score déjà saisi
    buts = [par_equipe[match["equipe_domicile_id"]]["buts"], par_equipe[match["equipe_exterieur_id"]]["buts"]]
    score = [match.get("score_domicile"), match.get("score_exterieur")]
    if None not in buts and None not in score and buts != score:
        erreurs.append(
            f"Le fichier indique un score de {buts[0]}-{buts[1]}, "
            f"mais le score saisi pour ce match est {score[0]}-{score[1]}."
        )

    # 5. Avertissements
    if deja_importe:
        avertissements.append("Ce fichier a déjà été importé pour ce match.")
    for identifiant, equipe in par_equipe.items():
        moyenne = moyennes.get(identifiant) or {}
        if moyenne.get("nb_matchs", 0) < MATCHS_MINIMUM_MOYENNE:
            continue
        for champ in CHAMPS_STATS:
            habituel, valeur = moyenne.get(champ), equipe["stats"][champ]
            if not habituel or champ == "possession":
                continue
            if valeur > habituel * FACTEUR_ANORMAL or valeur < habituel / FACTEUR_ANORMAL:
                avertissements.append(
                    f"{noms.get(identifiant, equipe['nom'])} : {LIBELLES[champ]} = {valeur}, "
                    f"habituellement {round(habituel, 1)} (moyenne sur {moyenne['nb_matchs']} matchs)."
                )

    # 6. Différences avec les statistiques déjà enregistrées
    for identifiant, equipe in par_equipe.items():
        actuelles = stats_actuelles.get(identifiant)
        if not actuelles:
            continue
        for champ in CHAMPS_STATS:
            if actuelles[champ] != equipe["stats"][champ]:
                differences.append({
                    "equipe_id": identifiant,
                    "equipe": noms.get(identifiant, equipe["nom"]),
                    "champ": champ,
                    "libelle": LIBELLES[champ],
                    "actuel": actuelles[champ],
                    "nouveau": equipe["stats"][champ],
                })

    return {"erreurs": erreurs, "avertissements": avertissements, "differences": differences}
