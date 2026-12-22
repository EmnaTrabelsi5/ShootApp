"""Étape « EXTRAIRE » de l'import : récupérer le contenu brut des données.

Deux origines possibles, qui renvoient le même dictionnaire :
    {"source": "CSV" | "STATSBOMB", "contenu": <octets>, "nom_fichier": ...,
     "empreinte": <SHA-256>, "reference_externe": ...}

1. Un fichier envoyé depuis le PC (CSV ou JSON d'événements StatsBomb).
2. Les données ouvertes de StatsBomb, lues directement sur GitHub. Les événements et les
   compositions d'un match sont gardés en copie locale compressée (DOSSIER_LOCAL) : on ne
   les télécharge qu'une fois, et ils restent disponibles sans Internet.

Sécurité : l'utilisateur ne tape jamais d'adresse. Le serveur ne contacte QUE
l'adresse ADRESSE_STATSBOMB, complétée par des numéros vérifiés (entiers).
Sinon, on pourrait faire appeler n'importe quelle adresse au serveur (faille SSRF).
"""
import gzip
import hashlib
import json
import urllib.error
import urllib.request
import zlib
from pathlib import Path

TAILLE_MAX_FICHIER = 10 * 1024 * 1024        # 10 Mo pour un fichier envoyé
TAILLE_MAX_TELECHARGEMENT = 15 * 1024 * 1024  # 15 Mo pour un fichier StatsBomb
DELAI_RESEAU = 10                             # secondes avant d'abandonner
DUREE_CACHE = 60 * 60                         # les listes StatsBomb sont gardées 1 heure

# Copies locales des matchs StatsBomb (dossier ignoré par Git, peut être supprimé sans danger)
DOSSIER_LOCAL = Path(__file__).resolve().parent / "donnees_statsbomb"

# Dépôt des données ouvertes (StatsBomb appartient maintenant à Hudl)
ADRESSE_STATSBOMB = "https://raw.githubusercontent.com/hudl/open-data/master/data/"
MENTION_STATSBOMB = "Données : StatsBomb (Hudl) — données ouvertes, usage non commercial."

EXTENSIONS = {".csv": "CSV", ".json": "STATSBOMB"}


class ErreurSource(Exception):
    """Impossible de récupérer les données (fichier refusé, réseau indisponible…)."""


def empreinte(contenu):
    """« Code-barres » du fichier : deux fichiers identiques ont la même empreinte."""
    return hashlib.sha256(contenu).hexdigest()


# ---------------------------------------------------------------------------
# 1. Fichier envoyé depuis le PC
# ---------------------------------------------------------------------------

def lire_fichier_envoye(fichier):
    """`fichier` : fichier envoyé par un formulaire Django (request.FILES)."""
    nom = fichier.name
    extension = nom[nom.rfind("."):].lower() if "." in nom else ""
    if extension not in EXTENSIONS:
        raise ErreurSource("Format non accepté : envoyez un fichier .csv ou un fichier .json StatsBomb.")
    if fichier.size > TAILLE_MAX_FICHIER:
        raise ErreurSource(f"Fichier trop volumineux ({fichier.size // 1024} Ko, maximum 10 Mo).")
    contenu = b"".join(fichier.chunks())
    if not contenu.strip():
        raise ErreurSource("Le fichier est vide.")
    return {
        "source": EXTENSIONS[extension],
        "contenu": contenu,
        "nom_fichier": nom,
        "empreinte": empreinte(contenu),
        "reference_externe": "",
    }


# ---------------------------------------------------------------------------
# 2. StatsBomb en direct (GitHub)
# ---------------------------------------------------------------------------

def telecharger(chemin):
    """Télécharge ADRESSE_STATSBOMB + chemin. `chemin` est toujours construit par ce
    fichier à partir de numéros entiers, jamais à partir d'un texte de l'utilisateur."""
    requete = urllib.request.Request(ADRESSE_STATSBOMB + chemin, headers={"User-Agent": "YALLA-ShootApp"})
    try:
        with urllib.request.urlopen(requete, timeout=DELAI_RESEAU) as reponse:
            contenu = reponse.read(TAILLE_MAX_TELECHARGEMENT + 1)
    except urllib.error.HTTPError as erreur:
        if erreur.code == 404:
            raise ErreurSource("Ces données n'existent pas chez StatsBomb.")
        raise ErreurSource(f"StatsBomb a répondu par une erreur ({erreur.code}). Réessayez plus tard.")
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ErreurSource(
            "Impossible de joindre StatsBomb (pas de connexion Internet ?). "
            "Vous pouvez aussi envoyer le fichier depuis votre PC."
        )
    if len(contenu) > TAILLE_MAX_TELECHARGEMENT:
        raise ErreurSource("Le fichier StatsBomb est anormalement volumineux.")
    return contenu


