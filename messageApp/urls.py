"""Routes de la messagerie, branchées sous /messages/."""
from django.urls import path

from . import views

app_name = "messagerie"

urlpatterns = [
    path("", views.boite, name="boite"),
    path("<int:conversation_id>/", views.boite, name="conversation"),
    path("fichier/<int:message_id>/", views.fichier, name="fichier"),
    # API JSON (polling)
    path("api/etat/", views.api_etat, name="api_etat"),
    path("api/conversations/", views.api_conversations, name="api_conversations"),
    path("api/conversations/nouvelle/", views.api_nouvelle, name="api_nouvelle"),
    path("api/conversations/<int:conversation_id>/", views.api_detail, name="api_detail"),
    path("api/conversations/<int:conversation_id>/envoyer/", views.api_envoyer, name="api_envoyer"),
    path("api/conversations/<int:conversation_id>/ecrit/", views.api_ecrit, name="api_ecrit"),
    path("api/conversations/<int:conversation_id>/sourdine/", views.api_sourdine, name="api_sourdine"),
    path("api/messages/<int:message_id>/reagir/", views.api_reagir, name="api_reagir"),
    path("api/messages/<int:message_id>/supprimer/", views.api_supprimer, name="api_supprimer"),
    path("api/utilisateurs/", views.api_utilisateurs, name="api_utilisateurs"),
]
