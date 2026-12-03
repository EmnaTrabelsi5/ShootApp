"""Classement d'une compétition, calculé à la volée à partir des matchs VALIDÉS.

Rien n'est stocké en base : à chaque affichage, on recalcule à partir des scores.
Le classement est donc toujours à jour dès qu'un match est validé (ou dévalidé).

Points : victoire = 3, nul = 1, défaite = 0.

Départage des équipes à égalité de points (ordre inspiré des règlements de la
Fédération tunisienne de football et de la FIFA, qui placent les confrontations
directes en premier) :
  1. confrontations directes : points obtenus dans les matchs entre les équipes à égalité
  2. confrontations directes : différence de buts dans ces matchs
  3. confrontations directes : buts marqués dans ces matchs
  4. différence de buts générale
  5. buts marqués
  6. nombre de victoires
  7. fair-play : le moins de points de cartons (jaune = 1, rouge = 3)
  8. ordre alphabétique (un tirage au sort ne peut pas être fait automatiquement)
"""

POINTS_VICTOIRE = 3
POINTS_NUL = 1
POINTS_DEFAITE = 0
POINTS_CARTON_JAUNE = 1
POINTS_CARTON_ROUGE = 3

# Libellé de chaque critère, dans l'ordre de la clé de tri (voir cle_de_tri)
LIBELLES_CRITERES = [
    "les points",
    "les confrontations directes (points)",
    "les confrontations directes (différence de buts)",
    "les confrontations directes (buts marqués)",
    "la différence de buts",
    "le nombre de buts marqués",
    "le nombre de victoires",
    "le fair-play (moins de cartons)",
    "l'ordre alphabétique",
]


class LigneClassement:
    """Une ligne du tableau de classement (une équipe)."""

    def __init__(self, equipe):
        self.equipe = equipe
        self.rang = 0
        self.joues = 0
        self.victoires = 0
        self.nuls = 0
        self.defaites = 0
        self.buts_pour = 0
        self.buts_contre = 0
        self.points_fair_play = 0  # cartons : jaune 1, rouge 3 (moins = mieux)
        # Mini-classement des confrontations directes (rempli seulement en cas d'égalité)
        self.direct_points = 0
        self.direct_buts_pour = 0
        self.direct_buts_contre = 0
        # Critère qui a placé l'équipe derrière la précédente à égalité de points
        self.departage = None

    @property
    def difference(self):
        return self.buts_pour - self.buts_contre

    @property
    def direct_difference(self):
        return self.direct_buts_pour - self.direct_buts_contre

    @property
    def points(self):
        return (
            self.victoires * POINTS_VICTOIRE
            + self.nuls * POINTS_NUL
            + self.defaites * POINTS_DEFAITE
        )

    def ajouter_resultat(self, buts_pour, buts_contre):
        """Ajoute un match joué à la ligne de l'équipe."""
        self.joues += 1
        self.buts_pour += buts_pour
        self.buts_contre += buts_contre
        if buts_pour > buts_contre:
            self.victoires += 1
        elif buts_pour == buts_contre:
            self.nuls += 1
        else:
            self.defaites += 1


def points_du_match(buts_pour, buts_contre):
    if buts_pour > buts_contre:
        return POINTS_VICTOIRE
    if buts_pour == buts_contre:
        return POINTS_NUL
    return POINTS_DEFAITE


def cle_de_tri(ligne):
    """Clé de tri : le signe « - » trie du plus grand au plus petit."""
    return (
        -ligne.points,
        -ligne.direct_points,
        -ligne.direct_difference,
        -ligne.direct_buts_pour,
        -ligne.difference,
        -ligne.buts_pour,
        -ligne.victoires,
        ligne.points_fair_play,
        ligne.equipe.nom.lower(),
    )


