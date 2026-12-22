"""Écussons ORIGINAUX pour les équipes créées depuis StatsBomb.

Ce ne sont pas les logos officiels (protégés) : une forme de blason simple, aux couleurs
du club, avec un code de 3 lettres tiré du nom. Le fichier SVG est enregistré dans le champ
`logo` de l'équipe ; on peut le remplacer à tout moment par une vraie image depuis le
formulaire de l'équipe.
"""
import hashlib
import unicodedata
from xml.sax.saxutils import escape

from django.core.files.base import ContentFile

PREFIXE_FICHIER = "statsbomb-"

# Couleurs (principale, secondaire) des clubs ; les autres équipes ont des couleurs calculées
COULEURS = {
    "Bayern Munich": ("#DC052D", "#0066B2"), "Borussia Dortmund": ("#FDE100", "#111111"),
    "Bayer Leverkusen": ("#E32221", "#111111"), "Borussia Mönchengladbach": ("#111111", "#1C8B3A"),
    "Schalke 04": ("#004D9D", "#FFFFFF"), "FC Schalke 04": ("#004D9D", "#FFFFFF"),
    "Mainz 05": ("#C3141E", "#FFFFFF"), "FSV Mainz 05": ("#C3141E", "#FFFFFF"),
    "Hertha Berlin": ("#005CA9", "#FFFFFF"), "Hertha BSC": ("#005CA9", "#FFFFFF"),
    "VfL Wolfsburg": ("#65B32E", "#FFFFFF"), "Wolfsburg": ("#65B32E", "#FFFFFF"),
    "FC Köln": ("#ED1C24", "#FFFFFF"), "1. FC Köln": ("#ED1C24", "#FFFFFF"),
    "Hamburger SV": ("#0A3F86", "#111111"), "FC Ingolstadt 04": ("#BA1D2C", "#0B2A4A"),
    "Ingolstadt": ("#BA1D2C", "#0B2A4A"), "Augsburg": ("#BA3733", "#46714D"),
    "FC Augsburg": ("#BA3733", "#46714D"), "Werder Bremen": ("#1D9053", "#FFFFFF"),
    "SV Werder Bremen": ("#1D9053", "#FFFFFF"), "Darmstadt 98": ("#004E9E", "#FFFFFF"),
    "SV Darmstadt 98": ("#004E9E", "#FFFFFF"), "Hoffenheim": ("#1961B5", "#FFFFFF"),
    "TSG Hoffenheim": ("#1961B5", "#FFFFFF"), "Eintracht Frankfurt": ("#111111", "#E1000F"),
    "VfB Stuttgart": ("#FFFFFF", "#E32219"), "Hannover 96": ("#1A1A1A", "#008F3A"),
    "RB Leipzig": ("#FFFFFF", "#DD0741"), "Union Berlin": ("#EB1923", "#FFFFFF"),
    "1. FC Union Berlin": ("#EB1923", "#FFFFFF"), "Freiburg": ("#111111", "#E2001A"),
    "SC Freiburg": ("#111111", "#E2001A"), "Bochum": ("#005CA9", "#FFFFFF"),
    "VfL Bochum": ("#005CA9", "#FFFFFF"), "Heidenheim": ("#E2001A", "#004A99"),
    # Premier League 2015/2016
    "AFC Bournemouth": ("#DA291C", "#111111"), "Arsenal": ("#EF0107", "#FFFFFF"),
    "Aston Villa": ("#670E36", "#95BFE5"), "Chelsea": ("#034694", "#FFFFFF"),
    "Crystal Palace": ("#1B458F", "#C4122E"), "Everton": ("#003399", "#FFFFFF"),
    "Leicester City": ("#003090", "#FDBE11"), "Liverpool": ("#C8102E", "#FFFFFF"),
    "Manchester City": ("#6CABDD", "#1C2C5B"), "Manchester United": ("#DA291C", "#FBE122"),
    "Newcastle United": ("#111111", "#FFFFFF"), "Norwich City": ("#FFF200", "#00A650"),
    "Southampton": ("#D71920", "#FFFFFF"), "Stoke City": ("#E03A3E", "#FFFFFF"),
    "Sunderland": ("#EB172B", "#FFFFFF"), "Swansea City": ("#FFFFFF", "#111111"),
    "Tottenham Hotspur": ("#132257", "#FFFFFF"), "Watford": ("#FBEE23", "#ED2127"),
    "West Bromwich Albion": ("#122F67", "#FFFFFF"), "West Ham United": ("#7A263A", "#1BB1E7"),
}
# Codes choisis à la main quand le calcul donnerait un code peu clair ou en double
# (« MAN » pour les deux clubs de Manchester)
CODES = {
    "Manchester City": "MCI", "Manchester United": "MUN", "West Ham United": "WHU",
    "West Bromwich Albion": "WBA", "Aston Villa": "AVL",
}
MOTS_IGNORES = {"fc", "sv", "vfl", "vfb", "tsg", "sc", "fsv", "bsc", "rb", "1.", "ac", "as", "cf", "cd", "club", "de"}
MOTIFS = ["moitie", "bande", "chevron", "rayures"]


