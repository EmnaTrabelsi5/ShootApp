"""Met à jour la présence (« en ligne », « actif il y a X min ») des utilisateurs connectés."""
from django.core.cache import cache

from .services import marquer_actif

INTERVALLE = 30  # au plus une écriture en base toutes les 30 s par utilisateur


class PresenceMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            cle = f"messagerie:presence:{user.pk}"
            if cache.add(cle, 1, INTERVALLE):
                try:
                    marquer_actif(user)
                except Exception:  # table absente avant migrate : on ne bloque pas le site
                    cache.delete(cle)
        return self.get_response(request)
