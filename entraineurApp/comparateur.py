"""
Comparateur de 2 entraîneurs.

1. tableau_comparatif() : calcul en Python, critère par critère, de qui fait mieux (toujours affiché).
2. generer_comparaison() : l'IA Gemini lit les chiffres des deux coachs et rédige une analyse
   (résumé, atouts de chacun, recommandation). Sans clé API ou si l'API est en panne,
   une analyse de secours est écrite à partir du tableau.

Les coachs sont envoyés à l'IA sous les noms « Coach A » et « Coach B » : aucun nom,
e-mail ou téléphone ne quitte l'application. Les vrais noms sont remis à l'affichage.
"""
import json

from .ia_bilan import (
    LONGUEUR_MAX,
    NB_MAX_ELEMENTS,
    ErreurIA,
    appeler_gemini,
    donnees_du_coach,
    lire_json,
)

# ---------------------------------------------------------------------------
# 1. Tableau comparatif (sans IA)
# ---------------------------------------------------------------------------


def _ratio(a, b):
    return round(a / b, 2) if b else None


def _valeurs(perf, evaluation, evolution):
    """Valeur de chaque critère pour un coach (None = pas de donnée)."""
    matchs = perf.get("matchs_joues", 0)
    ext = (evolution or {}).get("exterieur", {})
    return {
        "score": evaluation.get("score", 0),
        "victoires": perf.get("taux_victoire") if matchs else None,
        "ppm": perf.get("points_par_match") if matchs else None,
        "defense": _ratio(perf.get("buts_contre", 0), matchs),
        "exterieur": ext.get("taux_victoire") if ext.get("matchs") else None,
        "seances": perf.get("seances_coach_planifiees", 0) + perf.get("seances_coach_terminees", 0),
        "dispo": perf.get("taux_disponibilite") if perf.get("effectif_total") else None,
        "tendance": (evolution or {}).get("tendance") if (evolution or {}).get("a_des_donnees") else None,
    }


# (code, libellé, unité, plus_haut_est_mieux)
CRITERES = [
    ("score", "Score global", "/100", True),
    ("victoires", "Taux de victoire", " %", True),
    ("ppm", "Points par match", "", True),
    ("defense", "Buts encaissés par match", "", False),
    ("exterieur", "Victoires à l'extérieur", " %", True),
    ("seances", "Séances au planning", "", True),
    ("dispo", "Effectif disponible", " %", True),
    ("tendance", "Progression sur 6 mois", " pts", True),
]


def _affichage(valeur, unite, code):
    if valeur is None:
        return "—"
    if code == "tendance" and valeur > 0:
        return f"+{valeur}{unite}"
    return f"{valeur}{unite}"


def tableau_comparatif(stats_a, stats_b):
    """
    stats_x = (perf, evaluation, evolution) d'un coach.
    Renvoie {"lignes": [...], "victoires_a": n, "victoires_b": n, "comparables": n}.
    Chaque ligne : libelle, aff_a, aff_b, gagnant ("a", "b", "egal" ou "" si non comparable),
    barre_a / barre_b (largeur en % pour le graphique).
    """
    va, vb = _valeurs(*stats_a), _valeurs(*stats_b)
    lignes, gagnes_a, gagnes_b, comparables = [], 0, 0, 0
    for code, libelle, unite, plus_haut_mieux in CRITERES:
        a, b = va[code], vb[code]
        gagnant = ""
        if a is not None and b is not None:
            comparables += 1
            if a == b:
                gagnant = "egal"
            elif (a > b) == plus_haut_mieux:
                gagnant, gagnes_a = "a", gagnes_a + 1
            else:
                gagnant, gagnes_b = "b", gagnes_b + 1
        maxi = max(abs(a or 0), abs(b or 0)) or 1
        lignes.append({
            "code": code,
            "libelle": libelle,
            "a": a,
            "b": b,
            "aff_a": _affichage(a, unite, code),
            "aff_b": _affichage(b, unite, code),
            "gagnant": gagnant,
            "plus_bas_mieux": not plus_haut_mieux,
            "barre_a": round(abs(a or 0) / maxi * 100),
            "barre_b": round(abs(b or 0) / maxi * 100),
        })
    return {"lignes": lignes, "victoires_a": gagnes_a, "victoires_b": gagnes_b, "comparables": comparables}


# ---------------------------------------------------------------------------
# 2. Analyse rédigée par l'IA
# ---------------------------------------------------------------------------

CONSIGNE_COMPARAISON = (
    "Tu es directeur technique d'un club de football tunisien. "
    "Tu compares deux membres du staff pour aider la direction à décider, en français, "
    "avec un ton professionnel, neutre et précis. "
    "Tu t'appuies uniquement sur les chiffres fournis : n'invente rien. "
    "Appelle-les toujours « Coach A » et « Coach B », sans article (écris « Coach A gagne », pas « le Coach A gagne »)."
)


