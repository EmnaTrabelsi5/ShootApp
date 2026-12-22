"""Filtre de template pour les droits d'accès : {% load acces %} … {% if user|peut:"seances" %}."""
from django import template

from utilisateurApp.roles import REGLES_MENU, est_admin

register = template.Library()


@register.filter
def peut(user, regle):
    verifie = REGLES_MENU.get(regle)
    return bool(verifie and verifie(user))


@register.inclusion_tag("utilisateurApp/_popup_alertes_js.html", takes_context=True)
def popup_alertes(context):
    """Popup des alertes de visage, pour l'administrateur (utilisé dans base.html)."""
    user = getattr(context.get("request"), "user", None)
    return {"actif": user is not None and est_admin(user)}
