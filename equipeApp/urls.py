from django.urls import path

from . import views

app_name = "equipes"

urlpatterns = [
    path("", views.liste, name="liste"),
    path("mon-equipe/", views.mon_equipe, name="mon_equipe"),
    path("creer/", views.creer, name="creer"),
    path("api/villes/", views.api_villes, name="api_villes"),
    path("api/analyse-ia/", views.analyse_ia, name="analyse_ia"),
    path("api/chat-ia/", views.chat_ia, name="chat_ia"),
    path("api/chat-ia/appliquer/", views.chat_ia_appliquer, name="chat_ia_appliquer"),
    path("sw.js", views.service_worker, name="sw_js"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/remplacer/", views.corriger, name="corriger"),
    path("<int:pk>/modifier/", views.modifier, name="modifier"),
    path("<int:pk>/supprimer/", views.supprimer, name="supprimer"),
]
