"""
Donne un écusson ORIGINAL (pas le logo officiel) aux équipes créées par preparer_statsbomb.

    python manage.py ecussons_statsbomb               -> équipes StatsBomb sans logo
    python manage.py ecussons_statsbomb --remplacer   -> régénère aussi les écussons déjà générés

Un logo ajouté à la main (formulaire de l'équipe) n'est jamais remplacé, et les autres
équipes du site (clubs tunisiens, équipes des collègues) ne sont pas touchées.
"""
from django.core.management.base import BaseCommand

from competitionApp.ecussons import donner_ecusson
from competitionApp.management.commands.preparer_statsbomb import MARQUEUR_EQUIPE
from equipeApp.models import Equipe


class Command(BaseCommand):
    help = "Ajoute un écusson original aux équipes créées depuis StatsBomb."

    def add_arguments(self, parser):
        parser.add_argument("--remplacer", action="store_true", help="Régénère les écussons déjà générés.")

    def handle(self, *args, **options):
        equipes = Equipe.objects.filter(description=MARQUEUR_EQUIPE).order_by("nom")
        faits = [e.nom for e in equipes if donner_ecusson(e, remplacer=options["remplacer"])]
        self.stdout.write(self.style.SUCCESS(
            f"{len(faits)} écusson(s) ajouté(s) sur {equipes.count()} équipe(s) StatsBomb"
            + (f" : {', '.join(faits)}." if faits else ".")
        ))
