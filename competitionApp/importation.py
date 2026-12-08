"""Étape « TRANSFORMER » de l'import (1/2) : lire un fichier et produire le FORMAT COMMUN.

Quel que soit le fichier d'origine (CSV simple ou événements StatsBomb), le résultat
a toujours la même forme, ce qui permet aux contrôles et au chargement d'ignorer
d'où viennent les données :

    {
        "source": "CSV" ou "STATSBOMB",
        "equipes": [
            {"nom": "Barcelona", "buts": 3,
             "stats": {"possession": 81, "tirs": 25, "tirs_cadres": 9, "passes": 917,
                       "passes_reussies": 820, "corners": 7, "fautes": 7}},
            {...},           # toujours exactement 2 équipes
        ],
    }

Ce fichier ne dépend pas de la base de données : il se teste en Python pur.
"""
import csv
import difflib
import io
import json
import unicodedata

CHAMPS_STATS = ["possession", "tirs", "tirs_cadres", "passes", "passes_reussies", "corners", "fautes"]
COLONNES_CSV = ["equipe"] + CHAMPS_STATS  # colonne facultative en plus : « buts »


class ErreurFormat(Exception):
    """Le fichier ne peut pas être lu. `erreurs` contient un message par problème trouvé."""

    def __init__(self, erreurs):
        self.erreurs = erreurs if isinstance(erreurs, list) else [erreurs]
        super().__init__(" ; ".join(self.erreurs))


def normaliser(texte):
    """« Tirs cadrés » -> « tirs_cadres » ; « Espérance ST » -> « esperance st »."""
    sans_accents = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()
    return " ".join(sans_accents.lower().split())


def decoder_texte(contenu):
    """Excel enregistre souvent en UTF-8 avec BOM, parfois en Windows-1252."""
    for encodage in ("utf-8-sig", "cp1252"):
        try:
            return contenu.decode(encodage)
        except UnicodeDecodeError:
            continue
    raise ErreurFormat("Encodage du fichier non reconnu (enregistrez-le en UTF-8).")


# ---------------------------------------------------------------------------
# Fichier CSV simple : une ligne par équipe
# ---------------------------------------------------------------------------

def lire_csv(contenu):
    texte = decoder_texte(contenu)
    try:
        dialecte = csv.Sniffer().sniff(texte[:2048], delimiters=";,\t")
    except csv.Error:
        class dialecte(csv.excel):  # sans toucher au dialecte « excel » global
            delimiter = ";" if texte.count(";") > texte.count(",") else ","
    lignes = [ligne for ligne in csv.reader(io.StringIO(texte), dialecte) if any(c.strip() for c in ligne)]
    if not lignes:
        raise ErreurFormat("Le fichier CSV est vide.")

    entetes = [normaliser(c).replace(" ", "_") for c in lignes[0]]
    manquantes = [c for c in COLONNES_CSV if c not in entetes]
    if manquantes:
        raise ErreurFormat(
            f"Colonnes manquantes : {', '.join(manquantes)}. "
            f"Colonnes attendues : {';'.join(COLONNES_CSV)} (et « buts », facultative)."
        )
    donnees = lignes[1:]
    if len(donnees) != 2:
        raise ErreurFormat(f"Le fichier doit contenir exactement 2 lignes d'équipes (trouvé : {len(donnees)}).")

    erreurs, equipes = [], []
    for numero, ligne in enumerate(donnees, start=2):  # ligne 1 = en-têtes
        valeurs = dict(zip(entetes, (c.strip() for c in ligne)))
        nom = valeurs.get("equipe", "")
        if not nom:
            erreurs.append(f"Ligne {numero} : le nom de l'équipe est vide.")
        stats = {}
        for champ in CHAMPS_STATS:
            brut = valeurs.get(champ, "")
            if not brut.isdigit():
                erreurs.append(f"Ligne {numero} : « {champ} » doit être un nombre entier positif (trouvé : « {brut} »).")
            else:
                stats[champ] = int(brut)
        buts = valeurs.get("buts", "")
        if buts and not buts.isdigit():
            erreurs.append(f"Ligne {numero} : « buts » doit être un nombre entier positif.")
        equipes.append({"nom": nom, "stats": stats, "buts": int(buts) if buts.isdigit() else None})
    if erreurs:
        raise ErreurFormat(erreurs)
    return {"source": "CSV", "equipes": equipes}


# ---------------------------------------------------------------------------
# Événements StatsBomb : ~3 000 actions -> statistiques calculées
# ---------------------------------------------------------------------------

TIRS_CADRES = {"Goal", "Saved", "Saved to Post"}
PERIODE_TIRS_AU_BUT = 5  # la séance de tirs au but ne compte pas dans les statistiques


