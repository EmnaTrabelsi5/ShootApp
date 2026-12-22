"""
Reconnaissance de visage, entièrement sur ce serveur (aucune image envoyée ailleurs, aucune photo gardée).

YuNet trouve le visage et ses repères (yeux, nez, bouche), SFace le résume en 128 nombres : l'empreinte.
Deux empreintes de la même personne se ressemblent (score proche de 1).
Le site fonctionne sans ces outils : la connexion par visage est alors simplement masquée.
"""
import io
import os
import random
import threading
import time
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path

import numpy as np
from django.conf import settings

DOSSIER_MODELES = Path(__file__).resolve().parent / "modeles_visage"
# nom du fichier -> (adresse officielle OpenCV, empreinte SHA-256 publiée)
MODELES = {
    "face_detection_yunet_2023mar.onnx": (
        "https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx",
        "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    ),
    "face_recognition_sface_2021dec.onnx": (
        "https://huggingface.co/opencv/face_recognition_sface/resolve/main/face_recognition_sface_2021dec.onnx",
        "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
    ),
}
FICHIER_CLE = settings.BASE_DIR / ".cle_visage"

SEUIL_FACE = 0.50       # OpenCV conseille 0,363 ; plus strict ici car il s'agit d'une connexion
SEUIL_TOURNE = 0.30     # un visage tourné ressemble moins à l'empreinte prise de face
LARGEUR_MIN = 90        # visage trop petit = trop loin
PART_VOISIN = 0.6       # deuxième visage gênant à partir de 60 % de la largeur du premier
YAW_FACE = 0.25         # position du nez entre les yeux : 0 = de face
YAW_GESTE = 0.30        # écart à atteindre par rapport à la position de face
POIDS_MAX = 600_000
COTE_MAX = 1280
DUREE_MAX = 45          # secondes pour terminer les gestes
FACES_REQUISES = 2
ERREURS_MAX = 8         # images de face non reconnues avant l'échec
IMAGES_MIN = 4          # images valables pour créer une empreinte

_verrou = threading.Lock()
_moteurs = None


class ErreurVisage(Exception):
    """Message lisible par l'utilisateur."""


@dataclass
class Analyse:
    vecteur: np.ndarray
    yaw: float          # > 0 : la personne tourne la tête vers SA gauche


def disponible():
    return bool(find_spec("cv2") and find_spec("cryptography")) and all(
        (DOSSIER_MODELES / nom).exists() for nom in MODELES)


def _charger():
    global _moteurs
    if _moteurs is None:
        import cv2

        cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
        detecteur, reconnaisseur = (str(DOSSIER_MODELES / nom) for nom in MODELES)
        _moteurs = (
            cv2.FaceDetectorYN.create(detecteur, "", (320, 320), 0.8),
            cv2.FaceRecognizerSF.create(reconnaisseur, ""),
        )
    return _moteurs


def analyser(fichier):
    """Analyse une image envoyée par la caméra ; ErreurVisage si elle est inutilisable."""
    import cv2
    from PIL import Image

    if fichier.size > POIDS_MAX:
        raise ErreurVisage("Image trop lourde.")
    contenu = fichier.read()
    try:
        # Taille lue dans l'en-tête, avant de décoder : une image piégée ne remplit pas la mémoire
        with Image.open(io.BytesIO(contenu)) as entete:
            valide = entete.format == "JPEG" and max(entete.size) <= COTE_MAX
    except Exception:
        valide = False
    image = cv2.imdecode(np.frombuffer(contenu, np.uint8), cv2.IMREAD_COLOR) if valide else None
    if image is None:
        raise ErreurVisage("Image illisible.")

    with _verrou:   # les moteurs OpenCV ne se partagent pas entre deux requêtes
        detecteur, reconnaisseur = _charger()
        detecteur.setInputSize((image.shape[1], image.shape[0]))
        visages = detecteur.detect(image)[1]
        if visages is None or not len(visages):
            raise ErreurVisage("Place ton visage dans le cadre.")
        visages = sorted(visages, key=lambda v: -v[2])
        # Les petits visages à l'arrière-plan sont ignorés
        if len(visages) > 1 and visages[1][2] > PART_VOISIN * visages[0][2]:
            raise ErreurVisage("Une seule personne doit être devant la caméra.")
        visage = visages[0]
        if visage[2] < LARGEUR_MIN:
            raise ErreurVisage("Approche-toi de la caméra.")
        vecteur = reconnaisseur.feature(reconnaisseur.alignCrop(image, visage)).flatten().astype(np.float32)
    oeil_a, oeil_b, nez = visage[4:6], visage[6:8], visage[8:10]
    ecart = max(1.0, float(np.linalg.norm(oeil_b - oeil_a)))
    yaw = float(nez[0] - (oeil_a[0] + oeil_b[0]) / 2) / ecart
    return Analyse(vecteur / max(1e-6, float(np.linalg.norm(vecteur))), yaw)


# ---------- Empreinte chiffrée ----------

def _coffre():
    """Clé séparée de SECRET_KEY et de la base (toutes deux sur Git) : sans elle, l'empreinte est illisible."""
    from cryptography.fernet import Fernet

    if not FICHIER_CLE.exists():
        try:
            with open(os.open(FICHIER_CLE, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as f:
                f.write(Fernet.generate_key())
        except FileExistsError:
            pass
    return Fernet(FICHIER_CLE.read_bytes().strip())


def chiffrer(vecteur):
    return _coffre().encrypt(np.asarray(vecteur, dtype=np.float32).tobytes())


def dechiffrer(donnees):
    """None si la clé a changé (autre PC, clé perdue) : la personne devra réactiver son visage."""
    try:
        return np.frombuffer(_coffre().decrypt(bytes(donnees)), dtype=np.float32)
    except Exception:
        return None


def creer_empreinte(fichiers):
    """Moyenne de plusieurs images de face de la même personne."""
    bonnes, probleme = [], "Regarde la caméra bien en face."
    for fichier in fichiers:
        try:
            analyse = analyser(fichier)
        except ErreurVisage as erreur:
            probleme = str(erreur)
            continue
        if abs(analyse.yaw) <= YAW_FACE:
            bonnes.append(analyse.vecteur)
    if len(bonnes) < IMAGES_MIN:
        raise ErreurVisage(f"Pas assez d'images nettes. {probleme}")
    moyenne = np.mean(bonnes, axis=0)
    moyenne /= max(1e-6, float(np.linalg.norm(moyenne)))
    if min(float(v @ moyenne) for v in bonnes) < SEUIL_FACE:
        raise ErreurVisage("Les images ne se ressemblent pas assez. Reste seul et mieux éclairé.")
    return moyenne


# ---------- Épreuve de connexion ----------

CONSIGNES = {
    "face": "Regarde la caméra bien en face.",
    "gauche": "Tourne la tête vers la flèche, à gauche.",
    "droite": "Tourne la tête vers la flèche, à droite.",
}


def nouvelle_epreuve():
    """De face, un geste au hasard, de face, un autre geste au hasard, de face."""
    gestes = [random.SystemRandom().choice(["gauche", "droite"]) for _ in range(2)]
    return {"etapes": ["face", gestes[0], "face", gestes[1], "face"], "n": 0, "bons": 0, "rates": 0,
            "yaw": 0.0, "debut": time.time()}


def expiree(epreuve):
    return time.time() - epreuve["debut"] > DUREE_MAX


def avancer(epreuve, analyse, empreinte):
    """Fait avancer l'épreuve d'une image. Retourne "encours", "ok", "echec" (autre visage) ou "geste" (mauvais côté)."""
    etape = epreuve["etapes"][epreuve["n"]]
    score = float(analyse.vecteur @ empreinte)
    if etape == "face":
        if abs(analyse.yaw) > YAW_FACE:
            return "encours"
        if score < SEUIL_FACE:
            epreuve["bons"] = 0
            epreuve["rates"] += 1
            return "echec" if epreuve["rates"] >= ERREURS_MAX else "encours"
        epreuve["bons"] += 1
        if epreuve["bons"] < FACES_REQUISES:
            return "encours"
        epreuve["yaw"] = analyse.yaw
    else:
        ecart = analyse.yaw - epreuve["yaw"]
        if abs(ecart) < YAW_GESTE or score < SEUIL_TOURNE:
            return "encours"
        if (ecart > 0) != (etape == "gauche"):
            return "geste"      # mauvais côté : c'est ce que ferait une vidéo enregistrée
    epreuve["bons"] = 0
    epreuve["n"] += 1
    return "ok" if epreuve["n"] == len(epreuve["etapes"]) else "encours"