def critere_de_departage(devant, derriere):
    """Premier critère qui sépare deux équipes à égalité de points (None sinon)."""
    for indice, (a, b) in enumerate(zip(cle_de_tri(devant), cle_de_tri(derriere))):
        if a != b:
            return LIBELLES_CRITERES[indice] if indice > 0 else None
    return None


def trier_lignes(lignes, resultats):
    """Trie les lignes selon les 8 critères.
    resultats = liste de (id équipe domicile, id équipe extérieur, buts domicile, buts extérieur)
    des matchs validés. Cette fonction ne dépend pas de la base de données."""
    lignes = list(lignes)

    # Confrontations directes : pour chaque groupe d'équipes à égalité de points,
    # on fait un mini-classement avec uniquement les matchs entre ces équipes.
    groupes = {}
    for ligne in lignes:
        groupes.setdefault(ligne.points, []).append(ligne)
    for groupe in groupes.values():
        if len(groupe) < 2:
            continue
        par_id = {ligne.equipe.pk: ligne for ligne in groupe}
        for domicile, exterieur, buts_dom, buts_ext in resultats:
            if domicile in par_id and exterieur in par_id:
                par_id[domicile].direct_points += points_du_match(buts_dom, buts_ext)
                par_id[domicile].direct_buts_pour += buts_dom
                par_id[domicile].direct_buts_contre += buts_ext
                par_id[exterieur].direct_points += points_du_match(buts_ext, buts_dom)
                par_id[exterieur].direct_buts_pour += buts_ext
                par_id[exterieur].direct_buts_contre += buts_dom

    classement = sorted(lignes, key=cle_de_tri)
    for position, ligne in enumerate(classement, start=1):
        ligne.rang = position
        if position > 1 and classement[position - 2].points == ligne.points:
            ligne.departage = critere_de_departage(classement[position - 2], ligne)
    return classement


def calculer_classement(competition):
    """Retourne la liste des lignes du classement, triée de la 1re à la dernière place."""
    from .models import EvenementMatch  # import ici pour éviter une importation circulaire

    # 1. Une ligne par équipe inscrite (même sans match joué : 0 point)
    lignes = {equipe.pk: LigneClassement(equipe) for equipe in competition.equipes.all()}

    # 2. On parcourt uniquement les matchs validés de la compétition
    matchs_valides = list(
        competition.matchs.filter(
            valide_par__isnull=False,
            score_domicile__isnull=False,
            score_exterieur__isnull=False,
        ).select_related("equipe_domicile", "equipe_exterieur")
    )
    resultats = []
    for match in matchs_valides:
        # setdefault : si une équipe a été retirée de la compétition après avoir joué,
        # ses matchs validés comptent quand même.
        domicile = lignes.setdefault(match.equipe_domicile_id, LigneClassement(match.equipe_domicile))
        exterieur = lignes.setdefault(match.equipe_exterieur_id, LigneClassement(match.equipe_exterieur))
        domicile.ajouter_resultat(match.score_domicile, match.score_exterieur)
        exterieur.ajouter_resultat(match.score_exterieur, match.score_domicile)
        resultats.append(
            (match.equipe_domicile_id, match.equipe_exterieur_id, match.score_domicile, match.score_exterieur)
        )

    # 3. Fair-play : cartons reçus dans ces matchs
    cartons = EvenementMatch.objects.filter(
        match__in=matchs_valides,
        type_evenement__in=[EvenementMatch.TypeEvenement.CARTON_JAUNE, EvenementMatch.TypeEvenement.CARTON_ROUGE],
    ).values_list("equipe_id", "type_evenement")
    for equipe_id, type_evenement in cartons:
        if equipe_id in lignes:
            lignes[equipe_id].points_fair_play += (
                POINTS_CARTON_JAUNE if type_evenement == EvenementMatch.TypeEvenement.CARTON_JAUNE
                else POINTS_CARTON_ROUGE
            )

    # 4. Tri selon les critères de départage
    return trier_lignes(lignes.values(), resultats)
