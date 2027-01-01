"""Voix naturelle du rapport de l'analyste (Edge-TTS, voix neuronale « Denise »).

Quand un rapport est écrit, le serveur crée UNE fois un fichier MP3 et l'enregistre avec le rapport
(champ RapportAnalyseIA.audio). Le bouton « Écouter » lit ce fichier : aucun appel à chaque visite.
Edge-TTS est gratuit et sans clé, mais il demande Internet. S'il échoue, le rapport est quand même
enregistré, et la page utilise la voix du navigateur (competitions.js).
"""
import asyncio
import os
import re
import tempfile

from django.core.files import File

VOIX = "fr-FR-DeniseNeural"
VITESSE = "-4%"              # un peu plus lent que la normale : plus clair pour un rapport
TEXTE_MAX = 4000             # un rapport fait moins de 1 500 caractères : simple garde-fou


def texte_a_lire(contenu):
    """Le rapport dans l'ordre de la page, avec les mêmes intertitres."""
    parties = [contenu.get("titre", ""), contenu.get("resume", "")]
    if contenu.get("moments_cles"):
        parties.append("Moments clés.")
        parties += [f"{m['minute']}e minute. {m['texte']}" for m in contenu["moments_cles"]]
    if contenu.get("joueur_cle"):
        parties += ["Joueur clé.", f"{contenu['joueur_cle']['nom']}. {contenu['joueur_cle']['raison']}"]
    parties.append("Recommandations.")
    parties += [f"{c['equipe']}. {c['texte']}" for c in contenu.get("recommandations", [])]
    texte = " ".join(p.strip() for p in parties if p and p.strip())
    texte = re.sub(r"(\d)\s*[–-]\s*(\d)", r"\1 à \2", texte)      # « 2–1 » se lit « 2 à 1 »
    texte = re.sub(r"(\d)\+(\d)", r"\1 plus \2", texte)           # « 45+2 »
    texte = re.sub(r"\bxG\b", "x G", texte)                        # lu lettre par lettre
    return texte[:TEXTE_MAX]


def ecrire_mp3(texte, chemin):
    """Demande la voix à Edge-TTS (Internet) et écrit le fichier MP3. Séparé pour être simulé dans les tests."""
    import edge_tts                      # importé ici : le reste du site marche même sans ce paquet

    async def ecrire():
        await edge_tts.Communicate(texte, VOIX, rate=VITESSE).save(chemin)
    asyncio.run(ecrire())


def creer_audio(rapport):
    """Crée (ou remplace) le MP3 du rapport. Renvoie "" si tout va bien, sinon le message d'erreur.
    Ne lève jamais d'exception : sans voix naturelle, le rapport reste utilisable."""
    texte = texte_a_lire(rapport.contenu)
    if not texte:
        return "Rapport vide."
    descripteur, chemin = tempfile.mkstemp(suffix=".mp3")
    os.close(descripteur)
    try:
        ecrire_mp3(texte, chemin)
        if os.path.getsize(chemin) == 0:
            return "Edge-TTS n'a renvoyé aucun son."
        if rapport.audio:
            rapport.audio.delete(save=False)           # l'ancien fichier ne sert plus
        with open(chemin, "rb") as fichier:
            rapport.audio.save(f"rapport_match_{rapport.match_id}.mp3", File(fichier), save=True)
        return ""
    except Exception as err:                 # réseau, service indisponible, paquet absent…
        return f"Voix naturelle indisponible ({err.__class__.__name__})."
    finally:
        if os.path.exists(chemin):
            os.remove(chemin)
