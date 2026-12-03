from django import forms

from equipeApp.models import Equipe

from .models import Competition, EvenementMatch, Match, StatistiqueMatch


class CompetitionForm(forms.ModelForm):
    class Meta:
        model = Competition
        fields = ["nom", "type", "photo", "date_debut", "date_fin", "equipes", "description"]
        widgets = {
            # type="date" affiche un calendrier dans le navigateur
            "date_debut": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "date_fin": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "equipes": forms.CheckboxSelectMultiple(),
            "description": forms.Textarea(attrs={"rows": 3}),
        }
        # Libellés affichés dans le formulaire (avec les accents)
        labels = {
            "date_debut": "Date de début",
            "date_fin": "Date de fin",
            "equipes": "Équipes participantes",
            "photo": "Photo / Logo de la compétition",
        }


class MatchForm(forms.ModelForm):
    """Formulaire de création : les scores, le statut et valide_par ne sont pas exposés.
    Le statut prend automatiquement la valeur par défaut « Programmé »."""

    class Meta:
        model = Match
        fields = ["competition", "equipe_domicile", "equipe_exterieur", "date_heure", "lieu"]
        widgets = {
            "date_heure": forms.DateTimeInput(
                attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
            ),
        }
        labels = {
            "competition": "Compétition",
            "equipe_domicile": "Équipe à domicile",
            "equipe_exterieur": "Équipe extérieure",
            "date_heure": "Date et heure",
        }


class MatchModifierForm(MatchForm):
    """Formulaire de modification : on ajoute le statut (ex : En cours, Reporté, Annulé)."""

    class Meta(MatchForm.Meta):
        fields = MatchForm.Meta.fields + ["statut"]


class EvenementMatchForm(forms.ModelForm):
    """Le match n'est pas dans le formulaire : il est fixé par la vue (depuis l'URL)."""

    class Meta:
        model = EvenementMatch
        fields = [
            "type_evenement", "equipe", "joueur", "joueur_entrant",
            "minute", "minute_additionnelle", "description",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 2}),
        }
        labels = {
            "type_evenement": "Type d'événement",
            "equipe": "Équipe",
            "joueur": "Joueur (sortant pour un remplacement)",
            "joueur_entrant": "Joueur entrant",
            "minute_additionnelle": "Temps additionnel (minutes)",
        }



class ValidationResultatForm(forms.Form):
    """Saisie du score final + validation en une seule étape.

    C'est un formulaire simple (forms.Form) et non un ModelForm : un ModelForm
    relancerait Match.clean(), c'est-à-dire les règles de PLANIFICATION (équipes
    inscrites, période de la compétition...), qui ne concernent pas la saisie du score.
    valide_par et date_validation ne sont pas dans le formulaire : la vue les remplit."""

    score_domicile = forms.IntegerField(min_value=0, max_value=99)
    score_exterieur = forms.IntegerField(min_value=0, max_value=99)

    def __init__(self, *args, match=None, **kwargs):
        super().__init__(*args, **kwargs)
        if match is not None:
            self.fields["score_domicile"].label = f"Buts de {match.equipe_domicile}"
            self.fields["score_exterieur"].label = f"Buts de {match.equipe_exterieur}"


class StatistiqueMatchForm(forms.ModelForm):
    """Statistiques d'UNE équipe. La page de saisie affiche ce formulaire deux fois
    (une fois par équipe, avec un préfixe différent) pour tout enregistrer d'un coup."""

    class Meta:
        model = StatistiqueMatch
        fields = ["possession", "tirs", "tirs_cadres", "passes", "passes_reussies", "corners", "fautes"]
        labels = {
            "possession": "Possession (%)",
            "tirs": "Tirs",
            "tirs_cadres": "Tirs cadrés",
            "passes": "Passes",
            "passes_reussies": "Passes réussies",
            "corners": "Corners",
            "fautes": "Fautes",
        }
        widgets = {nom: forms.NumberInput(attrs={"min": 0}) for nom in fields}


class ComparateurForm(forms.Form):
    """Critères du comparateur (formulaire envoyé en GET : l'URL peut être partagée)."""

    equipe_a = forms.ModelChoiceField(queryset=Equipe.objects.order_by("nom"), label="Équipe A")
    equipe_b = forms.ModelChoiceField(queryset=Equipe.objects.order_by("nom"), label="Équipe B")
    competition = forms.ModelChoiceField(
        queryset=Competition.objects.all(), required=False,
        empty_label="Toutes les compétitions", label="Compétition",
    )
    date_debut = forms.DateField(
        required=False, label="Du", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )
    date_fin = forms.DateField(
        required=False, label="Au", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )

    def clean(self):
        cleaned_data = super().clean()
        equipe_a = cleaned_data.get("equipe_a")
        equipe_b = cleaned_data.get("equipe_b")
        date_debut = cleaned_data.get("date_debut")
        date_fin = cleaned_data.get("date_fin")
        if equipe_a and equipe_b and equipe_a == equipe_b:
            self.add_error("equipe_b", "Choisissez deux équipes différentes.")
        if date_debut and date_fin and date_fin < date_debut:
            self.add_error("date_fin", "La date de fin doit être après la date de début.")
        return cleaned_data
