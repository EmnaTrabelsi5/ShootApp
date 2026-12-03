"""Comparateur de performances : calculs à partir de StatistiqueMatch.

Ces calculs portent sur PLUSIEURS matchs : ils ne peuvent donc pas être des méthodes
d'une ligne StatistiqueMatch (qui ne connaît qu'un seul match). Dans le diagramme de
classes, ils correspondent aux méthodes de classe calculerMoyenne() et comparerEquipes().

Seuls les matchs VALIDÉS sont utilisés (données fiables, comme pour le classement).
"""
import math

from django.db.models import Avg, Count, Q, Sum

from .calendrier import bornes_saison, saison_de
from .models import EvenementMatch, Match, StatistiqueMatch

# (clé, libellé, unité, plus_grand_est_meilleur)
INDICATEURS = [
    ("possession", "Possession", "%", True),
    ("tirs", "Tirs", "", True),
    ("tirs_cadres", "Tirs cadrés", "", True),
    ("precision_tirs", "Précision des tirs", "%", True),
    ("passes", "Passes", "", True),
    ("precision_passes", "Précision des passes", "%", True),
    ("corners", "Corners", "", True),
    ("fautes", "Fautes", "", False),  # moins de fautes = mieux
]


def statistiques_filtrees(equipe, competition=None, date_debut=None, date_fin=None, exclure_match=None):
    """Statistiques d'une équipe sur les matchs validés, filtrées par compétition / période."""
    stats = StatistiqueMatch.objects.filter(equipe=equipe, match__valide_par__isnull=False)
    if exclure_match is not None:
        stats = stats.exclude(match=exclure_match)
    if competition:
        stats = stats.filter(match__competition=competition)
    if date_debut:
        stats = stats.filter(match__date_heure__date__gte=date_debut)
    if date_fin:
        stats = stats.filter(match__date_heure__date__lte=date_fin)
    return stats


def pourcentage(partie, total):
    return round(partie * 100 / total) if total else None


def calculer_moyennes(equipe, competition=None, date_debut=None, date_fin=None, exclure_match=None):
    """Moyennes par match d'une équipe (calculerMoyenne du diagramme de classes)."""
    # Attention : les noms des résultats (moyenne_tirs, total_tirs...) ne doivent pas
    # être ceux des champs (tirs...). Sinon Sum("tirs") désignerait la moyenne
    # calculée juste avant et Django refuserait de faire la somme d'une moyenne.
    totaux = statistiques_filtrees(equipe, competition, date_debut, date_fin, exclure_match).aggregate(
        nb_matchs=Count("id"),
        moyenne_possession=Avg("possession"),
        moyenne_tirs=Avg("tirs"),
        moyenne_tirs_cadres=Avg("tirs_cadres"),
        moyenne_passes=Avg("passes"),
        moyenne_corners=Avg("corners"),
        moyenne_fautes=Avg("fautes"),
        total_tirs=Sum("tirs"),
        total_tirs_cadres=Sum("tirs_cadres"),
        total_passes=Sum("passes"),
        total_passes_reussies=Sum("passes_reussies"),
    )

    # Les clés du résultat sont celles de la liste INDICATEURS
    resultat = {"nb_matchs": totaux["nb_matchs"]}
    for cle in ["possession", "tirs", "tirs_cadres", "passes", "corners", "fautes"]:
        moyenne = totaux[f"moyenne_{cle}"]  # None s'il n'y a aucun match
        resultat[cle] = round(moyenne, 1) if moyenne is not None else None

    # Précision = TOTAL réussi / TOTAL tenté sur toute la période.
    # (Faire la moyenne des pourcentages de chaque match donnerait le même poids
    # à un match avec 2 tirs qu'à un match avec 20 tirs.)
    resultat["precision_tirs"] = pourcentage(totaux["total_tirs_cadres"], totaux["total_tirs"])
    resultat["precision_passes"] = pourcentage(totaux["total_passes_reussies"], totaux["total_passes"])
    return resultat


