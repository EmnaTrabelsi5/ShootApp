from django.urls import path

from . import views

# Namespace : dans les templates on écrit {% url 'competitionApp:match_list' %}
app_name = "competitionApp"

urlpatterns = [
    # Matchs
    path("matchs/", views.MatchListView.as_view(), name="match_list"),
    path("matchs/ajouter/", views.MatchCreateView.as_view(), name="match_create"),
    path("matchs/<int:pk>/", views.MatchDetailView.as_view(), name="match_detail"),
    path("matchs/<int:pk>/modifier/", views.MatchUpdateView.as_view(), name="match_update"),
    path("matchs/<int:pk>/supprimer/", views.MatchDeleteView.as_view(), name="match_delete"),

    # Rapport de l'analyste IA (onglet Analyse)
    path("matchs/<int:pk>/rapport/", views.RapportGenererView.as_view(), name="rapport_generer"),

    # Coach tactique IA (match programmé)
    path("matchs/<int:pk>/preparer/", views.PreparerMatchView.as_view(), name="match_preparer"),

    # Validation du résultat (Staff / Admin) et annulation (Admin)
    path("matchs/<int:pk>/valider/", views.MatchValidationView.as_view(), name="match_validation"),
    path(
        "matchs/<int:pk>/annuler-validation/",
        views.MatchAnnulerValidationView.as_view(),
        name="match_annuler_validation",
    ),

    # Statistiques d'un match (saisie des deux équipes)
    path("matchs/<int:pk>/statistiques/", views.MatchStatistiquesView.as_view(), name="match_statistiques"),
    path(
        "matchs/<int:pk>/performances/",
        views.MatchPerformancesView.as_view(),
        name="match_performances",
    ),

    # Import des statistiques (ETL) et page « Données »
    path("matchs/<int:pk>/import/", views.ImportChoixView.as_view(), name="import_choix"),
    path("imports/<int:pk>/", views.ImportDetailView.as_view(), name="import_detail"),
    path("imports/<int:pk>/abandonner/", views.ImportAbandonView.as_view(), name="import_abandon"),
    path("imports/<int:pk>/annuler/", views.ImportAnnulerView.as_view(), name="import_annuler"),
    path("donnees/", views.DonneesView.as_view(), name="donnees"),
    path("donnees/modele.csv", views.ModeleCsvView.as_view(), name="modele_csv"),
    path("donnees/export.csv", views.ExportCsvView.as_view(), name="export_csv"),

    # Comparateur de performances
    path("comparateur/", views.ComparateurView.as_view(), name="comparateur"),

    # Événements d'un match
    path(
        "matchs/<int:match_pk>/evenements/ajouter/",
        views.EvenementCreateView.as_view(),
        name="evenement_create",
    ),
    path("evenements/<int:pk>/modifier/", views.EvenementUpdateView.as_view(), name="evenement_update"),
    path("evenements/<int:pk>/supprimer/", views.EvenementDeleteView.as_view(), name="evenement_delete"),

    # Compétitions
    path("competitions/", views.CompetitionListView.as_view(), name="competition_list"),
    path("competitions/ajouter/", views.CompetitionCreateView.as_view(), name="competition_create"),
    path("competitions/<int:pk>/", views.CompetitionDetailView.as_view(), name="competition_detail"),
    path(
        "competitions/<int:pk>/modifier/",
        views.CompetitionUpdateView.as_view(),
        name="competition_update",
    ),
    path(
        "competitions/<int:pk>/supprimer/",
        views.CompetitionDeleteView.as_view(),
        name="competition_delete",
    ),
]
