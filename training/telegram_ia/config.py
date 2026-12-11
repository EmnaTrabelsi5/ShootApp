"""
Configuration des appels Telegram, lue dans training/telegram_ia/.env (jamais dans le code).

Copier `.env.exemple` en `.env` et remplir les clés. Sans clés Telegram, rien n'est mis en file d'attente.
"""
import os
from pathlib import Path

DOSSIER = Path(__file__).resolve().parent
FICHIER_ENV = DOSSIER / ".env"
DONNEES = DOSSIER / "donnees"            # file d'attente, journal, session Telegram, audios et cartes


def _lire_env(fichier=FICHIER_ENV):
    valeurs = {}
    if fichier.exists():
        for ligne in fichier.read_text(encoding="utf-8").splitlines():
            ligne = ligne.strip()
            if not ligne or ligne.startswith("#") or "=" not in ligne:
                continue
            cle, val = ligne.split("=", 1)
            valeurs[cle.strip()] = val.strip().strip('"').strip("'")
    return valeurs


def get(cle, defaut=""):
    """Variable d'environnement en priorité, sinon le fichier .env, sinon la valeur par défaut."""
    return os.environ.get(cle) or _lire_env().get(cle) or defaut


def telegram_configure():
    return bool(get("TELEGRAM_API_ID") and get("TELEGRAM_API_HASH"))


def api_id():
    return int(get("TELEGRAM_API_ID", "0"))


def api_hash():
    return get("TELEGRAM_API_HASH")


def indicatif_pays():
    return get("INDICATIF_PAYS", "+216")          # Tunisie par défaut


def voix():
    """Voix Microsoft (edge-tts) des morceaux en derja : tunisienne (femme) par défaut."""
    return get("VOIX_TTS", "ar-TN-ReemNeural")


def voix_francaise():
    """Voix Microsoft (edge-tts) des mots français."""
    return get("VOIX_TTS_FR", "fr-FR-DeniseNeural")


def vitesse_voix():
    """Débit de la voix Microsoft (« -10% » = un peu plus lent, mieux articulé)."""
    return get("VITESSE_VOIX", "-5%")


def openrouter_cle(moteur=""):
    """Clé OpenRouter des voix HeyGen et Fish Audio. Une clé propre à un moteur
    (OPENROUTER_API_KEY_HEYGEN, OPENROUTER_API_KEY_FISH) passe avant la clé commune OPENROUTER_API_KEY."""
    return (moteur and get(f"OPENROUTER_API_KEY_{moteur.upper()}")) or get("OPENROUTER_API_KEY")


def openrouter_cles(moteur):
    """Clés essayées dans l'ordre : la clé du moteur, puis sa clé de secours (OPENROUTER_API_KEY_FISH_SECOURS,
    OPENROUTER_API_KEY_HEYGEN_SECOURS) si la première échoue (crédit épuisé, quota, clé refusée…)."""
    cles = [openrouter_cle(moteur), get(f"OPENROUTER_API_KEY_{moteur.upper()}_SECOURS")]
    return [c for i, c in enumerate(cles) if c and c not in cles[:i]]


MOTEURS = ("heygen", "fish", "microsoft")


def moteur_tts():
    """« heygen » ou « fish » (OpenRouter, modèles gratuits, il faut la clé), sinon « microsoft » (edge-tts, sans clé)."""
    choix = get("MOTEUR_TTS", "microsoft").lower()
    return choix if choix in ("heygen", "fish") and openrouter_cle(choix) else "microsoft"


def ordre_moteurs():
    """Voix essayées dans l'ordre : le moteur choisi, puis Fish, puis HeyGen (si leur clé existe), puis Microsoft."""
    secours = [m for m in ("fish", "heygen") if m != moteur_tts() and openrouter_cle(m)]
    return [moteur_tts(), *secours, "microsoft"] if moteur_tts() != "microsoft" else ["microsoft"]


def voix_masculine():
    """La voix se présente comme « l'assistant » (homme) ou « l'assistante » (femme).
    GENRE_VOIX=homme|femme ; par défaut : homme pour Fish Audio, femme pour HeyGen (nadine) et Microsoft (Reem)."""
    genre = get("GENRE_VOIX", "").lower()
    return genre == "homme" if genre in ("homme", "femme") else moteur_tts() == "fish"


def modele_heygen():
    return get("MODELE_HEYGEN", "heygen/heygen-voice-1-turbo:free")


def voix_heygen():
    return get("VOIX_HEYGEN", "nadine")


def modele_fish():
    return get("MODELE_FISH", "fish-audio/s3-pro:free")


def voix_fish():
    """Identifiant d'une voix de la bibliothèque Fish Audio (fish.audio). Vide : voix par défaut du modèle."""
    return get("VOIX_FISH", "")


def nom_club():
    return get("NOM_CLUB", "YALLA")


def session():
    DONNEES.mkdir(exist_ok=True)
    return str(DONNEES / "shootapp_appels")
