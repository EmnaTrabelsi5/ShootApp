"""Ajoute une fausse alerte de visage, pour montrer le popup de l'administrateur (aucun mail envoyé)."""
import io

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from PIL import Image, ImageDraw

from utilisateurApp import alertes
from utilisateurApp.models import AlerteVisage, Utilisateur


def silhouette():
    fond, vert = (223, 233, 226), (6, 67, 38)
    image = Image.new("RGB", (1280, 960), fond)
    dessin = ImageDraw.Draw(image)
    dessin.ellipse((300, 620, 980, 1400), fill=vert)
    dessin.ellipse((465, 190, 815, 610), fill=vert, outline=fond, width=16)
    tampon = io.BytesIO()
    image.resize((640, 480), Image.LANCZOS).save(tampon, "JPEG", quality=90)
    return tampon.getvalue()


class Command(BaseCommand):
    help = "Ajoute une alerte de visage d'exemple (développement seulement)."

    def add_arguments(self, parser):
        parser.add_argument("compte", nargs="?", default="entraineur1@yalla.tn", help="e-mail du compte visé")

    def handle(self, *args, compte, **options):
        if not settings.DEBUG:
            raise CommandError("Commande réservée au développement.")
        user = Utilisateur.objects.filter(email=compte).first()
        if user is None:
            raise CommandError(f"Aucun compte {compte}.")
        AlerteVisage.objects.create(utilisateur=user, photo=alertes.enregistrer_photo(silhouette()), adresse_ip="127.0.0.1",
                                    navigateur=alertes.EXEMPLE, mail=AlerteVisage.Mail.NON_CONFIGURE)
        self.stdout.write(self.style.SUCCESS(f"Alerte d'exemple ajoutée sur le compte de {user}."))
