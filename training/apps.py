from django.apps import AppConfig


class TrainingConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'training'

    def ready(self):
        from .telegram_ia import signaux  # noqa: F401 — appels / rappels Telegram à la planification
        from .telegram_ia.lancement import demarrer_avec_serveur
        demarrer_avec_serveur()           # programme d'appels, lancé avec « manage.py runserver »
