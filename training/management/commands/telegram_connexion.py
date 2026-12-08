"""
Connexion (une seule fois) du compte Telegram qui passera les appels.

    python manage.py telegram_connexion

Telegram demande le numéro du compte puis le code reçu dans l'application : c'est vous qui les tapez.
La session est ensuite gardée dans training/telegram_ia/donnees/ (ne pas partager ce dossier).
"""
import asyncio

from django.core.management.base import BaseCommand, CommandError

from training.telegram_ia import config


class Command(BaseCommand):
    help = "Connecte le compte Telegram utilisé pour appeler les joueurs (à faire une seule fois)."

    def add_arguments(self, parser):
        parser.add_argument("--numero", help="Numéro du compte qui appellera (sinon il est demandé).")

    def handle(self, *args, **options):
        if not config.telegram_configure():
            raise CommandError("Renseignez TELEGRAM_API_ID et TELEGRAM_API_HASH dans training/telegram_ia/.env "
                               "(modèle : .env.exemple).")
        from pyrogram import Client

        from training.telegram_ia.appel import normaliser_numero
        numero = normaliser_numero(options.get("numero") or "") or None

        async def connexion():
            async with Client(config.session(), api_id=config.api_id(), api_hash=config.api_hash(),
                              phone_number=numero) as app:
                moi = await app.get_me()
                return f"{moi.first_name or ''} {moi.last_name or ''} (+{moi.phone_number})".strip()

        qui = asyncio.run(connexion())
        self.stdout.write(self.style.SUCCESS(f"Compte Telegram connecté : {qui}"))
        self.stdout.write("Lancez maintenant : python manage.py appels_telegram")
