"""Repérage des statistiques de démonstration (créées par la commande stats_demo_tunisie).

La description de la compétition garde les numéros des lignes inventées : « [stats-demo:4459-5120] ».
On peut donc les signaler sur les pages, et les supprimer sans toucher aux vraies statistiques.
"""
import re

from django.db.models import Q

from competitionApp.models import Competition
from joueurApp.models import Performance

MOTIF = re.compile(r"\[stats-demo:(\d+)-(\d+)\]")
MENTION = "Statistiques individuelles inventées pour la démonstration (commande stats_demo_tunisie)."


def ajouter_mention(description, premier, dernier):
    return f"{description} {MENTION} [stats-demo:{premier}-{dernier}]".strip()


def retirer_mention(description):
    return MOTIF.sub("", description.replace(MENTION, "")).strip()


def performances_demo(competitions=None):
    """Lignes inventées, et seulement elles."""
    if competitions is None:
        competitions = Competition.objects.filter(description__contains="[stats-demo:")
    filtre = Q(pk__in=[])
    for competition in competitions:
        for premier, dernier in MOTIF.findall(competition.description):
            filtre |= Q(match__competition=competition, pk__range=(int(premier), int(dernier)))
    return Performance.objects.filter(filtre)


def joueurs_demo():
    """Identifiants des joueurs dont une partie des statistiques est inventée."""
    return set(performances_demo().values_list("joueur_id", flat=True))
