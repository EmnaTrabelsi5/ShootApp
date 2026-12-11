"""
Textes des appels et des messages, comme un Tunisien parle vraiment : la derja (lettres arabes) mélangée
au français. À l'appel, la date et l'heure sont dites en derja ; les détails de la séance (programme, exercices,
terrain, consigne du coach) sont des phrases entièrement françaises, lues en français.

Trois annonces : le coach a ajouté, modifié (on dit exactement quoi) ou annulé une séance.
Les appels sont à sens unique : on annonce, puis on raccroche. Aucune question n'est posée au joueur.
"""
import re
from datetime import date, time

from . import config

AJOUT, MODIFICATION, ANNULATION = "ajout", "modification", "annulation"

JOURS = ["الاثنين", "الثلاثاء", "الإربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
MOIS = ["جانفي", "فيفري", "مارس", "أفريل", "ماي", "جوان", "جويلية", "أوت", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
HEURES = ["الثناش", "الوحدة", "الزوز", "الثلاثة", "الأربعة", "الخمسة", "الستة", "السبعة", "الثمنية",
          "التسعة", "العشرة", "الحداش", "الثناش"]

# Nombres comme on les dit en derja (jours du mois, minutes)
UNITES = ["", "واحد", "زوز", "ثلاثة", "أربعة", "خمسة", "ستة", "سبعة", "ثمنية", "تسعة", "عشرة",
          "حداش", "ثناش", "ثلطاش", "أربعطاش", "خمسطاش", "سطاش", "سبعطاش", "ثمنطاش", "تسعطاش"]
DIZAINES = {2: "عشرين", 3: "ثلاثين", 4: "أربعين", 5: "خمسين"}


# --------------------------------------------------------------------------- infos d'une séance
def infos(seance):
    """
    Ce qu'il faut savoir d'une séance, en valeurs simples (JSON) : sert aux textes et à la carte, et reste
    lisible après la suppression de la séance (annulation) ou après une modification (ancienne date).
    """
    from training.exercices import PAR_ID
    duree = seance.duree_minutes() if hasattr(seance, "duree_minutes") else None
    return {
        "titre": seance.titre or "Séance d'entraînement",
        "date": seance.date.isoformat(),
        "heure_debut": seance.heure_debut.strftime("%H:%M") if seance.heure_debut else "",
        "heure_fin": seance.heure_fin.strftime("%H:%M") if seance.heure_fin else "",
        "terrain": getattr(seance, "terrain", "") or "",
        "objectif": seance.get_objectif_display() if getattr(seance, "objectif", "") else "",
        "exercices": [PAR_ID[e]["nom"] for e in getattr(seance, "exercices", None) or [] if e in PAR_ID],
        "rpe": getattr(seance, "rpe", None),
        "duree": duree,
        "consignes": (getattr(seance, "description", "") or "")[:400],
    }


def _date(s):
    return date.fromisoformat(s["date"])


def _heure(hhmm):
    return time.fromisoformat(hhmm) if hhmm else None


def nombre(n):
    """1 → « واحد », 13 → « ثلطاش », 21 → « واحد و عشرين »."""
    if n < 20:
        return UNITES[n]
    d, u = divmod(n, 10)
    return DIZAINES[d] if not u else f"{UNITES[u]} و {DIZAINES[d]}"


def date_parlee(d):
    return f"نهار {JOURS[d.weekday()]} {nombre(d.day)} {MOIS[d.month - 1]}"


def date_ecrite(d):
    return f"نهار {JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]}"


def heure_parlee(h):
    if not h:
        return ""
    heure, minute, suffixe = h.hour, h.minute, ""
    if minute == 45:
        heure, suffixe = heure + 1, " غير ربع"
    elif minute == 30:
        suffixe = " و نص"
    elif minute == 15:
        suffixe = " و ربع"
    elif minute:
        suffixe = f" و {nombre(minute)} دقيقة"
    moment = ("متاع الصباح" if heure < 12 else "متاع القايلة" if heure < 14
              else "متاع العشية" if heure < 19 else "متاع الليل")
    return f"على {HEURES[heure % 12]}{suffixe} {moment}"


def quand_parle(s):
    """« نهار الخميس ثلاثة ديسمبر، على العشرة متاع الصباح » (pour la voix)."""
    h = heure_parlee(_heure(s["heure_debut"]))
    return date_parlee(_date(s)) + (f"، {h}" if h else "")


def quand_ecrit(s):
    """« نهار الخميس 3 ديسمبر على 10:00 » (pour le message)."""
    return date_ecrite(_date(s)) + (f" على {s['heure_debut']}" if s["heure_debut"] else "")


def date_ou_heure_changee(s, avant):
    return bool(avant) and (avant["date"], avant["heure_debut"]) != (s["date"], s["heure_debut"])


def changements(s, avant):
    """Ce que le coach a changé, hors date et heure : [(« Le terrain », ancien, nouveau), …] (ancien vide = simple ajout)."""
    liste = [(nom, avant.get(cle) or "", s.get(cle) or "à confirmer")
             for nom, cle in (("Le programme", "titre"), ("L'objectif", "objectif"), ("Le terrain", "terrain"))
             if (avant.get(cle) or "") != (s.get(cle) or "")]
    vieux, neufs = avant.get("exercices") or [], s.get("exercices") or []
    liste += [("Exercice ajouté", "", e) for e in neufs if e not in vieux]
    liste += [("Exercice retiré", "", e) for e in vieux if e not in neufs]
    if s.get("consignes") and s["consignes"] != avant.get("consignes"):
        liste.append(("Nouvelle consigne du coach", "", s["consignes"]))
    return liste


def a_annoncer(s, avant):
    """Vrai si la séance a changé sur un point que l'appel sait annoncer."""
    return any(avant.get(c) != s[c] for c in ("date", "heure_debut", "heure_fin")) or bool(changements(s, avant))


# --------------------------------------------------------------------------- appel vocal (sens unique)
def _bonjour(prenom):
    assistant = "l'assistant" if config.voix_masculine() else "l'assistante"
    return f"عسلامة {prenom}، معاك {assistant} متاع الكوتش."


def _a_lire(texte):
    """Texte français prêt à être lu à voix haute : sans parenthèses ni abréviations."""
    for motif, mot in ((r"\s*\(.*?\)", ""), (r"(\d)\s*(?:vs?|c)\s*(\d)", r"\1 contre \2"), (r"(\d)\s*m\b", r"\1 mètres"),
                       (r"(\d)\s*(?:min\b|mn\b|')", r"\1 minutes"), (r"(\d)\s*x\s*(?=\d)", r"\1 fois "),
                       (r"\bCPA\b", "coups de pied arrêtés"),
                       (r"\s*[→\n]+\s*", ", ")):
        texte = re.sub(motif, mot, texte)
    return texte.strip(" .,")


def _details(s):
    """Les détails de la séance, en phrases entièrement françaises (la voix les lit alors avec l'accent français)."""
    phrases = [f"Au programme : {_a_lire(s['titre'])}."]
    if s["objectif"] and s["objectif"].lower() not in s["titre"].lower():
        phrases.append(f"Objectif : {s['objectif']}.")
    exos = [_a_lire(e).replace(" : ", ", ") for e in s.get("exercices") or []]
    for n, e in enumerate(exos):
        debut = ("Exercice" if len(exos) == 1 else "D'abord" if n == 0
                 else "Pour finir" if n == len(exos) - 1 and n > 1 else "Ensuite")
        phrases.append(f"{debut} : {e}.")
    if s["terrain"]:
        phrases.append(f"Ça se passe au terrain {s['terrain']}.")
    if s.get("consignes"):
        phrases.append(f"La consigne du coach : {_a_lire(s['consignes'])}.")
    return phrases


def _modification(s, avant):
    """Dit exactement ce que le coach a changé, et rien d'autre."""
    phrases = [f"الكوتش بدّل l'entraînement متاع {quand_parle(avant)}."]
    fin = heure_parlee(_heure(s["heure_fin"]))
    if date_ou_heure_changee(s, avant):
        phrases.append(f"توّا ولّى {quand_parle(s)}" + (f"، و يوفى {fin}." if fin else "."))
    elif fin and s["heure_fin"] != avant["heure_fin"]:
        phrases.append(f"توّا يوفى {fin}.")
    for nom, ancien, nouveau in changements(s, avant):
        nouveau = _a_lire(nouveau).replace(" : ", ", ")
        phrases.append(f"{nom} change : ce n'est plus {_a_lire(ancien)}, c'est {nouveau}." if ancien
                       else f"{nom} : {nouveau}.")
    return phrases + ["Le reste de la séance ne change pas."]


def vocal(nature, prenom, s, avant=None):
    """Ce que le coach a fait (ajouté, modifié, annulé), avec les détails, puis au revoir."""
    quand = quand_parle(s)
    if nature == ANNULATION:
        return (f"{_bonjour(prenom)} الكوتش بطّل l'entraînement متاع {quand}. "
                f"La séance annulée : {_a_lire(s['titre'])}. ما فماش تمرين. بالسلامة.")
    if nature == MODIFICATION and avant:
        phrases = _modification(s, avant)
    else:
        verbe = "بدّل l'entraînement متاع" if nature == MODIFICATION else "زادلك entraînement جديد،"
        fin = heure_parlee(_heure(s["heure_fin"]))
        phrases = [f"الكوتش {verbe} {quand}" + (f"، و يوفى {fin}." if fin else "."), *_details(s)]
    return " ".join([_bonjour(prenom), *phrases, f"نعاودلك: {quand}.",
                     "تلقى التفاصيل الكل في message على Telegram. بالسلامة."])


# --------------------------------------------------------------------------- message Telegram (légende de la carte)
ENTETES = {AJOUT: "📅 الكوتش زادلك تمرين", MODIFICATION: "✏️ الكوتش بدّل التمرين", ANNULATION: "❌ الكوتش بطّل التمرين"}


def message(nature, prenom, s, avant=None):
    lignes = [ENTETES[nature], f"عسلامة {prenom}،"]
    if nature == ANNULATION:
        lignes.append(f"التمرين « {s['titre']} » متاع {quand_ecrit(s)} تبطّل.")
    else:
        lignes.append(f"تمرين « {s['titre']} » {quand_ecrit(s)}.")
        if nature == MODIFICATION and avant:
            if date_ou_heure_changee(s, avant):
                lignes.append(f"(كان {quand_ecrit(avant)})")
            lignes += [f"• {nom} : {ancien} → {nouveau}" if ancien else f"• {nom} : {nouveau}"
                       for nom, ancien, nouveau in changements(s, avant)]
        if s["objectif"]:
            lignes.append(f"Objectif : {s['objectif']}" + (f" · {s['duree']} min" if s["duree"] else ""))
        if s.get("exercices"):
            lignes.append("Programme : " + " → ".join(s["exercices"]))
        if s["terrain"]:
            lignes.append(f"Terrain : {s['terrain']}")
        if s.get("consignes"):
            lignes.append(f"Le coach : {s['consignes']}")
    lignes.append(f"— الستاف متاع {config.nom_club()}")
    return "\n".join(lignes)
