"""Préparer le prochain match : tous les chiffres, sans IA.

- bilan_equipe(equipe, match)  : ce que l'équipe a fait sur ses 5 derniers matchs (la fiche de l'adversaire).
- effectif(equipe, match)      : nos joueurs, leur forme, leur charge, et s'ils sont disponibles.

Tout vient des analyses de analyse.py (déjà enregistrées) et de la base.
"""
import re
from collections import Counter, defaultdict
from datetime import timedelta

from django.db.models import Q, Sum

from joueurApp.models import Joueur, Performance

from . import sources
from .analyse import analyser_match, reference_du_match
from .models import EvenementMatch, Match

NB_MATCHS = 5                # on regarde les 5 derniers matchs joués
JOURS_CHARGE = 7             # minutes jouées pendant les 7 jours avant le match
NB_DANGEREUX = 3
VALEUR_PASSE = 0.1           # une passe avant un tir compte comme une occasion moyenne (0,1 xG)
SUSPENDU = "Suspendu (carton rouge au dernier match)"
ECART_COTES = 5              # en dessous de 5 points d'écart, l'équipe attaque des deux côtés

# Poste StatsBomb -> poste affiché. Mêmes noms que les « label » de entraineurApp/formations.py
POSTES = {
    "Goalkeeper": "GB",
    "Left Back": "DG", "Right Back": "DD", "Left Wing Back": "PG", "Right Wing Back": "PD",
    "Center Back": "DC", "Left Center Back": "DC", "Right Center Back": "DC",
    "Center Defensive Midfield": "MDC", "Left Defensive Midfield": "MDC", "Right Defensive Midfield": "MDC",
    "Center Midfield": "MC", "Left Center Midfield": "MC", "Right Center Midfield": "MC",
    "Left Midfield": "MG", "Right Midfield": "MD",
    "Left Attacking Midfield": "MOG", "Right Attacking Midfield": "MOD", "Center Attacking Midfield": "MOC",
    "Left Wing": "AG", "Right Wing": "AD",
    "Center Forward": "BU", "Left Center Forward": "BU", "Right Center Forward": "BU", "Striker": "BU",
    "Secondary Striker": "BU",
}
FAMILLES = {"GB": "GB", "DG": "DEF", "DD": "DEF", "DC": "DEF", "PG": "DEF", "PD": "DEF",
            "AG": "ATT", "AD": "ATT", "BU": "ATT"}                 # tous les autres postes : milieu


def derniers_matchs(equipe, match):
    """Les derniers matchs joués par l'équipe avant ce match, du plus récent au plus ancien."""
    return list(
        Match.objects.filter(Q(equipe_domicile=equipe) | Q(equipe_exterieur=equipe),
                             statut=Match.Statut.TERMINE, date_heure__lt=match.date_heure)
        .select_related("competition", "equipe_domicile", "equipe_exterieur").order_by("-date_heure")[:NB_MATCHS])


def analyses_de(equipe, matchs):
    """[(analyse, côté de l'équipe)]. Un match sans données, ou injoignable, est simplement ignoré."""
    analyses = []
    for m in matchs:
        try:
            analyse = analyser_match(m)
        except sources.ErreurSource:
            continue
        if analyse:
            analyses.append((analyse, "domicile" if m.equipe_domicile_id == equipe.pk else "exterieur"))
    return analyses


def moyenne(valeurs, decimales=2):
    valeurs = [v for v in valeurs if v is not None]
    return round(sum(valeurs) / len(valeurs), decimales) if valeurs else None


# ---------------------------------------------------------------------------
# 1. La fiche d'une équipe
# ---------------------------------------------------------------------------

def forme(equipe, matchs):
    """Résultats, du plus récent au plus ancien : V (victoire), N (nul) ou D (défaite)."""
    resultats = []
    for m in matchs:
        a_domicile = m.equipe_domicile_id == equipe.pk
        pour, contre = (m.score_domicile, m.score_exterieur) if a_domicile else (m.score_exterieur, m.score_domicile)
        if pour is None or contre is None:
            continue
        resultats.append({
            "match": m, "adversaire": (m.equipe_exterieur if a_domicile else m.equipe_domicile).nom,
            "lieu": "domicile" if a_domicile else "extérieur", "pour": pour, "contre": contre,
            "lettre": "V" if pour > contre else "D" if pour < contre else "N",
        })
    return resultats


def cotes_d_attaque(analyses):
    """Où l'équipe joue près du but adverse (dernier tiers du terrain), en %.
    Repère StatsBomb : l'équipe attaque vers la droite, donc y = 0 est SON côté gauche."""
    totaux = Counter()
    for analyse, cote in analyses:
        for ligne, cases in enumerate(analyse[cote]["heatmap"]["cases"]):
            zone = "gauche" if ligne < 3 else "axe" if ligne < 5 else "droite"
            totaux[zone] += sum(cases[8:])
    total = sum(totaux.values())
    if not total:
        return None
    parts = {zone: round(totaux[zone] * 100 / total) for zone in ("gauche", "axe", "droite")}
    ecart = parts["gauche"] - parts["droite"]
    prefere = None if abs(ecart) < ECART_COTES else "gauche" if ecart > 0 else "droit"
    return {"parts": parts, "prefere": prefere}


