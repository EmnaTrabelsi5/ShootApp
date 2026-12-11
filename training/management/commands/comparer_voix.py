"""
Compare les voix des appels : le même texte est lu par chaque moteur, un fichier mp3 par moteur.

    python manage.py comparer_voix                         # heygen, fish et microsoft
    python manage.py comparer_voix --moteurs fish heygen   # seulement ceux-là
    python manage.py comparer_voix --moteurs fish --voix-fish 40bb11cda65d4609993acc215c62db9a   # autre voix Fish
    python manage.py comparer_voix --texte "عسلامة Sami، Au programme : passes en triangle."

Les fichiers sont dans training/telegram_ia/donnees/comparaison/ (jamais mis en cache : chaque essai repart de zéro).
"""
import asyncio
import sys
import time
from unittest import mock

from django.core.management.base import BaseCommand

from training.telegram_ia import config, voix

EXEMPLE = ("عسلامة Rayen، معاك l'assistante متاع الكوتش. الكوتش زادلك entraînement جديد، "
           "نهار الخميس عشرة ديسمبر، على الخمسة متاع العشية، و يوفى على السبعة متاع العشية. "
           "Au programme : Passes et conservation. D'abord : Passes en triangle. "
           "Ensuite : Conduite de balle en slalom. Ça se passe au terrain Synthétique. "
           "نعاودلك: نهار الخميس عشرة ديسمبر، على الخمسة متاع العشية. "
           "تلقى التفاصيل الكل في message على Telegram. بالسلامة.")


class Command(BaseCommand):
    help = "Génère le même appel avec chaque moteur de voix (HeyGen, Fish Audio, Microsoft) pour les comparer."

    def add_arguments(self, parser):
        parser.add_argument("--moteurs", nargs="+", choices=config.MOTEURS, default=list(config.MOTEURS))
        parser.add_argument("--voix-fish", nargs="+", default=[None], metavar="ID",
                            help="Identifiants de voix fish.audio à essayer (par défaut : VOIX_FISH du .env).")
        parser.add_argument("--texte", default=EXEMPLE, help="Texte à lire (par défaut : un appel d'exemple).")

    def handle(self, *args, **o):
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        dossier = config.DONNEES / "comparaison"
        dossier.mkdir(parents=True, exist_ok=True)
        essais = [(m, v) for m in o["moteurs"] for v in (o["voix_fish"] if m == "fish" else [None])]
        for moteur, voix_fish in essais:
            if moteur != "microsoft" and not config.openrouter_cle(moteur):
                self.stdout.write(self.style.WARNING(f"{moteur} : OPENROUTER_API_KEY manquante dans le .env"))
                continue
            chemin = dossier / (f"fish_{voix_fish}.mp3" if voix_fish else f"{moteur}.mp3")
            chemin.unlink(missing_ok=True)
            debut = time.monotonic()
            try:
                if moteur == "microsoft":
                    asyncio.run(voix._microsoft(o["texte"], chemin))
                else:
                    with mock.patch.object(config, "voix_fish", lambda: voix_fish or config.get("VOIX_FISH")):
                        (voix._heygen if moteur == "heygen" else voix._fish)(o["texte"], chemin)
            except Exception as e:
                detail = getattr(e, "read", lambda: b"")()[:300].decode(errors="replace")
                self.stdout.write(self.style.ERROR(f"{moteur:9} : échec ({e}) {detail}"))
                continue
            self.stdout.write(self.style.SUCCESS(
                f"{moteur:9} : {time.monotonic() - debut:5.1f} s de génération, "
                f"{voix.duree_audio(chemin):5.1f} s d'audio → {chemin}"))
