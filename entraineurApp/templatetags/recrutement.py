"""{% popup_recrutement %} : charge le popup des demandes de recrutement (utilisé dans base.html)."""
from django import template

from utilisateurApp.roles import peut_voir_entraineurs

register = template.Library()


@register.inclusion_tag("entraineurApp/_popup_recrutement_js.html", takes_context=True)
def popup_recrutement(context):
    user = getattr(context.get("request"), "user", None)
    return {"actif": user is not None and peut_voir_entraineurs(user)}