def nom_equipe(evenement):
    return (evenement.get("team") or {}).get("name")


def lire_statsbomb(contenu):
    try:
        evenements = json.loads(decoder_texte(contenu))
    except json.JSONDecodeError as erreur:
        raise ErreurFormat(f"Le fichier n'est pas un JSON valide (ligne {erreur.lineno}).")
    if not isinstance(evenements, list) or not evenements or not all(
        isinstance(e, dict) and "type" in e and "team" in e for e in evenements
    ):
        raise ErreurFormat("Ce JSON n'est pas un fichier d'événements StatsBomb (data/events/<match>.json).")

    noms = []
    for evenement in evenements:
        nom = nom_equipe(evenement)
        if nom and nom not in noms:
            noms.append(nom)
    if len(noms) != 2:
        raise ErreurFormat(f"Un match doit opposer 2 équipes (trouvé : {len(noms)}).")

    stats = {nom: dict.fromkeys(CHAMPS_STATS, 0) for nom in noms}
    buts = dict.fromkeys(noms, 0)
    duree_possession = dict.fromkeys(noms, 0.0)

    for evenement in evenements:
        if evenement.get("period") == PERIODE_TIRS_AU_BUT:
            continue
        type_ = (evenement.get("type") or {}).get("name")
        equipe = nom_equipe(evenement)
        if equipe not in stats:
            continue
        s = stats[equipe]
        if type_ == "Pass":
            details = evenement.get("pass") or {}
            s["passes"] += 1
            if "outcome" not in details:  # pas de résultat d'échec = passe réussie
                s["passes_reussies"] += 1
            if (details.get("type") or {}).get("name") == "Corner":
                s["corners"] += 1
        elif type_ == "Shot":
            resultat = ((evenement.get("shot") or {}).get("outcome") or {}).get("name")
            s["tirs"] += 1
            if resultat in TIRS_CADRES:
                s["tirs_cadres"] += 1
            if resultat == "Goal":
                buts[equipe] += 1
        elif type_ == "Foul Committed":
            s["fautes"] += 1
        elif type_ == "Own Goal For":  # but contre son camp, compté pour l'équipe qui en profite
            buts[equipe] += 1
        # Possession : temps passé par chaque équipe avec le ballon
        equipe_en_possession = (evenement.get("possession_team") or {}).get("name")
        if equipe_en_possession in duree_possession:
            duree_possession[equipe_en_possession] += float(evenement.get("duration") or 0)

    # Possession en % : sur le temps si disponible, sinon sur la part des passes
    a, b = noms
    total_temps = duree_possession[a] + duree_possession[b]
    total_passes = stats[a]["passes"] + stats[b]["passes"]
    if total_temps > 0:
        part_a = duree_possession[a] * 100 / total_temps
    elif total_passes > 0:
        part_a = stats[a]["passes"] * 100 / total_passes
    else:
        part_a = 50
    stats[a]["possession"] = round(part_a)
    stats[b]["possession"] = 100 - stats[a]["possession"]  # le total fait toujours 100

    return {
        "source": "STATSBOMB",
        "equipes": [{"nom": nom, "stats": stats[nom], "buts": buts[nom]} for nom in noms],
    }


def lire(source, contenu):
    """Point d'entrée : choisit le bon lecteur selon la source."""
    if source == "CSV":
        return lire_csv(contenu)
    if source == "STATSBOMB":
        return lire_statsbomb(contenu)
    raise ErreurFormat(f"Source inconnue : {source}")


# ---------------------------------------------------------------------------
# Correspondance des noms d'équipes
# ---------------------------------------------------------------------------

SEUIL_RESSEMBLANCE = 0.6


def suggerer_equipe(nom_externe, equipes):
    """Propose l'équipe de l'application dont le nom ressemble le plus au nom du fichier.
    `equipes` : liste de couples (identifiant, nom). Renvoie l'identifiant, ou None
    si aucune ne ressemble assez (ratio de ressemblance < 0,6)."""
    cible = normaliser(nom_externe)
    meilleur, meilleur_ratio = None, 0
    for identifiant, nom in equipes:
        ratio = difflib.SequenceMatcher(None, cible, normaliser(nom)).ratio()
        if ratio > meilleur_ratio:
            meilleur, meilleur_ratio = identifiant, ratio
    return meilleur if meilleur_ratio >= SEUIL_RESSEMBLANCE else None


def modele_csv():
    """Contenu du modèle CSV téléchargeable (séparateur « ; » pour Excel en français)."""
    return (
        ";".join(COLONNES_CSV + ["buts"]) + "\r\n"
        + "Espérance ST;58;14;6;512;441;7;11;2\r\n"
        + "Club Africain;42;9;3;371;298;4;15;1\r\n"
    )
