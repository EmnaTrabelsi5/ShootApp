"""Outils de calendrier : semaines (liste des matchs) et saisons (liste des compétitions).

Une saison de football commence en juillet : un match d'octobre 2025 et un match
de mars 2026 appartiennent tous les deux à la saison « 2025-2026 ».
"""
from datetime import date, timedelta

MOIS_DEBUT_SAISON = 7  # juillet


def lundi_de(jour):
    """Lundi de la semaine qui contient ce jour."""
    return jour - timedelta(days=jour.weekday())


def lire_date(texte):
    """Convertit « 2026-12-01 » en date. Retourne None si le texte est vide ou invalide."""
    try:
        return date.fromisoformat(texte)
    except (TypeError, ValueError):
        return None


def saison_de(jour):
    """Année de début de la saison d'un jour (ex : 12/03/2026 -> 2025)."""
    return jour.year if jour.month >= MOIS_DEBUT_SAISON else jour.year - 1


def libelle_saison(annee):
    return f"{annee}-{annee + 1}"


def bornes_saison(annee):
    """Premier et dernier jour d'une saison (1er juillet -> 30 juin)."""
    return date(annee, MOIS_DEBUT_SAISON, 1), date(annee + 1, MOIS_DEBUT_SAISON, 1) - timedelta(days=1)


def lire_saison(texte):
    """Convertit « 2025 » en année de saison. Retourne None si le texte est invalide."""
    try:
        annee = int(texte)
    except (TypeError, ValueError):
        return None
    return annee if 1900 <= annee <= 2200 else None
