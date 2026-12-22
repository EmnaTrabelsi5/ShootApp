"""
Envoie par e-mail (API Brevo) le rappel des séances du planning (/seances/) qui commencent
dans l'heure, aux joueurs convoqués.

À lancer chaque minute par le Planificateur de tâches Windows (ou cron) :
    uv run python manage.py envoyer_rappels_seances
Options :
    --dry-run              calcule les envois sans rien envoyer ni marquer
    --apercu <pk>          écrit l'e-mail HTML d'une séance dans apercu_rappel_<pk>.html
    --minutes 60           fenêtre de rappel (défaut 60 minutes)
"""
from datetime import timedelta
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from entraineurApp.notifications import construire_email, envoyer_rappels, joueurs_de_la_seance


class Command(BaseCommand):
    help = "Envoie aux joueurs convoqués l'e-mail de rappel des séances du planning qui commencent dans l'heure (Brevo)."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Simulation : aucun e-mail envoyé.")
        parser.add_argument("--minutes", type=int, default=60, help="Fenêtre avant le début (défaut 60).")
        parser.add_argument("--apercu", type=int, metavar="PK", help="Génère un aperçu HTML pour une séance.")

    def handle(self, *args, **options):
        if options["apercu"]:
            return self._apercu(options["apercu"])

        resultats = envoyer_rappels(dry_run=options["dry_run"], delai=timedelta(minutes=options["minutes"]))
        if not resultats:
            self.stdout.write("Aucune séance à notifier.")
            return
        for r in resultats:
            s = r.seance
            prefixe = "[SIMULATION] " if options["dry_run"] else ""
            ligne = f"{prefixe}{s.titre} ({s.date:%d/%m} {s.heure_debut:%H:%M}) : {r.envoyes}/{r.destinataires} joueur(s) convoqué(s)"
            self.stdout.write(self.style.SUCCESS(ligne) if not r.erreurs else self.style.WARNING(ligne))
            for err in r.erreurs:
                self.stderr.write(f"  ✗ {err}")

    def _apercu(self, pk):
        from training.models import Seance

        seance = Seance.objects.filter(pk=pk).first()
        if seance is None:
            raise CommandError(f"Séance {pk} introuvable.")
        joueur = joueurs_de_la_seance(seance).first()
        if joueur is None:
            raise CommandError("Aucun joueur convoqué (avec e-mail) pour cette séance.")
        sujet, html, _ = construire_email(seance, joueur)
        chemin = Path(f"apercu_rappel_{pk}.html").resolve()
        chemin.write_text(html, encoding="utf-8")
        self.stdout.write(self.style.SUCCESS(f"Sujet : {sujet}\nAperçu écrit dans {chemin}"))
