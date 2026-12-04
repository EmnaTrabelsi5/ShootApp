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


def openrouter_cle():
    """Clé OpenRouter : sert uniquement à la voix HeyGen (MOTEUR_TTS=heygen)."""
    return get("OPENROUTER_API_KEY")


def moteur_tts():
    """« heygen » (OpenRouter, modèle gratuit), sinon « microsoft » (edge-tts, sans clé)."""
    return "heygen" if get("MOTEUR_TTS", "microsoft").lower() == "heygen" and openrouter_cle() else "microsoft"


def modele_heygen():
    return get("MODELE_HEYGEN", "heygen/heygen-voice-1-turbo:free")


def voix_heygen():
    return get("VOIX_HEYGEN", "nadine")


def nom_club():
    return get("NOM_CLUB", "YALLA")


def session():
    DONNEES.mkdir(exist_ok=True)
    return str(DONNEES / "shootapp_appels")