def construire_ligne(libelle, unite, valeur_a, valeur_b, plus_grand_est_meilleur):
    """Une ligne de comparaison : les deux valeurs, la largeur des barres et le meilleur."""
    meilleur = None
    part_a = 50  # largeur de la barre de l'équipe A (en %), 50 = égalité
    if valeur_a is not None and valeur_b is not None:
        if valeur_a + valeur_b > 0:
            part_a = round(valeur_a * 100 / (valeur_a + valeur_b))
        if valeur_a != valeur_b:
            a_plus_grand = valeur_a > valeur_b
            meilleur = "a" if a_plus_grand == plus_grand_est_meilleur else "b"
    return {
        "libelle": libelle,
        "unite": unite,
        "valeur_a": valeur_a,
        "valeur_b": valeur_b,
        "part_a": part_a,
        "part_b": 100 - part_a,
        "meilleur": meilleur,
    }


def comparer_equipes(equipe_a, equipe_b, competition=None, date_debut=None, date_fin=None):
    """Compare deux équipes sur une période / compétition (comparerEquipes du diagramme)."""
    moyennes_a = calculer_moyennes(equipe_a, competition, date_debut, date_fin)
    moyennes_b = calculer_moyennes(equipe_b, competition, date_debut, date_fin)
    lignes = [
        construire_ligne(libelle, unite, moyennes_a[cle], moyennes_b[cle], plus_grand_est_meilleur)
        for cle, libelle, unite, plus_grand_est_meilleur in INDICATEURS
    ]
    return {
        "nb_matchs_a": moyennes_a["nb_matchs"],
        "nb_matchs_b": moyennes_b["nb_matchs"],
        "moyennes_a": moyennes_a,
        "moyennes_b": moyennes_b,
        "lignes": lignes,
    }


def comparer_un_match(match):
    """Compare les deux équipes d'UN match (domicile = A, extérieur = B).
    Retourne None si les statistiques des deux équipes ne sont pas encore saisies."""
    stats = {stat.equipe_id: stat for stat in match.statistiques.all()}
    domicile = stats.get(match.equipe_domicile_id)
    exterieur = stats.get(match.equipe_exterieur_id)
    if domicile is None or exterieur is None:
        return None
    return [
        construire_ligne(
            libelle, unite, getattr(domicile, cle), getattr(exterieur, cle), plus_grand_est_meilleur
        )
        for cle, libelle, unite, plus_grand_est_meilleur in INDICATEURS
    ]


# ---------------------------------------------------------------------------
# Radar (dessin SVG calculé ici : aucune bibliothèque JavaScript nécessaire)
# ---------------------------------------------------------------------------

# (clé, libellé, valeur qui remplit tout l'axe). Échelles fixes : on peut comparer
# deux matchs différents. « Discipline » = l'inverse des fautes (moins de fautes = plus grand).
AXES_RADAR = [
    ("possession", "Possession", 100),
    ("tirs", "Tirs", 25),
    ("tirs_cadres", "Tirs cadrés", 12),
    ("precision_passes", "Précision passes", 100),
    ("corners", "Corners", 12),
    ("fautes", "Discipline", 30),
]
CENTRE_X, CENTRE_Y, RAYON = 170, 145, 100


def lire_valeur(source, cle):
    """Lit une valeur dans un dictionnaire (moyennes) ou un objet (StatistiqueMatch)."""
    valeur = source.get(cle) if isinstance(source, dict) else getattr(source, cle, None)
    return valeur or 0


def part_axe(source, cle, maximum):
    """Position sur l'axe, entre 0.05 (centre) et 1 (bord)."""
    valeur = lire_valeur(source, cle)
    part = 1 - valeur / maximum if cle == "fautes" else valeur / maximum
    return min(1, max(0.05, part))


def point_radar(indice, part):
    angle = -math.pi / 2 + indice * 2 * math.pi / len(AXES_RADAR)
    return (round(CENTRE_X + RAYON * part * math.cos(angle), 1),
            round(CENTRE_Y + RAYON * part * math.sin(angle), 1))


def polygone(parts):
    return " ".join(f"{x},{y}" for x, y in (point_radar(i, p) for i, p in enumerate(parts)))