def sans_accents(texte):
    return "".join(c for c in unicodedata.normalize("NFD", texte) if unicodedata.category(c) != "Mn")


def code_equipe(nom):
    """« Borussia Mönchengladbach » -> « MON » ; « Schalke 04 » -> « SCH »."""
    if nom in CODES:
        return CODES[nom]
    mots = [m for m in sans_accents(nom).replace("-", " ").split() if m.lower() not in MOTS_IGNORES and m.isalpha()]
    mot = max(reversed(mots), key=len) if mots else sans_accents(nom)
    lettres = "".join(c for c in mot if c.isalpha())[:3].upper()
    return lettres or "?"


def couleurs_de(nom):
    if nom in COULEURS:
        return COULEURS[nom]
    teinte = int(hashlib.md5(nom.encode("utf-8")).hexdigest()[:4], 16) % 360
    return f"hsl({teinte}, 62%, 38%)", f"hsl({(teinte + 180) % 360}, 55%, 92%)"


def contraste(couleur):
    """Couleur du texte lisible sur la couleur principale."""
    if couleur.startswith("#") and len(couleur) == 7:
        r, g, b = (int(couleur[i:i + 2], 16) for i in (1, 3, 5))
        return "#111111" if (0.299 * r + 0.587 * g + 0.114 * b) > 160 else "#FFFFFF"
    return "#FFFFFF"


def svg_ecusson(nom):
    principale, secondaire = couleurs_de(nom)
    motif = MOTIFS[int(hashlib.md5(nom.encode("utf-8")).hexdigest()[4:6], 16) % len(MOTIFS)]
    blason = "M60 6 L108 20 L108 62 C108 96 86 118 60 132 C34 118 12 96 12 62 L12 20 Z"
    decors = {
        "moitie": f'<rect x="60" y="0" width="60" height="140" fill="{secondaire}"/>',
        "bande": f'<polygon points="0,70 120,30 120,62 0,102" fill="{secondaire}"/>',
        "chevron": f'<polygon points="0,78 60,108 120,78 120,98 60,128 0,98" fill="{secondaire}"/>',
        "rayures": "".join(f'<rect x="{x}" y="0" width="12" height="140" fill="{secondaire}"/>' for x in (24, 54, 84)),
    }
    texte = contraste(principale)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 140" role="img" aria-label="Écusson {escape(nom)}">
  <defs><clipPath id="b"><path d="{blason}"/></clipPath></defs>
  <g clip-path="url(#b)">
    <rect width="120" height="140" fill="{principale}"/>
    {decors[motif]}
  </g>
  <path d="{blason}" fill="none" stroke="#111111" stroke-opacity=".25" stroke-width="4"/>
  <rect x="22" y="50" width="76" height="34" rx="8" fill="{principale}" stroke="{secondaire}" stroke-width="3"/>
  <text x="60" y="75" text-anchor="middle" font-family="Barlow Condensed, Arial Narrow, Arial, sans-serif"
        font-weight="800" font-size="26" letter-spacing="1" fill="{texte}">{escape(code_equipe(nom))}</text>
</svg>
"""


def est_ecusson_genere(equipe):
    return bool(equipe.logo) and PREFIXE_FICHIER in equipe.logo.name


def donner_ecusson(equipe, remplacer=False):
    """Ajoute l'écusson si l'équipe n'a pas de logo (ou remplace un écusson déjà généré).
    Un logo envoyé par un utilisateur n'est jamais remplacé."""
    if equipe.logo and not (remplacer and est_ecusson_genere(equipe)):
        return False
    if equipe.logo:
        equipe.logo.delete(save=False)
    nom_fichier = f"{PREFIXE_FICHIER}{equipe.pk}.svg"
    equipe.logo.save(nom_fichier, ContentFile(svg_ecusson(equipe.nom).encode("utf-8")), save=True)
    return True
