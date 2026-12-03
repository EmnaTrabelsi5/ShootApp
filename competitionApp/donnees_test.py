"""Génération de valeurs réalistes pour les données de test (utilisé par remplir_bd).

Ce fichier ne dépend pas de Django : il ne fait que des calculs.
Toutes les valeurs générées respectent les règles métier du module :
- possession des deux équipes = 100 %,
- tirs cadrés <= tirs, et au moins autant de tirs cadrés que de buts,
- passes réussies <= passes,
- valeurs dans les limites des champs de StatistiqueMatch.

Le hasard est « contrôlé » (random.Random avec une graine fixe) : la commande
génère toujours les mêmes données, ce qui facilite les vérifications.
"""
import math

# Force estimée de chaque équipe (sur 100) : une équipe plus forte marque plus,
# garde plus le ballon, tire plus... Équipe inconnue = 65.
FORCES = {
    "Espérance ST": 86,
    "Étoile du Sahel": 80,
    "Club Africain": 78,
    "CS Sfaxien": 76,
    "CS Sfaxienn": 76,
    "US Monastir": 72,
    "Stade Tunisien": 66,
    "CA Bizertin": 68,
    "US Ben Guerdane": 64,
    "AS Marsa": 61,
    "JS Kairouanaise": 57,
}
FORCE_PAR_DEFAUT = 65

# Nouvelles équipes ajoutées seulement si leur nom n'existe pas déjà : (nom, ville)
NOUVELLES_EQUIPES = [
    ("CA Bizertin", "Bizerte"),
    ("US Ben Guerdane", "Ben Guerdane"),
    ("AS Marsa", "La Marsa"),
    ("JS Kairouanaise", "Kairouan"),
]


def force(nom_equipe):
    return FORCES.get(nom_equipe, FORCE_PAR_DEFAUT)


def borner(valeur, minimum, maximum):
    return max(minimum, min(maximum, valeur))


def tirage_poisson(rng, moyenne):
    """Nombre de buts selon une loi de Poisson (méthode de Knuth)."""
    limite = math.exp(-moyenne)
    nombre, produit = 0, rng.random()
    while produit > limite:
        nombre += 1
        produit *= rng.random()
    return nombre


def generer_score(rng, force_domicile, force_exterieur):
    """Score réaliste : l'équipe la plus forte marque en moyenne plus, avantage du terrain."""
    ecart = (force_domicile - force_exterieur) / 100
    moyenne_domicile = borner(1.45 + 2.2 * ecart, 0.35, 3.2)
    moyenne_exterieur = borner(1.10 - 2.2 * ecart, 0.25, 2.8)
    return (
        min(tirage_poisson(rng, moyenne_domicile), 7),
        min(tirage_poisson(rng, moyenne_exterieur), 7),
    )


def generer_possessions(rng, force_domicile, force_exterieur):
    """Possession domicile / extérieur : la somme fait toujours 100."""
    domicile = round(52 + 0.6 * (force_domicile - force_exterieur) + rng.randint(-6, 6))
    domicile = borner(domicile, 30, 70)
    return domicile, 100 - domicile


def generer_statistiques(rng, force_equipe, buts, possession):
    """Statistiques d'une équipe pour un match, cohérentes avec ses buts et sa possession."""
    tirs = round(6 + (force_equipe - 55) / 4 + (possession - 50) / 6 + rng.randint(-2, 4))
    tirs = borner(max(tirs, buts + rng.randint(1, 4)), 1, 30)

    tirs_cadres = round(tirs * rng.uniform(0.30, 0.55))
    tirs_cadres = borner(max(tirs_cadres, buts), buts, tirs)  # chaque but est un tir cadré

    passes = round(170 + possession * 6 + rng.randint(-40, 40))
    precision = borner(0.68 + (force_equipe - 55) / 160 + rng.uniform(-0.03, 0.03), 0.60, 0.92)
    passes_reussies = borner(round(passes * precision), 0, passes)

    corners = borner(round(2 + (possession - 40) / 8 + rng.randint(-1, 3)), 0, 15)
    fautes = rng.randint(8, 19)

    return {
        "possession": possession,
        "tirs": tirs,
        "tirs_cadres": tirs_cadres,
        "passes": passes,
        "passes_reussies": passes_reussies,
        "corners": corners,
        "fautes": fautes,
    }


def calendrier_aller(equipes):
    """Calendrier « chaque équipe rencontre chaque autre une fois » (méthode du cercle).
    Retourne une liste de journées ; chaque journée = liste de (domicile, extérieur).
    Avec un nombre impair d'équipes, une équipe est exemptée à chaque journée."""
    liste = list(equipes)
    if len(liste) % 2 == 1:
        liste.append(None)  # None = équipe exemptée
    nb = len(liste)
    journees = []
    matchs_a_domicile = {equipe: 0 for equipe in liste if equipe is not None}
    for _ in range(nb - 1):
        journee = []
        for i in range(nb // 2):
            a, b = liste[i], liste[nb - 1 - i]
            if a is not None and b is not None:
                # L'équipe qui a le moins joué à domicile reçoit (calendrier équilibré)
                if matchs_a_domicile[b] < matchs_a_domicile[a]:
                    a, b = b, a
                matchs_a_domicile[a] += 1
                journee.append((a, b))
        journees.append(journee)
        # Rotation : le premier reste fixe, les autres tournent
        liste = [liste[0]] + [liste[-1]] + liste[1:-1]
    return journees
