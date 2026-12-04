"""
Déclenchement automatique : dès qu'une séance est ajoutée, modifiée ou supprimée (annulée), les appels et
messages des joueurs convoqués sont mis en file d'attente. L'appel lui-même est passé par le programme
`python manage.py appels_telegram` : l'enregistrement de la séance n'est jamais ralenti ni bloqué,
même si Telegram est hors ligne.
"""
import logging
import sys

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from . import config, file_attente

log = logging.getLogger(__name__)


def _actif():
    """Appels configurés, et jamais pendant « manage.py test » (la vraie file d'appels n'est pas touchée)."""
    return config.telegram_configure() and sys.argv[1:2] != ["test"]


def _joueurs(seance):
    from joueurApp.models import Joueur
    return list(Joueur.objects.filter(pk__in=seance.joueurs_ids or [], is_active=True).only("id", "telephone"))


def planifier_seance(seance):
    if not _actif():                              # appels non configurés : rien à faire
        return 0
    if seance.type_seance == "MATCH" or not seance.joueurs_ids:
        file_attente.annuler_seance(seance.pk)   # plus personne à prévenir
        return 0
    return file_attente.planifier(seance, _joueurs(seance))


@receiver(post_save, sender="training.Seance", dispatch_uid="telegram_ia_planifier")
def _seance_enregistree(sender, instance, **kwargs):
    try:
        planifier_seance(instance)
    except Exception:
        log.exception("Mise en file des appels Telegram impossible (la séance est bien enregistrée)")


@receiver(post_delete, sender="training.Seance", dispatch_uid="telegram_ia_annuler")
def _seance_supprimee(sender, instance, **kwargs):
    try:
        if not _actif():
            return
        if instance.type_seance == "MATCH" or not instance.joueurs_ids:
            file_attente.annuler_seance(instance.pk)
        else:
            file_attente.seance_supprimee(instance, _joueurs(instance))
    except Exception:
        log.exception("Mise en file de l'annulation Telegram impossible")
