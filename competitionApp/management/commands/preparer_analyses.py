"""
Prépare l'analyse de tous les matchs terminés qui ont des données StatsBomb.
À lancer avant une démo : ensuite, l'onglet « Analyse » s'ouvre vite et sans Internet.

    python manage.py preparer_analyses             -> calcule seulement les analyses manquantes
    python manage.py preparer_analyses --forcer    -> recalcule tout

Les fichiers sont gardés dans competitionApp/donnees_statsbomb/ ; la base n'est pas modifiée.
"""
from django.core.management.base import BaseCommand, CommandError

from competitionApp import sources
from competitionApp.analyse import analyser_match, reference_competition
from competitionApp.models import Competition, Match


class Command(BaseCommand):
    help = "Télécharge et calcule à l'avance l'analyse des matchs terminés."

    def add_arguments(self, parser):
        parser.add_argument("--forcer", action="store_true", help="Recalcule aussi les analyses déjà prêtes.")

    def handle(self, *args, **options):
        matchs = Match.objects.filter(statut=Match.Statut.TERMINE).select_related(
            "competition", "equipe_domicile", "equipe_exterieur").order_by("date_heure")
        prets, sans_donnees, erreurs = 0, 0, []
        for match in matchs:
            try:
                if analyser_match(match, forcer=options["forcer"]) is None:
                    sans_donnees += 1
                else:
                    prets += 1
            except sources.ErreurSource as erreur:
                erreurs.append(f"{match} : {erreur}")
        self.garder_les_listes()
        self.stdout.write(self.style.SUCCESS(
            f"{prets} analyse(s) prête(s), {sans_donnees} match(s) sans données StatsBomb."))
        if erreurs:
            raise CommandError(f"{len(erreurs)} match(s) en erreur, relancez avec Internet :\n" + "\n".join(erreurs))

    def garder_les_listes(self):
        """Copie locale des listes StatsBomb : la page d'import marche aussi sans Internet."""
        try:
            sources.competitions_statsbomb()
            for competition in Competition.objects.filter(description__contains="statsbomb:"):
                reference = reference_competition(competition)
                if reference:
                    sources.matchs_statsbomb(*reference)
        except sources.ErreurSource as erreur:
            self.stdout.write(self.style.WARNING(f"Listes StatsBomb non mises à jour : {erreur}"))
