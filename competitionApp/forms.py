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


class PerformanceMatchForm(forms.Form):
    titulaire = forms.BooleanField(label="Titulaire", required=False)
    minutes_jouees = forms.IntegerField(
        label="Minutes jouées",
        min_value=0,
        max_value=120,
        widget=forms.NumberInput(attrs={"min": 0, "max": 120}),
    )
    buts = forms.IntegerField(label="Buts", min_value=0, widget=forms.NumberInput(attrs={"min": 0}))
    passes_decisives = forms.IntegerField(
        label="Passes décisives",
        min_value=0,
        widget=forms.NumberInput(attrs={"min": 0}),
    )
    tirs = forms.IntegerField(label="Tirs", min_value=0, widget=forms.NumberInput(attrs={"min": 0}))
    cartons_jaunes = forms.IntegerField(
        label="Cartons jaunes",
        min_value=0,
        widget=forms.NumberInput(attrs={"min": 0}),
    )
    cartons_rouges = forms.IntegerField(
        label="Cartons rouges",
        min_value=0,
        widget=forms.NumberInput(attrs={"min": 0}),
    )

    def clean(self):
        cleaned_data = super().clean()
        minutes = cleaned_data.get("minutes_jouees", 0)
        if minutes == 0 and any(
            cleaned_data.get(field, 0)
            for field in (
                "titulaire",
                "buts",
                "passes_decisives",
                "tirs",
                "cartons_jaunes",
                "cartons_rouges",
            )
        ):
            self.add_error("minutes_jouees", "Un joueur avec des statistiques doit avoir joué des minutes.")
        return cleaned_data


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


# ---------------------------------------------------------------------------
# Import des statistiques
# ---------------------------------------------------------------------------

class ImportFichierForm(forms.Form):
    """Envoi d'un fichier depuis le PC : CSV simple ou JSON d'événements StatsBomb."""

    fichier = forms.FileField(
        label="Fichier",
        help_text="CSV (modèle à télécharger) ou fichier d'événements StatsBomb (.json), 10 Mo maximum.",
        widget=forms.ClearableFileInput(attrs={"accept": ".csv,.json"}),
    )


class ImportStatsBombForm(forms.Form):
    """Choix d'un match StatsBomb. Les choix viennent de la liste téléchargée :
    on ne peut envoyer qu'un identifiant présent dans cette liste."""

    match_id = forms.ChoiceField(label="Match StatsBomb")

    def __init__(self, *args, matchs=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["match_id"].choices = [(str(m["match_id"]), m["libelle"]) for m in matchs]


class CorrespondanceForm(forms.Form):
    """Une liste déroulante par équipe du fichier, avec les deux équipes du match."""

    def __init__(self, *args, import_stats, **kwargs):
        super().__init__(*args, **kwargs)
        match = import_stats.match
        choix = [("", "— choisir —"),
                 (str(match.equipe_domicile_id), f"{match.equipe_domicile} (domicile)"),
                 (str(match.equipe_exterieur_id), f"{match.equipe_exterieur} (extérieur)")]
        self.noms = []
        for index, equipe in enumerate(import_stats.equipes_du_fichier()):
            nom = equipe["nom"]
            self.noms.append(nom)
            self.fields[f"equipe_{index}"] = forms.ChoiceField(
                label=f"« {nom} » dans le fichier correspond à",
                choices=choix,
                initial=str(import_stats.correspondances.get(nom, "")),
                widget=forms.Select(attrs={"class": "comp-select"}),
            )

    def clean(self):
        donnees = super().clean()
        choisies = [donnees.get(f"equipe_{i}") for i in range(len(self.noms))]
        if all(choisies) and len(set(choisies)) != len(choisies):
            raise forms.ValidationError("Chaque équipe du fichier doit correspondre à une équipe différente.")
        return donnees

    def correspondances(self):
        return {nom: int(self.cleaned_data[f"equipe_{i}"]) for i, nom in enumerate(self.noms)}


class ExportForm(forms.Form):
    """Filtres de l'export CSV (envoyé en GET)."""

    competition = forms.ModelChoiceField(
        queryset=Competition.objects.all(), required=False,
        empty_label="Toutes les compétitions", label="Compétition",
    )
    saison = forms.TypedChoiceField(coerce=int, required=False, empty_value=None, label="Saison")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.utils import timezone

        from .calendrier import libelle_saison, saison_de

        # Saisons où il existe au moins un match validé (date en heure locale de Tunis)
        dates = Match.objects.filter(valide_par__isnull=False).values_list("date_heure", flat=True)
        saisons = sorted({saison_de(timezone.localtime(d).date()) for d in dates}, reverse=True)
        self.fields["saison"].choices = [("", "Toutes les saisons")] + [
            (annee, libelle_saison(annee)) for annee in saisons
        ]
        for champ in self.fields.values():
            champ.widget.attrs["class"] = "comp-select"
