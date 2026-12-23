"""Envoie un mail d'essai avec les réglages ALERTE_MAIL_... du fichier .env."""
import smtplib

from django.core.management.base import BaseCommand, CommandError

from utilisateurApp import alertes


class Command(BaseCommand):
    help = "Vérifie l'envoi des mails d'alerte de la connexion par visage."

    def handle(self, *args, **options):
        if not alertes.mail_configure():
            raise CommandError("Remplis ALERTE_MAIL_EXPEDITEUR et ALERTE_MAIL_MOT_DE_PASSE dans le fichier .env.")
        try:
            alertes.envoyer_mail("YALLA : mail d'essai", "Les alertes de la connexion par visage arriveront ici.")
        except smtplib.SMTPAuthenticationError:
            raise CommandError("Google refuse la connexion : utilise un « mot de passe d'application », pas ton mot de passe Gmail.")
        except OSError as erreur:
            raise CommandError(f"Envoi impossible : {erreur}")
        self.stdout.write(self.style.SUCCESS(f"Mail envoyé à {alertes.reglages_mail()[2]}. Regarde aussi les spams."))
