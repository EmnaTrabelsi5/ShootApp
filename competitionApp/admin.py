from django.contrib import admin

from .models import (
    Competition,
    CorrespondanceEquipe,
    EvenementMatch,
    ImportStatistiques,
    Match,
    StatistiqueMatch,
)


@admin.register(Competition)
class CompetitionAdmin(admin.ModelAdmin):
    list_display = ["nom", "type", "date_debut", "date_fin"]
    filter_horizontal = ["equipes"]


@admin.register(Match)
class MatchAdmin(admin.ModelAdmin):
    list_display = ["__str__", "competition", "date_heure", "statut", "score_domicile", "score_exterieur"]
    list_filter = ["statut", "competition"]


@admin.register(EvenementMatch)
class EvenementMatchAdmin(admin.ModelAdmin):
    list_display = ["match", "type_evenement", "minute", "equipe", "joueur"]
    list_filter = ["type_evenement"]


@admin.register(StatistiqueMatch)
class StatistiqueMatchAdmin(admin.ModelAdmin):
    list_display = ["match", "equipe", "possession", "tirs", "tirs_cadres", "passes", "corners", "fautes"]
    list_filter = ["equipe"]


@admin.register(CorrespondanceEquipe)
class CorrespondanceEquipeAdmin(admin.ModelAdmin):
    list_display = ["nom_externe", "source", "equipe", "date_creation"]
    list_filter = ["source"]
    search_fields = ["nom_externe"]


@admin.register(ImportStatistiques)
class ImportStatistiquesAdmin(admin.ModelAdmin):
    """Le journal est en lecture seule : il se modifie uniquement par l'application
    (confirmer / annuler un import), pour garder une trace fiable."""

    list_display = ["date_creation", "match", "source", "mode", "statut", "auteur", "nom_fichier"]
    list_filter = ["statut", "source", "mode"]
    readonly_fields = [champ.name for champ in ImportStatistiques._meta.fields]

    def has_add_permission(self, request):
        return False
