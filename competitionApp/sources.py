"""Étape « EXTRAIRE » de l'import : récupérer le contenu brut des données.

Deux origines possibles, qui renvoient le même dictionnaire :
    {"source": "CSV" | "STATSBOMB", "contenu": <octets>, "nom_fichier": ...,
     "empreinte": <SHA-256>, "reference_externe": ...}

1. Un fichier envoyé depuis le PC (CSV ou JSON d'événements StatsBomb).
2. Les données ouvertes de StatsBomb, lues directement sur GitHub.

Sécurité : l'utilisateur ne tape jamais d'adresse. Le serveur ne contacte QUE
l'adresse ADRESSE_STATSBOMB, complétée par des numéros vérifiés (entiers).
Sinon, on pourrait faire appeler n'importe quelle adresse au serveur (faille SSRF).
"""
import hashlib
import json
import urllib.error
import urllib.request

TAILLE_MAX_FICHIER = 10 * 1024 * 1024        # 10 Mo pour un fichier envoyé
TAILLE_MAX_TELECHARGEMENT = 15 * 1024 * 1024  # 15 Mo pour un fichier StatsBomb
DELAI_RESEAU = 10                             # secondes avant d'abandonner
DUREE_CACHE = 60 * 60                         # les listes StatsBomb sont gardées 1 heure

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


def telecharger_json(chemin, cle_cache=None):
    """Télécharge et lit un JSON ; les listes (compétitions, matchs) sont mises en cache."""
    from django.core.cache import cache

    if cle_cache:
        en_cache = cache.get(cle_cache)
        if en_cache is not None:
            return en_cache
    try:
        donnees = json.loads(telecharger(chemin).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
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
    """Télécharge le fichier d'événements d'un match (non mis en cache : ~3 Mo)."""
    match_id = entier(match_id, "Match")
    contenu = telecharger(f"events/{match_id}.json")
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
    return telecharger_json(f"lineups/{match_id}.json")