def geometrie_radar(source_a, source_b):
    """Tout ce qu'il faut pour dessiner le radar : grille, axes, libellés, 2 polygones."""
    axes = []
    for indice, (cle, libelle, maximum) in enumerate(AXES_RADAR):
        x, y = point_radar(indice, 1)
        lx, ly = point_radar(indice, 1.2)
        cosinus = math.cos(-math.pi / 2 + indice * 2 * math.pi / len(AXES_RADAR))
        ancre = "middle" if abs(cosinus) < 0.3 else ("start" if cosinus > 0 else "end")
        axes.append({"x": x, "y": y, "lx": lx, "ly": ly, "libelle": libelle, "ancre": ancre})
    return {
        "centre_x": CENTRE_X,
        "centre_y": CENTRE_Y,
        "grille": [polygone([niveau] * len(AXES_RADAR)) for niveau in (0.25, 0.5, 0.75, 1)],
        "axes": axes,
        "polygone_a": polygone([part_axe(source_a, cle, m) for cle, _, m in AXES_RADAR]),
        "polygone_b": polygone([part_axe(source_b, cle, m) for cle, _, m in AXES_RADAR]),
    }


# ---------------------------------------------------------------------------
# Frise et faits du match
# ---------------------------------------------------------------------------

TYPES_BUTS = [EvenementMatch.TypeEvenement.BUT, EvenementMatch.TypeEvenement.PENALTY]
SYMBOLES_FRISE = {"BUT": "B", "PEN": "P", "CJ": "", "CR": "", "REMP": "⇄"}


def frise_du_match(match, evenements):
    """Repères de la frise : position en % sur la durée du match, côté domicile ou extérieur."""
    evenements = [e for e in evenements if e.type_evenement in SYMBOLES_FRISE]
    duree = 120 if any(e.minute > 90 for e in evenements) else 90
    reperes = []
    for evenement in evenements:
        minute = min(evenement.minute + (evenement.minute_additionnelle or 0), duree)
        reperes.append({
            "position": min(98, max(2, round(minute * 100 / duree, 1))),
            "cote": "domicile" if evenement.equipe_id == match.equipe_domicile_id else "exterieur",
            "type": evenement.type_evenement.lower(),
            "symbole": SYMBOLES_FRISE[evenement.type_evenement],
            "titre": f"{evenement.minute}' {evenement.get_type_evenement_display()}"
                     + (f" · {evenement.joueur}" if evenement.joueur else "")
                     + f" ({evenement.equipe})",
        })
    return {"duree": duree, "reperes": reperes}


