"""Télécharge les deux modèles de reconnaissance de visage (39 Mo, non suivis par Git)."""
import hashlib
from urllib.request import urlopen

from django.core.management.base import BaseCommand, CommandError

from utilisateurApp.visage import DOSSIER_MODELES, MODELES


class Command(BaseCommand):
    help = "Télécharge les modèles OpenCV utilisés par la connexion par visage."

    def handle(self, *args, **options):
        DOSSIER_MODELES.mkdir(exist_ok=True)
        for nom, (url, attendu) in MODELES.items():
            cible = DOSSIER_MODELES / nom
            if cible.exists() and hashlib.sha256(cible.read_bytes()).hexdigest() == attendu:
                self.stdout.write(f"{nom} : déjà installé")
                continue
            self.stdout.write(f"{nom} : téléchargement…")
            with urlopen(url, timeout=60) as reponse:
                contenu = reponse.read()
            if hashlib.sha256(contenu).hexdigest() != attendu:
                raise CommandError(f"{nom} : fichier différent de l'original, il n'a pas été enregistré.")
            cible.write_bytes(contenu)
        self.stdout.write(self.style.SUCCESS("Connexion par visage prête."))
