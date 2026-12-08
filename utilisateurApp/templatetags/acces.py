"""Filtre de template pour les droits d'accès : {% load acces %} … {% if user|peut:"seances" %}."""
from django import template

from utilisateurApp.roles import REGLES_MENU

register = template.Library()


@register.filter
def peut(user, regle):
    verifie = REGLES_MENU.get(regle)
    return bool(verifie and verifie(user))