def joueurs_dangereux(analyses):
    """Les joueurs qui créent le plus de danger : leurs tirs (xG) et leurs passes avant un tir."""
    noms, xg, passes = {}, Counter(), Counter()
    for analyse, cote in analyses:
        for tir in analyse["tirs"]:
            if tir["cote"] == cote:
                xg[tir["joueur_id"]] += tir["xg"]
                noms[tir["joueur_id"]] = tir["joueur"]
        for j in analyse[cote]["joueurs"]:
            noms[j["id"]] = j["nom"]
            passes[j["id"]] += sum(d["nombre"] for d in j["detail"]
                                   if d["action"] in ("passe avant un tir", "passe décisive"))
    classement = sorted(noms, key=lambda j: -(xg[j] + VALEUR_PASSE * passes[j]))[:NB_DANGEREUX]
    return [{"nom": noms[j], "xg": round(xg[j], 2), "passes": passes[j]} for j in classement]


def bilan_equipe(equipe, match):
    """Fiche de l'équipe avant ce match. Les moyennes valent None sans données StatsBomb."""
    matchs = derniers_matchs(equipe, match)
    analyses = analyses_de(equipe, matchs)
    resultats = forme(equipe, matchs)
    autre = {"domicile": "exterieur", "exterieur": "domicile"}
    return {
        "nom": equipe.nom,
        "forme": resultats,
        "nb_analyses": len(analyses),
        "buts_pour": moyenne([r["pour"] for r in resultats], 1),
        "buts_contre": moyenne([r["contre"] for r in resultats], 1),
        "xg_pour": moyenne([a[c]["indicateurs"]["xg"] for a, c in analyses]),
        "xg_contre": moyenne([a[autre[c]]["indicateurs"]["xg"] for a, c in analyses]),
        "note": moyenne([j["note"] for a, c in analyses for j in a[c]["joueurs"]], 1),
        "cotes": cotes_d_attaque(analyses),
        "dangereux": joueurs_dangereux(analyses),
    }


# ---------------------------------------------------------------------------
# 2. Nos joueurs
# ---------------------------------------------------------------------------

def numero_statsbomb(joueur):
    """Les joueurs importés ont un e-mail « statsbomb.<numéro>.<club>@… ». None pour les autres."""
    trouve = re.match(r"statsbomb\.(\d+)\.", joueur.email or "")
    return int(trouve.group(1)) if trouve else None


def postes_occupes(matchs):
    """{numéro StatsBomb: Counter des postes} d'après les compositions des derniers matchs."""
    postes = defaultdict(Counter)
    for m in matchs:
        try:
            reference = reference_du_match(m)
            blocs = sources.compositions_statsbomb(reference) if reference else []
        except sources.ErreurSource:
            continue
        for bloc in blocs:
            for fiche in bloc.get("lineup") or []:
                if fiche.get("positions"):
                    poste = POSTES.get(fiche["positions"][0].get("position"))
                    if poste:
                        postes[fiche["player_id"]][poste] += 1
    return postes


def suspendus(equipe, match):
    """Règle simple : un carton rouge au match précédent de l'équipe = suspendu pour celui-ci."""
    return set(EvenementMatch.objects.filter(
        match__in=derniers_matchs(equipe, match)[:1], joueur__equipe=equipe,
        type_evenement=EvenementMatch.TypeEvenement.CARTON_ROUGE,
    ).values_list("joueur_id", flat=True))


def absences(equipe, match=None):
    """{numéro du joueur: raison}. Sans match, on regarde seulement le statut du joueur."""
    raisons = dict.fromkeys(suspendus(equipe, match), SUSPENDU) if match else {}
    for j in Joueur.objects.filter(equipe=equipe).exclude(statut=Joueur.Statut.DISPONIBLE):
        raisons[j.pk] = j.get_statut_display()
    return raisons


def famille_jouee(joueur, postes):
    """(famille de poste, postes habituels). Le poste vraiment joué ces derniers temps est plus sûr
    que celui de la fiche du joueur. `postes` vient de postes_occupes()."""
    habituels = [p for p, _ in postes.get(numero_statsbomb(joueur), Counter()).most_common()]
    return (FAMILLES.get(habituels[0], "MIL") if habituels else joueur.poste), habituels


def effectif(equipe, match):
    """Tous les joueurs du club : d'abord les disponibles, du plus en forme au moins en forme."""
    matchs = derniers_matchs(equipe, match)
    notes = defaultdict(list)
    for analyse, cote in analyses_de(equipe, matchs):
        for j in analyse[cote]["joueurs"]:
            if j["note"] is not None:
                notes[j["id"]].append(j["note"])
    postes = postes_occupes(matchs)

    def minutes(**filtre):
        lignes = Performance.objects.filter(joueur__equipe=equipe, **filtre).values("joueur_id").annotate(n=Sum("minutes_jouees"))
        return {ligne["joueur_id"]: ligne["n"] for ligne in lignes}
    recentes = minutes(match__in=matchs)
    charge = minutes(match__in=matchs, match__date_heure__gte=match.date_heure - timedelta(days=JOURS_CHARGE))

    absents = absences(equipe, match)
    joueurs = []
    for j in Joueur.objects.filter(equipe=equipe).order_by("numero_maillot", "nom"):
        numero = numero_statsbomb(j)
        poste, habituels = famille_jouee(j, postes)
        joueurs.append({
            "id": j.pk, "nom": f"{j.prenom} {j.nom}".strip(), "numero": j.numero_maillot,
            "poste": poste, "poste_texte": Joueur.Poste(poste).label, "postes": habituels,
            "forme": moyenne(notes[numero], 1) if numero in notes else None,
            "minutes": recentes.get(j.pk, 0), "charge": charge.get(j.pk, 0),
            "absence": absents.get(j.pk, ""),
        })
    return sorted(joueurs, key=lambda j: (bool(j["absence"]), -(j["forme"] or 0), -j["minutes"]))
