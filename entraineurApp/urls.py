from django.urls import path
from . import composition_views, views

app_name = "entraineur"

urlpatterns = [
    path("", views.liste, name="liste"),
    path("compositions/", composition_views.composition_liste, name="composition_liste"),
    path("compositions/creer/", composition_views.composition_editer, name="composition_creer"),
    path("compositions/sauvegarder/", composition_views.composition_sauvegarder_json, name="composition_sauvegarder_nouveau"),
    path("compositions/<int:pk>/", composition_views.composition_editer, name="composition_editer"),
    path("compositions/<int:pk>/sauvegarder/", composition_views.composition_sauvegarder_json, name="composition_sauvegarder"),
    path("compositions/<int:pk>/dupliquer/", composition_views.composition_dupliquer, name="composition_dupliquer"),
    path("compositions/<int:pk>/supprimer/", composition_views.composition_supprimer, name="composition_supprimer"),
    path("compositions/<int:pk>/restaurer/", composition_views.composition_restaurer, name="composition_restaurer"),
    path("<int:pk>/", views.detail, name="detail"),
    path("creer/", views.creer, name="creer"),
    path("<int:pk>/editer/", views.editer, name="editer"),
    path("<int:pk>/supprimer/", views.supprimer_entraineur, name="supprimer"),
    path("<int:pk>/affecter-equipe/", views.affecter_equipe, name="affecter_equipe"),
    path("<int:pk>/recruter/", views.recruter, name="recruter"),
    path("<int:pk>/retirer-du-staff/", views.retirer_du_staff, name="retirer_du_staff"),
    path("comparer/", views.comparer, name="comparer"),
    path("<int:pk>/bilan-ia/generer/", views.generer_bilan_ia, name="generer_bilan_ia"),
    path("seances/<int:pk>/apercu-rappel/", views.apercu_rappel_seance, name="apercu_rappel"),
]
