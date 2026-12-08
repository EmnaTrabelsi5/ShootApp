"""
Voix des appels (synthèse vocale). Le texte mélange la derja (lettres arabes) et le français (lettres latines).

Moteurs (MOTEUR_TTS) :
    • « heygen »    : HeyGen via OpenRouter (modèle gratuit), voix VOIX_HEYGEN (par défaut « nadine »).
    • « microsoft » : edge-tts, sans clé. Le texte est découpé : les morceaux arabes sont lus par la voix
                      tunisienne ar-TN-ReemNeural, les morceaux français par la voix française fr-FR-DeniseNeural.

Si HeyGen échoue (quota, réseau), la voix Microsoft prend le relais.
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
def _openrouter(corps):
    from urllib.request import Request, urlopen
    req = Request(OPENROUTER_TTS, data=json.dumps(corps).encode(), method="POST", headers={
        "Authorization": f"Bearer {config.openrouter_cle()}", "Content-Type": "application/json"})
    with urlopen(req, timeout=90) as r:
        return r.read()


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
                                   "response_format": "pcm", "provider": fournisseur}))
    return f.read_bytes()


def _heygen(texte, chemin):
    """Même voix pour tout l'appel, mais les passages français sont demandés en français (sinon l'accent est arabe)."""
    with ThreadPoolExecutor(3) as groupe:                       # passages demandés en même temps : appel plus rapide
        sons = list(groupe.map(_passage, passages(texte)))
    son = b"".join(x + bytes(2 * 44100 // 4) for x in sons)     # 0,25 s de pause entre deux passages
    _ffmpeg("-f", "s16le", "-ar", "44100", "-ac", "1", "-i", "-", str(chemin), entree=son)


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
    """Texte → fichier mp3 (mis en cache : la même phrase n'est générée qu'une fois)."""
    moteur = config.moteur_tts()
    cle = f"{config.voix_heygen()}|{config.voix()}|{config.voix_francaise()}|{config.vitesse_voix()}|{texte}"
    chemin = dossier_audio() / f"{moteur}_{hashlib.sha1(cle.encode()).hexdigest()[:16]}.mp3"
    if chemin.exists() and chemin.stat().st_size:
        return chemin
    if moteur == "heygen":
        try:
            await asyncio.to_thread(_heygen, texte, chemin)
            return chemin
        except Exception as e:
            log.warning("HeyGen indisponible (%s) : voix Microsoft", e)
            chemin = chemin.with_name(chemin.name.replace("heygen_", "microsoft_", 1))
            if chemin.exists() and chemin.stat().st_size:
                return chemin
    await _microsoft(texte, chemin)
    return chemin


def duree_audio(chemin):
    """Durée en secondes (ffprobe, installé avec ffmpeg)."""
    try:
        out = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(chemin)],
                             capture_output=True, text=True, timeout=15).stdout
        return float(json.loads(out)["format"]["duration"])
    except Exception:
        return max(2.0, Path(chemin).stat().st_size / 6000)     # ≈ 48 kbit/s
