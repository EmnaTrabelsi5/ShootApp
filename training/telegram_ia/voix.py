"""
Voix des appels (synthèse vocale). Le texte mélange la derja (lettres arabes) et le français (lettres latines).

Moteurs (MOTEUR_TTS) :
    • « heygen »    : HeyGen via OpenRouter (modèle gratuit), voix VOIX_HEYGEN (par défaut « nadine »).
    • « fish »      : Fish Audio S3 Pro via OpenRouter (modèle gratuit), voix VOIX_FISH (vide = voix par défaut).
                      Le texte entier (derja + français) part en une seule demande : le modèle est multilingue.
    • « microsoft » : edge-tts, sans clé. Le texte est découpé : les morceaux arabes sont lus par la voix
                      tunisienne ar-TN-ReemNeural, les morceaux français par la voix française fr-FR-DeniseNeural.

Si la voix choisie échoue (quota, réseau), la suivante prend le relais : Fish Audio, puis HeyGen, puis Microsoft.
"""
import asyncio
import hashlib
import json
import logging
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import config

log = logging.getLogger(__name__)

OPENROUTER_TTS = "https://openrouter.ai/api/v1/audio/speech"


def dossier_audio():
    d = config.DONNEES / "audio"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ffmpeg(*args, entree=None):
    subprocess.run(["ffmpeg", "-v", "quiet", "-y", *args], input=entree, check=True, timeout=120)


# --------------------------------------------------------------------------- moteur HeyGen
def _openrouter(corps, moteur):
    """Demande la voix à OpenRouter ; si la clé échoue (crédit épuisé, quota…), essaie la clé de secours."""
    from urllib.request import Request, urlopen
    erreur = None
    for n, cle in enumerate(config.openrouter_cles(moteur)):
        req = Request(OPENROUTER_TTS, data=json.dumps(corps).encode(), method="POST", headers={
            "Authorization": f"Bearer {cle}", "Content-Type": "application/json"})
        try:
            with urlopen(req, timeout=90) as r:
                return r.read()
        except Exception as e:
            erreur = e
            log.warning("Voix %s, clé n° %d refusée (%s) : clé suivante", moteur, n + 1, e)
    raise erreur or RuntimeError(f"aucune clé OpenRouter pour {moteur}")


def passages(texte):
    """Regroupe les phrases : [("fr", phrases toutes françaises) | ("ar", phrases en derja)]."""
    groupes = []
    for phrase in re.split(r"(?<=[.!?؟])\s+", texte.strip()):
        langue = "ar" if re.search(r"[؀-ۿ]", phrase) else "fr"
        if groupes and groupes[-1][0] == langue:
            groupes[-1] = (langue, groupes[-1][1] + " " + phrase)
        else:
            groupes.append((langue, phrase))
    return groupes


def _passage(langue_et_texte):
    """Son d'un passage, gardé sur le disque : les détails sont les mêmes pour tous les joueurs."""
    langue, passage = langue_et_texte
    cle = hashlib.sha1(f"{config.modele_heygen()}|{config.voix_heygen()}|{langue}|{passage}".encode()).hexdigest()[:16]
    f = dossier_audio() / f"passage_{cle}.pcm"
    if not f.exists():
        # langue toujours précisée : laissé seul, HeyGen la devine et refuse parfois la derja (erreur 400)
        fournisseur = {"only": ["heygen"], "options": {"heygen": {"language": langue}}}
        f.write_bytes(_openrouter({"model": config.modele_heygen(), "input": passage, "voice": config.voix_heygen(),
                                   "response_format": "pcm", "provider": fournisseur}, "heygen"))
    return f.read_bytes()


