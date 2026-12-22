"""
Prépare un test du rappel e-mail : une séance du planning (/seances/) aujourd'hui à l'heure choisie,
avec un joueur convoqué qui a votre adresse e-mail. Le rappel part 1 h avant le début.

    uv run python manage.py preparer_test_rappel --email vous@exemple.com --heure 16:20
"""
from datetime import datetime, time, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone


class Command(BaseCommand):
    help = "Crée une séance du planning aujourd'hui avec un joueur convoqué (votre e-mail) pour tester le rappel."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True, help="Adresse qui recevra le rappel.")
        parser.add_argument("--heure", required=True, help="Heure de début de la séance, ex. 16:20.")
        parser.add_argument("--prenom", default="", help="Prénom (si le joueur doit être créé).")
        parser.add_argument("--nom", default="Test", help="Nom (si le joueur doit être créé).")

    def handle(self, *args, **opts):
        from joueurApp.models import Joueur
        from training.models import Seance
        from utilisateurApp.models import Utilisateur

        try:
            h, m = (int(x) for x in opts["heure"].split(":"))
            debut = time(h, m)
        except (ValueError, TypeError):
            raise CommandError("Heure invalide : utilisez le format HH:MM, ex. 16:20.")
        fin = (datetime.combine(timezone.localdate(), debut) + timedelta(minutes=90)).time()
        if fin <= debut:
            fin = time(23, 59)

        email = opts["email"].strip().lower()
        joueur = Joueur.objects.filter(email=email).first()
        if joueur is None:
            if Utilisateur.objects.filter(email=email).exists():
                raise CommandError(f"{email} est déjà utilisé par un compte qui n'est pas un joueur.")
            prenom = opts["prenom"] or email.split("@")[0].split(".")[0].capitalize()
            joueur = Joueur(email=email, prenom=prenom, nom=opts["nom"], poste="MIL")
            joueur.set_unusable_password()
            joueur.save()
            self.stdout.write(f"Joueur créé : {joueur.prenom} {joueur.nom} <{email}>")
        else:
            self.stdout.write(f"Joueur : {joueur.prenom} {joueur.nom} <{email}>")

        seance = Seance.objects.create(
            date=timezone.localdate(),
            heure_debut=debut,
            heure_fin=fin,
            type_seance="ENTRAINEMENT",
            objectif="TACTIQUE",
            titre="Séance test rappel e-mail",
            description="Séance créée pour tester le rappel automatique envoyé aux joueurs convoqués.",
            terrain="Honneur",
            joueurs_ids=[joueur.pk],
            nb_joueurs=1,
        )
        envoi = (datetime.combine(seance.date, debut) - timedelta(hours=1)).time()
        self.stdout.write(self.style.SUCCESS(
            f"Séance #{seance.pk} créée dans le planning (/seances/) aujourd'hui à {debut:%H:%M}, "
            f"1 joueur convoqué : {email}.\nLe rappel partira automatiquement à partir de {envoi:%H:%M}."
        ))
