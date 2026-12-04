"""
Carte aux couleurs YALLA (image PNG envoyée sur Telegram, le message en derja en légende).

    chemin = carte.generer(textes.infos(seance), textes.AJOUT, prenom="Sami")

Une carte par annonce : séance planifiée, modifiée ou annulée.

Textes de la carte en français : Pillow ne sait pas assembler les lettres arabes sans la bibliothèque
« raqm » (absente de l'installation Windows) ; le message en derja est donc mis en légende de la photo.
"""
import hashlib
from datetime import date
from pathlib import Path

from . import config, textes

RESSOURCES = Path(__file__).resolve().parent / "ressources"
LOGO = RESSOURCES / "logo-yalla.png"     # rendu du logo training/static/training/img/logo-yalla.svg

# Charte graphique YALLA (cf. training/static/training/css)
FOND = (15, 42, 28)          # #0f2a1c vert très foncé
FOND_CARTE = (22, 58, 38)
VERT = (31, 122, 58)         # #1f7a3a
LIME = (212, 255, 58)        # #d4ff3a
JAUNE = (250, 204, 21)       # #facc15 (logo)
BLANC = (255, 255, 255)
GRIS = (176, 201, 186)
ROUGE = (239, 68, 68)

MARQUE = "YALLA"            # nom de l'application affiché sur la carte (charte graphique)
L, H = 1080, 1350
JOURS = ["LUNDI", "MARDI", "MERCREDI", "JEUDI", "VENDREDI", "SAMEDI", "DIMANCHE"]
MOIS = ["JANVIER", "FÉVRIER", "MARS", "AVRIL", "MAI", "JUIN", "JUILLET", "AOÛT", "SEPTEMBRE",
        "OCTOBRE", "NOVEMBRE", "DÉCEMBRE"]
ETIQUETTES = {textes.AJOUT: "SÉANCE PLANIFIÉE", textes.MODIFICATION: "SÉANCE MODIFIÉE", textes.ANNULATION: "SÉANCE ANNULÉE"}


def _police(taille, gras=False):
    from PIL import ImageFont
    noms = (["bahnschrift.ttf", "segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"] if gras
            else ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"])
    for nom in noms:
        for dossier in ("C:/Windows/Fonts/", "/usr/share/fonts/truetype/dejavu/", ""):
            try:
                f = ImageFont.truetype(dossier + nom, taille)
                if gras and nom == "bahnschrift.ttf":
                    try:
                        f.set_variation_by_name("Bold")
                    except Exception:
                        pass
                return f
            except OSError:
                continue
    return ImageFont.load_default(taille)


def _lignes(dessin, texte, police, largeur_max, max_lignes=2):
    mots, lignes, cour = texte.split(), [], ""
    for m in mots:
        essai = f"{cour} {m}".strip()
        if dessin.textlength(essai, font=police) <= largeur_max:
            cour = essai
        else:
            if cour:
                lignes.append(cour)
            cour = m
    if cour:
        lignes.append(cour)
    if len(lignes) > max_lignes:
        lignes = lignes[:max_lignes]
        lignes[-1] = lignes[-1].rstrip(".,;: ") + "…"
    return lignes


def _date_fr(s):
    d = date.fromisoformat(s["date"])
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]}"


def _infos(s):
    """s : dictionnaire de textes.infos(seance)."""
    return {
        "titre": s["titre"],
        "date": _date_fr(s),
        "horaire": (s["heure_debut"] or "--:--") + (f" – {s['heure_fin']}" if s["heure_fin"] else ""),
        "cases": [
            ("DURÉE", f"{s['duree']} min" if s["duree"] else "—"),
            ("TERRAIN", s["terrain"] or "—"),
            ("OBJECTIF", s["objectif"] or "—"),
            ("INTENSITÉ", f"RPE {float(s['rpe']):g}/10" if s["rpe"] else "—"),
        ],
    }