def generer_faits(nom_dom, nom_ext, score, stats_dom, stats_ext, buts, cartons):
    """Faits du match à partir de règles simples (aucune IA). Fonction indépendante de la base.
    score = (buts dom, buts ext) ; stats_* = dict ou None ;
    buts = liste triée de (minute, "dom" ou "ext", nom du buteur) ;
    cartons = {"dom": (jaunes, rouges), "ext": (jaunes, rouges)}."""
    faits = []
    buts_dom, buts_ext = score
    noms = {"dom": nom_dom, "ext": nom_ext}
    vainqueur = "dom" if buts_dom > buts_ext else "ext" if buts_ext > buts_dom else None

    # 1. Possession : domination récompensée ou stérile
    if stats_dom and stats_ext:
        cote = "dom" if stats_dom["possession"] >= stats_ext["possession"] else "ext"
        possession = stats_dom["possession"] if cote == "dom" else stats_ext["possession"]
        if possession >= 57:
            if vainqueur == cote:
                faits.append(("Maîtrise", f"{noms[cote]} a eu {possession} % du ballon et s'impose."))
            else:
                faits.append(("Domination stérile",
                              f"{noms[cote]} a eu {possession} % du ballon sans gagner le match."))

    # 2. Réalisme : la meilleure efficacité devant le but
    if stats_dom and stats_ext:
        efficacites = []
        for cote, stats, marques in [("dom", stats_dom, buts_dom), ("ext", stats_ext, buts_ext)]:
            if marques and stats["tirs"]:
                efficacites.append((marques / stats["tirs"], cote, marques, stats["tirs"]))
        if efficacites:
            taux, cote, marques, tirs = max(efficacites)
            if taux >= 0.2:
                faits.append(("Réalisme", f"{noms[cote]} a marqué {marques} but{'s' if marques > 1 else ''} "
                                          f"sur {tirs} tirs ({round(taux * 100)} %)."))

    # 3. Tournant : le but qui a donné l'avantage définitif (ou l'égalisation)
    if buts:
        ecart, but_decisif, dernier_egalisateur = 0, None, None
        for minute, cote, buteur in buts:
            avant = ecart
            ecart += 1 if cote == "dom" else -1
            signe = 1 if vainqueur == "dom" else -1
            if vainqueur and avant * signe <= 0 < ecart * signe:
                but_decisif = (minute, cote, buteur)
            if ecart == 0:
                dernier_egalisateur = (minute, cote, buteur)
        if vainqueur and but_decisif:
            minute, cote, buteur = but_decisif
            qui = f" de {buteur}" if buteur else ""
            if minute >= 75:
                faits.append(("Tournant tardif",
                              f"Le but{qui} à la {minute}e minute a donné la victoire à {noms[cote]}."))
            else:
                faits.append(("But décisif",
                              f"{noms[cote]} a pris l'avantage pour de bon à la {minute}e minute"
                              + (f" grâce à {buteur}." if buteur else ".")))
        elif not vainqueur and dernier_egalisateur:
            minute, cote, buteur = dernier_egalisateur
            faits.append(("Partage des points",
                          f"{noms[cote]} a égalisé à la {minute}e minute" + (f" grâce à {buteur}." if buteur else ".")))
    elif buts_dom == buts_ext == 0:
        faits.append(("Verrou", "Aucun but de part et d'autre : les défenses ont eu le dernier mot."))

    # 4. Discipline : match tendu
    jaunes = cartons["dom"][0] + cartons["ext"][0]
    rouges = cartons["dom"][1] + cartons["ext"][1]
    if rouges or jaunes >= 5:
        texte = f"{jaunes} carton{'s' if jaunes > 1 else ''} jaune{'s' if jaunes > 1 else ''}"
        if rouges:
            texte += f" et {rouges} carton{'s' if rouges > 1 else ''} rouge{'s' if rouges > 1 else ''}"
        faits.append(("Match tendu", texte + " distribués."))

    return [{"titre": titre, "texte": texte} for titre, texte in faits[:3]]


def faits_du_match(match, evenements):
    """Faits du match (lecture des données puis generer_faits)."""
    if match.score_domicile is None or match.score_exterieur is None:
        return []
    stats = {stat.equipe_id: stat for stat in match.statistiques.all()}

    def en_dict(stat):
        return {"possession": stat.possession, "tirs": stat.tirs} if stat else None

    def cote(evenement):
        return "dom" if evenement.equipe_id == match.equipe_domicile_id else "ext"

    buts = sorted(
        (e.minute + (e.minute_additionnelle or 0), cote(e), str(e.joueur) if e.joueur else "")
        for e in evenements if e.type_evenement in TYPES_BUTS
    )
    cartons = {"dom": [0, 0], "ext": [0, 0]}
    for e in evenements:
        if e.type_evenement == EvenementMatch.TypeEvenement.CARTON_JAUNE:
            cartons[cote(e)][0] += 1
        elif e.type_evenement == EvenementMatch.TypeEvenement.CARTON_ROUGE:
            cartons[cote(e)][1] += 1
    return generer_faits(
        str(match.equipe_domicile), str(match.equipe_exterieur),
        (match.score_domicile, match.score_exterieur),
        en_dict(stats.get(match.equipe_domicile_id)), en_dict(stats.get(match.equipe_exterieur_id)),
        buts, {cle: tuple(valeurs) for cle, valeurs in cartons.items()},
    )


# ---------------------------------------------------------------------------
# Écart à la moyenne de la saison (onglet Statistiques, vue « Écart à leur moyenne »)
# ---------------------------------------------------------------------------

