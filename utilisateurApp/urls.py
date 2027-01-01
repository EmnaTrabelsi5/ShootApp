from django.urls import path

from . import comptes_views, views, visage_views

app_name = "comptes"

urlpatterns = [
    path("connexion/", views.connexion, name="connexion"),
    path("inscription/", views.inscription, name="inscription"),
    path("deconnexion/", views.deconnexion, name="deconnexion"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("comptes/", comptes_views.gestion, name="gestion"),
    path("comptes/<int:pk>/etat/", comptes_views.changer_etat, name="changer_etat"),
    path("comptes/<int:pk>/supprimer/", comptes_views.supprimer, name="supprimer"),
    path("comptes/alertes/", comptes_views.liste_alertes, name="alertes"),
    path("comptes/alertes/nouvelle/", comptes_views.alerte_nouvelle, name="alerte_nouvelle"),
    path("comptes/alertes/<int:pk>/photo/", comptes_views.alerte_photo, name="alerte_photo"),
    path("comptes/alertes/<int:pk>/effacer/", comptes_views.alerte_effacer, name="alerte_effacer"),
    path("visage/", visage_views.reglages, name="visage"),
    path("visage/activer/", visage_views.activer, name="visage_activer"),
    path("visage/desactiver/", visage_views.desactiver, name="visage_desactiver"),
    path("connexion/visage/", visage_views.debut, name="visage_debut"),
    path("connexion/visage/image/", visage_views.image, name="visage_image"),
]