def ecrire_fichier(chemin, contenu):
    """Enregistre un fichier local ; il n'apparaît qu'une fois complet. C'est un confort : en cas
    d'échec (disque plein, dossier protégé…), l'application marche quand même."""
    provisoire = chemin.with_suffix(".tmp")
    try:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        provisoire.write_bytes(contenu)
        provisoire.replace(chemin)
    except OSError:
        pass


def lire_copie(chemin):
    """Copie locale d'un fichier StatsBomb, ou None (absente ou abîmée)."""
    try:
        return gzip.decompress((DOSSIER_LOCAL / f"{chemin}.gz").read_bytes())
    except (OSError, EOFError, zlib.error):
        return None


def garder_copie(chemin, contenu):
    """Garde une copie locale compressée, sauf si le contenu n'est pas un JSON valide."""
    try:
        json.loads(contenu.decode("utf-8"))
    except ValueError:
        return
    ecrire_fichier(DOSSIER_LOCAL / f"{chemin}.gz", gzip.compress(contenu))


def telecharger_avec_copie(chemin):
    """Fichier d'un match (il ne change plus) : copie locale si elle existe, sinon téléchargement.
    Comme pour `telecharger`, `chemin` est construit à partir d'un numéro entier."""
    contenu = lire_copie(chemin)
    if contenu is None:
        contenu = telecharger(chemin)
        garder_copie(chemin, contenu)
    return contenu


def telecharger_liste(chemin):
    """Liste (compétitions, matchs) : StatsBomb peut la modifier, donc Internet d'abord ;
    la copie locale sert seulement si StatsBomb ne répond pas."""
    try:
        contenu = telecharger(chemin)
    except ErreurSource:
        contenu = lire_copie(chemin)
        if contenu is None:
            raise
        return contenu
    garder_copie(chemin, contenu)
    return contenu


def telecharger_json(chemin, cle_cache=None):
    """Télécharge et lit une liste JSON (compétitions, matchs), gardée en cache si `cle_cache`."""
    from django.core.cache import cache

    if cle_cache:
        en_cache = cache.get(cle_cache)
        if en_cache is not None:
            return en_cache
    try:
        donnees = json.loads(telecharger_liste(chemin).decode("utf-8"))
    except ValueError:
        raise ErreurSource("La réponse de StatsBomb n'est pas un JSON valide.")
    if cle_cache:
        cache.set(cle_cache, donnees, DUREE_CACHE)
    return donnees


def entier(valeur, nom):
    try:
        return int(valeur)
    except (TypeError, ValueError):
        raise ErreurSource(f"{nom} invalide.")


def competitions_statsbomb():
    """Liste des couples compétition / saison disponibles, triés par nom puis saison."""
    brutes = telecharger_json("competitions.json", "statsbomb:competitions")
    competitions = [{
        "competition_id": c.get("competition_id"),
        "season_id": c.get("season_id"),
        "valeur": f"{c.get('competition_id')}:{c.get('season_id')}",  # valeur de la liste déroulante
        "libelle": f"{c.get('competition_name', '?')} · {c.get('season_name', '?')}",
        "pays": c.get("country_name", ""),
    } for c in brutes if c.get("competition_id") is not None and c.get("season_id") is not None]
    return sorted(competitions, key=lambda c: c["libelle"])


def matchs_statsbomb(competition_id, season_id):
    """Matchs d'une compétition / saison, avec équipes, date et score."""
    competition_id = entier(competition_id, "Compétition")
    season_id = entier(season_id, "Saison")
    brutes = telecharger_json(
        f"matches/{competition_id}/{season_id}.json", f"statsbomb:matchs:{competition_id}:{season_id}"
    )
    matchs = []
    for m in brutes:
        domicile = (m.get("home_team") or {}).get("home_team_name", "?")
        exterieur = (m.get("away_team") or {}).get("away_team_name", "?")
        matchs.append({
            "match_id": m.get("match_id"),
            "date": m.get("match_date", ""),
            "domicile": domicile,
            "exterieur": exterieur,
            "score_domicile": m.get("home_score"),
            "score_exterieur": m.get("away_score"),
            "libelle": f"{m.get('match_date', '')} · {domicile} {m.get('home_score', '?')}–{m.get('away_score', '?')} {exterieur}",
        })
    return sorted(matchs, key=lambda m: m["date"])


def evenements_statsbomb(match_id):
    """Fichier d'événements d'un match (~3 Mo), gardé en copie locale."""
    match_id = entier(match_id, "Match")
    contenu = telecharger_avec_copie(f"events/{match_id}.json")
    return {
        "source": "STATSBOMB",
        "contenu": contenu,
        "nom_fichier": f"events/{match_id}.json",
        "empreinte": empreinte(contenu),
        "reference_externe": str(match_id),
    }


def compositions_statsbomb(match_id):
    """Compositions d'un match (joueurs, numéros, postes, minutes d'entrée et de sortie)."""
    match_id = entier(match_id, "Match")
    try:
        return json.loads(telecharger_avec_copie(f"lineups/{match_id}.json").decode("utf-8"))
    except ValueError:
        raise ErreurSource("La réponse de StatsBomb n'est pas un JSON valide.")