def ecarts_a_la_moyenne(match):
    """Pour chaque équipe : ses statistiques du match comparées à sa moyenne sur la saison
    de la compétition du match (matchs validés, sans compter ce match)."""
    debut, fin = bornes_saison(saison_de(match.competition.date_debut))
    stats = {stat.equipe_id: stat for stat in match.statistiques.all()}
    resultat = []
    for equipe in [match.equipe_domicile, match.equipe_exterieur]:
        stat = stats.get(equipe.pk)
        if stat is None:
            continue
        moyennes = calculer_moyennes(equipe, date_debut=debut, date_fin=fin, exclure_match=match)
        lignes = []
        for cle, libelle, unite, plus_grand_est_meilleur in INDICATEURS:
            valeur, moyenne = getattr(stat, cle), moyennes[cle]
            ecart = None if valeur is None or moyenne is None else round(valeur - moyenne, 1)
            sens = None
            if ecart:
                sens = "mieux" if (ecart > 0) == plus_grand_est_meilleur else "moins"
            lignes.append({"libelle": libelle, "unite": unite, "valeur": valeur,
                           "moyenne": moyenne, "ecart": ecart, "sens": sens})
        resultat.append({"equipe": equipe, "nb_matchs": moyennes["nb_matchs"], "lignes": lignes})
    return resultat


# ---------------------------------------------------------------------------
# Comparateur : forme récente et confrontations directes
# ---------------------------------------------------------------------------

def matchs_valides_filtres(competition=None, date_debut=None, date_fin=None):
    matchs = Match.objects.filter(
        valide_par__isnull=False, score_domicile__isnull=False, score_exterieur__isnull=False
    ).select_related("equipe_domicile", "equipe_exterieur")
    if competition:
        matchs = matchs.filter(competition=competition)
    if date_debut:
        matchs = matchs.filter(date_heure__date__gte=date_debut)
    if date_fin:
        matchs = matchs.filter(date_heure__date__lte=date_fin)
    return matchs


def resultat_pour(match, equipe):
    """(lettre V/N/D, adversaire, score vu par l'équipe) pour un match validé."""
    a_domicile = match.equipe_domicile_id == equipe.pk
    pour = match.score_domicile if a_domicile else match.score_exterieur
    contre = match.score_exterieur if a_domicile else match.score_domicile
    lettre = "V" if pour > contre else "N" if pour == contre else "D"
    adversaire = match.equipe_exterieur if a_domicile else match.equipe_domicile
    return lettre, adversaire, f"{pour}-{contre}"


def forme_recente(equipe, competition=None, date_debut=None, date_fin=None, nombre=5):
    """Les derniers résultats de l'équipe, du plus ancien au plus récent."""
    matchs = matchs_valides_filtres(competition, date_debut, date_fin).filter(
        Q(equipe_domicile=equipe) | Q(equipe_exterieur=equipe)
    ).order_by("-date_heure")[:nombre]
    forme = []
    for match in reversed(list(matchs)):
        lettre, adversaire, score = resultat_pour(match, equipe)
        forme.append({"lettre": lettre, "adversaire": adversaire, "score": score, "match": match})
    return forme


def confrontations_directes(equipe_a, equipe_b, competition=None, date_debut=None, date_fin=None, nombre=5):
    """Bilan des matchs validés entre deux équipes + les plus récents."""
    matchs = matchs_valides_filtres(competition, date_debut, date_fin).filter(
        Q(equipe_domicile=equipe_a, equipe_exterieur=equipe_b)
        | Q(equipe_domicile=equipe_b, equipe_exterieur=equipe_a)
    ).order_by("-date_heure")
    bilan = {"V": 0, "N": 0, "D": 0}
    for match in matchs:
        bilan[resultat_pour(match, equipe_a)[0]] += 1
    return {
        "victoires_a": bilan["V"], "nuls": bilan["N"], "victoires_b": bilan["D"],
        "total": sum(bilan.values()), "derniers": list(matchs[:nombre]),
    }