def construire_prompt(donnees_a, donnees_b, tableau):
    verdicts = [
        {"critere": l["libelle"], "coach_A": l["aff_a"], "coach_B": l["aff_b"],
         "meilleur": {"a": "Coach A", "b": "Coach B", "egal": "égalité"}.get(l["gagnant"], "non comparable")}
        for l in tableau["lignes"]
    ]
    return (
        "Statistiques du Coach A :\n" + json.dumps(donnees_a, ensure_ascii=False, indent=2) + "\n\n"
        "Statistiques du Coach B :\n" + json.dumps(donnees_b, ensure_ascii=False, indent=2) + "\n\n"
        "Comparaison critère par critère (déjà calculée) :\n"
        + json.dumps(verdicts, ensure_ascii=False, indent=2) + "\n\n"
        "Réponds uniquement avec un objet JSON de cette forme :\n"
        "{\n"
        '  "resume": "2 phrases maximum : qui ressort globalement et pourquoi",\n'
        '  "atouts_a": ["2 à 4 atouts du Coach A, chiffres à l\'appui"],\n'
        '  "atouts_b": ["2 à 4 atouts du Coach B, chiffres à l\'appui"],\n'
        '  "recommandation": "1 à 2 phrases : dans quelle situation choisir A, dans laquelle choisir B"\n'
        "}"
    )


def _phrase(v):
    return str(v).strip()[:LONGUEUR_MAX]


def _liste(v):
    return [_phrase(x) for x in v if str(x).strip()][:NB_MAX_ELEMENTS] if isinstance(v, list) else []


def analyser_reponse(texte):
    brut = lire_json(texte)
    analyse = {
        "resume": _phrase(brut.get("resume", "")),
        "atouts_a": _liste(brut.get("atouts_a")),
        "atouts_b": _liste(brut.get("atouts_b")),
        "recommandation": _phrase(brut.get("recommandation", "")),
    }
    if not analyse["resume"]:
        raise ErreurIA("L'analyse de l'IA est vide.")
    return analyse


def analyse_de_secours(tableau):
    """Analyse écrite à partir du tableau, si l'API n'est pas disponible."""
    atouts = {"a": [], "b": []}
    for l in tableau["lignes"]:
        if l["gagnant"] in atouts:
            gagnant, autre = (l["aff_a"], l["aff_b"]) if l["gagnant"] == "a" else (l["aff_b"], l["aff_a"])
            atouts[l["gagnant"]].append(f"{l['libelle']} : {gagnant} contre {autre}.")

    ga, gb, n = tableau["victoires_a"], tableau["victoires_b"], tableau["comparables"]
    if ga > gb:
        resume = f"Coach A prend l'avantage sur {ga} critères comparables sur {n}, contre {gb} pour Coach B."
        reco = "D'après les chiffres actuels, Coach A est le choix le plus sûr ; Coach B reste à suivre sur ses points forts."
    elif gb > ga:
        resume = f"Coach B prend l'avantage sur {gb} critères comparables sur {n}, contre {ga} pour Coach A."
        reco = "D'après les chiffres actuels, Coach B est le choix le plus sûr ; Coach A reste à suivre sur ses points forts."
    else:
        resume = f"Les deux coachs sont à égalité ({ga} critères chacun sur {n} comparables)."
        reco = "Aucun ne se détache : le choix dépend du besoin de l'équipe (résultats, défense ou travail aux séances)."

    return {
        "resume": resume,
        "atouts_a": atouts["a"][:NB_MAX_ELEMENTS] or ["Aucun critère gagné sur les chiffres actuels."],
        "atouts_b": atouts["b"][:NB_MAX_ELEMENTS] or ["Aucun critère gagné sur les chiffres actuels."],
        "recommandation": reco,
    }


def remettre_les_noms(analyse, nom_a, nom_b):
    """Remplace « Coach A » / « Coach B » par les vrais noms, pour l'affichage."""
    remplacements = []
    for lettre, nom in (("A", nom_a), ("B", nom_b)):
        coach = f"Coach {lettre}"
        remplacements += [          # « le Coach A » → « Sami Trabelsi », « du Coach A » → « de Sami Trabelsi »
            (f"Le {coach}", nom), (f"le {coach}", nom), (f"du {coach}", f"de {nom}"),
            (f"Du {coach}", f"De {nom}"), (f"au {coach}", f"à {nom}"), (f"Au {coach}", f"À {nom}"), (coach, nom),
        ]

    def r(t):
        for ancien, nouveau in remplacements:
            t = t.replace(ancien, nouveau)
        return t
    return {
        "resume": r(analyse["resume"]),
        "atouts_a": [r(x) for x in analyse["atouts_a"]],
        "atouts_b": [r(x) for x in analyse["atouts_b"]],
        "recommandation": r(analyse["recommandation"]),
    }


def generer_comparaison(coach_a, stats_a, coach_b, stats_b, tableau):
    """Renvoie (analyse, source, erreur) : source = "gemini" ou "secours"."""
    donnees_a = donnees_du_coach(coach_a, *stats_a)
    donnees_b = donnees_du_coach(coach_b, *stats_b)
    try:
        texte = appeler_gemini(construire_prompt(donnees_a, donnees_b, tableau), CONSIGNE_COMPARAISON)
        return analyser_reponse(texte), "gemini", ""
    except ErreurIA as err:
        return analyse_de_secours(tableau), "secours", str(err)