def _heygen(texte, chemin):
    """Même voix pour tout l'appel, mais les passages français sont demandés en français (sinon l'accent est arabe)."""
    with ThreadPoolExecutor(3) as groupe:                       # passages demandés en même temps : appel plus rapide
        sons = list(groupe.map(_passage, passages(texte)))
    son = b"".join(x + bytes(2 * 44100 // 4) for x in sons)     # 0,25 s de pause entre deux passages
    _ffmpeg("-f", "s16le", "-ar", "44100", "-ac", "1", "-i", "-", str(chemin), entree=son)


# --------------------------------------------------------------------------- moteur Fish Audio
def _fish(texte, chemin):
    """Tout l'appel en une seule demande, en mp3 (le pcm de Fish n'a pas de fréquence documentée)."""
    corps = {"model": config.modele_fish(), "input": texte, "response_format": "mp3",
             "provider": {"only": ["fish-audio"]}}
    if config.voix_fish():
        corps["voice"] = config.voix_fish()
    son = _openrouter(corps, "fish")
    if not son or son[:1] == b"{":                              # erreur renvoyée en JSON
        raise RuntimeError(son[:300].decode(errors="replace"))
    Path(chemin).write_bytes(son)


# --------------------------------------------------------------------------- moteur Microsoft (deux voix)
def segments(texte):
    """Découpe le texte en morceaux [("ar"|"fr", texte)] : chaque mot latin part à la voix française."""
    morceaux = []
    for mot in re.findall(r"\S+\s*", texte):
        langue = "fr" if re.search(r"[A-Za-zÀ-ÿ]", mot) else "ar"
        if not re.search(r"[A-Za-zÀ-ÿ؀-ۿ0-9]", mot) and morceaux:
            langue = morceaux[-1][0]               # ponctuation seule : reste avec le morceau précédent
        if morceaux and morceaux[-1][0] == langue:
            morceaux[-1] = (langue, morceaux[-1][1] + mot)
        else:
            morceaux.append((langue, mot))
    return [(l, t.strip()) for l, t in morceaux if t.strip(" ،,.:")]


async def _microsoft(texte, chemin):
    import edge_tts
    voix = {"ar": config.voix(), "fr": config.voix_francaise()}
    with tempfile.TemporaryDirectory() as tmp:
        ensemble = asyncio.Semaphore(6)                     # morceaux préparés en même temps : appel plus rapide

        async def preparer(i, langue, morceau):
            f, brut = Path(tmp) / f"{i:03d}.mp3", Path(tmp) / f"{i:03d}_brut.mp3"
            async with ensemble:
                await edge_tts.Communicate(morceau, voix[langue], rate=config.vitesse_voix()).save(str(brut))
                # retire les silences de début et de fin de chaque morceau, puis une petite pause naturelle
                await asyncio.to_thread(
                    _ffmpeg, "-i", str(brut), "-af", "silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
                    "silenceremove=start_periods=1:start_threshold=-45dB,areverse,apad=pad_dur=0.12",
                    "-ar", "24000", "-ac", "1", str(f))
            return f
        fichiers = await asyncio.gather(*(preparer(i, l, m) for i, (l, m) in enumerate(segments(texte))))
        liste = Path(tmp) / "liste.txt"
        liste.write_text("".join(f"file '{f.as_posix()}'\n" for f in fichiers), encoding="utf-8")
        _ffmpeg("-f", "concat", "-safe", "0", "-i", str(liste), "-ar", "24000", "-ac", "1", str(chemin))


# --------------------------------------------------------------------------- point d'entrée
async def synthese(texte):
    """Texte → fichier mp3 (mis en cache : la même phrase n'est générée qu'une fois).

    Le moteur choisi passe en premier ; s'il échoue, les autres voix OpenRouter (dans l'ordre fish puis heygen),
    puis la voix Microsoft en dernier secours."""
    cle = f"{config.voix_heygen()}|{config.modele_fish()}|{config.voix_fish()}|{config.voix()}|{config.voix_francaise()}|{config.vitesse_voix()}|{texte}"
    nom = hashlib.sha1(cle.encode()).hexdigest()[:16]
    for moteur in config.ordre_moteurs():
        chemin = dossier_audio() / f"{moteur}_{nom}.mp3"
        if chemin.exists() and chemin.stat().st_size:
            return chemin
        if moteur == "microsoft":
            await _microsoft(texte, chemin)
            return chemin
        try:
            await asyncio.to_thread(_heygen if moteur == "heygen" else _fish, texte, chemin)
            return chemin
        except Exception as e:
            chemin.unlink(missing_ok=True)
            log.warning("Voix %s indisponible (%s) : voix suivante", moteur, e)


def duree_audio(chemin):
    """Durée en secondes (ffprobe, installé avec ffmpeg)."""
    try:
        out = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(chemin)],
                             capture_output=True, text=True, timeout=15).stdout
        return float(json.loads(out)["format"]["duration"])
    except Exception:
        return max(2.0, Path(chemin).stat().st_size / 6000)     # ≈ 48 kbit/s