def generer(s, nature=textes.AJOUT, prenom="", avant=None, dossier=None):
    """Dessine la carte et renvoie le chemin du PNG (mis en cache selon son contenu)."""
    from PIL import Image, ImageDraw

    d = _infos(s)
    ancien = (f"AVANT : {_date_fr(avant)} {avant['heure_debut']}".strip()
              if nature == textes.MODIFICATION and textes.date_ou_heure_changee(s, avant) else "")
    annulee = nature == textes.ANNULATION
    cle = hashlib.sha1(repr((d, nature, prenom, ancien, MARQUE)).encode()).hexdigest()[:16]
    dossier = Path(dossier or config.DONNEES / "cartes")
    dossier.mkdir(parents=True, exist_ok=True)
    sortie = dossier / f"carte_{cle}.png"
    if sortie.exists():
        return sortie

    img = Image.new("RGB", (L, H), FOND)
    dessin = ImageDraw.Draw(img)
    marge = 70

    # Bandes diagonales « vitesse » en fond
    for i, x in enumerate(range(-400, L, 140)):
        dessin.polygon([(x, H), (x + 60, H), (x + 460, H - 520), (x + 400, H - 520)],
                       fill=(19, 50, 33) if i % 2 else (17, 46, 31))

    # En-tête : logo + YALLA + type de message
    if LOGO.exists():
        logo = Image.open(LOGO).convert("RGBA").resize((150, 150), Image.LANCZOS)
        img.paste(logo, (marge, 60), logo)
    dessin.text((marge + 175, 72), MARQUE, font=_police(84, True), fill=BLANC)
    dessin.text((marge + 178, 168), "MODULE ENTRAÎNEMENT", font=_police(30), fill=GRIS)
    etiquette = ETIQUETTES[nature]
    pe = _police(34, True)
    lt = dessin.textlength(etiquette, font=pe)
    dessin.rounded_rectangle((marge, 250, marge + lt + 56, 312), 31, fill=ROUGE if annulee else LIME)
    dessin.text((marge + 28, 281), etiquette, font=pe, fill=BLANC if annulee else FOND, anchor="lm")

    # Titre de la séance
    y = 360
    pt = _police(76, True)
    for ligne in _lignes(dessin, d["titre"].upper(), pt, L - 2 * marge):
        dessin.text((marge, y), ligne, font=pt, fill=BLANC)
        y += 88

    # Date et horaire
    y += 30
    dessin.rectangle((marge, y, marge + 12, y + 170), fill=JAUNE)
    dessin.text((marge + 40, y), d["date"], font=_police(58, True), fill=BLANC)
    ph = _police(84, True)
    dessin.text((marge + 40, y + 78), d["horaire"], font=ph, fill=GRIS if annulee else LIME)
    if annulee:                                   # horaire barré
        lh = dessin.textlength(d["horaire"], font=ph)
        dessin.line((marge + 36, y + 124, marge + 44 + lh, y + 124), fill=ROUGE, width=8)
    y += 230
    if ancien:                                    # sous l'horaire, sans pousser le reste de la carte
        dessin.text((marge, y - 45), ancien, font=_police(36, True), fill=GRIS)

    if annulee:                                   # tampon « ANNULÉE » à la place des cases
        dessin.rounded_rectangle((marge, y + 40, L - marge, y + 300), 30, outline=ROUGE, width=10)
        dessin.text((L // 2, y + 170), "ANNULÉE", font=_police(150, True), fill=ROUGE, anchor="mm")
        y += 380

    # Cases d'informations (2 × 2)
    lc, hc, esp = (L - 2 * marge - 30) // 2, 150, 30
    for i, (titre, valeur) in enumerate([] if annulee else d["cases"]):
        x0 = marge + (i % 2) * (lc + esp)
        y0 = y + (i // 2) * (hc + esp)
        dessin.rounded_rectangle((x0, y0, x0 + lc, y0 + hc), 22, fill=FOND_CARTE, outline=VERT, width=3)
        dessin.text((x0 + 30, y0 + 26), titre, font=_police(28, True), fill=GRIS)
        pv = _police(46, True)
        valeur = _lignes(dessin, str(valeur), pv, lc - 60, 1)[0]
        dessin.text((x0 + 30, y0 + 70), valeur, font=pv, fill=BLANC)
    if not annulee:
        y += 2 * hc + esp + 50

    # Pied : joueur convoqué + signature du staff
    if prenom and not annulee:
        dessin.text((marge, y), f"Convoqué : {prenom}", font=_police(40, True), fill=LIME)
    dessin.rectangle((0, H - 110, L, H), fill=ROUGE if annulee else VERT)
    dessin.text((L // 2, H - 55), f"Le staff {config.nom_club()}", font=_police(34), fill=BLANC, anchor="mm")

    img.save(sortie, optimize=True)
    return sortie
