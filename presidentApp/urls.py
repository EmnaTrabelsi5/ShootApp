from django.urls import path

from . import views

app_name = "presidents"

urlpatterns = [
    path("", views.liste, name="liste"),
    path("creer/", views.creer, name="creer"),
    path("exporter/excel/", views.exporter_liste_excel, name="exporter_liste_excel"),
    path("exporter/csv/", views.exporter_liste_csv, name="exporter_liste_csv"),
    path("exporter/pdf/", views.exporter_liste_pdf, name="exporter_liste_pdf"),
    path("api/meilleur-president/", views.meilleur_president_api, name="meilleur_president"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/exporter/excel/", views.exporter_detail_excel, name="exporter_detail_excel"),
    path("<int:pk>/exporter/csv/", views.exporter_detail_csv, name="exporter_detail_csv"),
    path("<int:pk>/exporter/pdf/", views.exporter_detail_pdf, name="exporter_detail_pdf"),
    path("<int:pk>/modifier/", views.modifier, name="modifier"),
    path("<int:pk>/supprimer/", views.supprimer, name="supprimer"),
]
