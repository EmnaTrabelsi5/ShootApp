import re
from datetime import date

from django import forms
from django.contrib.auth import get_user_model

from .models import Joueur

NOM_VALIDE = re.compile(r"^[A-Za-zÀ-ÖØ-öø-ÿ]+(?:[ '’-][A-Za-zÀ-ÖØ-öø-ÿ]+)*$")
TELEPHONE_TN = re.compile(r"^(?:\+216|00216)?(\d{8})$")
AGE_MIN, AGE_MAX = 15, 45
TAILLE_MIN, TAILLE_MAX = 140, 220
POIDS_MIN, POIDS_MAX = 40, 130
PHOTO_MAX = 5 * 1024 * 1024  # 5 Mo
NB_NUMEROS_PROPOSES = 8


def age_au(naissance, jour):
    return jour.year - naissance.year - ((jour.month, jour.day) < (naissance.month, naissance.day))


def joueurs_meme_groupe(equipe, exclure_pk=None):
    """Joueurs qui partagent la même liste de numéros : même équipe, ou tous les joueurs sans équipe."""
    qs = Joueur.objects.filter(equipe=equipe) if equipe else Joueur.objects.filter(equipe__isnull=True)
    return qs.exclude(pk=exclure_pk) if exclure_pk else qs


def numeros_libres(equipe, exclure_pk=None, nombre=NB_NUMEROS_PROPOSES):
    pris = set(joueurs_meme_groupe(equipe, exclure_pk).values_list("numero_maillot", flat=True))
    return [n for n in range(1, 100) if n not in pris][:nombre]


class JoueurForm(forms.ModelForm):
    """Formulaire d'ajout / modification d'un joueur (popup du Vestiaire).

    Règle des numéros : un numéro de maillot est unique dans une équipe ; les joueurs
    sans équipe forment un groupe à part, où chaque numéro est aussi unique.
    """

    class Meta:
        model = Joueur
        fields = [
            "poste", "statut",
            "prenom", "nom", "email", "telephone", "date_naissance", "nationalite",
            "numero_maillot", "pied_fort", "taille_cm", "poids_kg", "equipe", "photo",
        ]
        labels = {
            "poste": "Poste",
            "statut": "Statut",
            "prenom": "Prénom",
            "nom": "Nom",
            "email": "E-mail",
            "telephone": "Téléphone",
            "date_naissance": "Date de naissance",
            "nationalite": "Nationalité",
            "numero_maillot": "N° de maillot",
            "pied_fort": "Pied fort",
            "taille_cm": "Taille (cm)",
            "poids_kg": "Poids (kg)",
            "equipe": "Équipe",
            "photo": "Photo",
        }
        widgets = {
            "poste": forms.RadioSelect,
            "statut": forms.RadioSelect,
            "prenom": forms.TextInput(attrs={"placeholder": "ex : Youssef", "autocomplete": "off", "maxlength": 50}),
            "nom": forms.TextInput(attrs={"placeholder": "ex : Msakni", "autocomplete": "off", "maxlength": 50}),
            "email": forms.EmailInput(attrs={"placeholder": "joueur@club.tn"}),
            "telephone": forms.TextInput(attrs={"placeholder": "+216 22 123 456", "inputmode": "tel"}),
            "date_naissance": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "nationalite": forms.TextInput(attrs={"placeholder": "ex : Tunisienne"}),
            "numero_maillot": forms.NumberInput(attrs={"min": 1, "max": 99, "step": 1, "placeholder": "1 à 99"}),
            "taille_cm": forms.NumberInput(attrs={"min": TAILLE_MIN, "max": TAILLE_MAX, "placeholder": "ex : 180"}),
            "poids_kg": forms.NumberInput(attrs={"min": POIDS_MIN, "max": POIDS_MAX, "step": "0.1", "placeholder": "ex : 74.5"}),
            "photo": forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp,image/gif"}),
        }
        error_messages = {
            "prenom": {"required": "Le prénom est obligatoire."},
            "nom": {"required": "Le nom est obligatoire."},
            "email": {"required": "L'e-mail est obligatoire.", "invalid": "Saisis une adresse e-mail valide (ex. joueur@club.tn)."},
            "poste": {"required": "Choisis le poste du joueur.", "invalid_choice": "Poste inconnu."},
            "statut": {"required": "Choisis l'état physique du joueur.", "invalid_choice": "Statut inconnu."},
            "pied_fort": {"invalid_choice": "Pied fort inconnu."},
            "equipe": {"invalid_choice": "Cette équipe n'existe pas."},
            "date_naissance": {"invalid": "Date de naissance invalide."},
            "numero_maillot": {"required": "Le numéro de maillot est obligatoire.", "invalid": "Le numéro doit être un nombre entier."},
            "taille_cm": {"invalid": "La taille doit être un nombre entier de centimètres."},
            "poids_kg": {"invalid": "Le poids doit être un nombre (ex. 74.5)."},
            "photo": {"invalid_image": "Ce fichier n'est pas une image valide (JPG, PNG, WEBP ou GIF)."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Pas d'option vide « --------- » pour les boutons radio
        self.fields["poste"].choices = Joueur.Poste.choices
        self.fields["statut"].choices = Joueur.Statut.choices
        self.fields["pied_fort"].choices = [("", "Non précisé")] + list(Joueur.PiedFort.choices)
        self.fields["equipe"].empty_label = "Sans équipe"
        numero = self.fields["numero_maillot"]
        numero.required = True
        numero.widget.attrs["required"] = True
        # Bornes 1 à 99 vérifiées dans clean_numero_maillot, avec un message en français
        numero.validators = [v for v in numero.validators if not hasattr(v, "limit_value")]

    # ------------------------------------------------------------ identité
    def _nom_propre(self, champ, libelle):
        valeur = " ".join((self.cleaned_data.get(champ) or "").split())
        if not 2 <= len(valeur) <= 50:
            raise forms.ValidationError(f"Le {libelle} doit contenir entre 2 et 50 caractères.")
        if not NOM_VALIDE.match(valeur):
            raise forms.ValidationError(
                f"Le {libelle} ne peut contenir que des lettres, des espaces, des tirets et des apostrophes."
            )
        return valeur

    def clean_prenom(self):
        return self._nom_propre("prenom", "prénom")

    def clean_nom(self):
        return self._nom_propre("nom", "nom")

    def clean_email(self):
        email = (self.cleaned_data.get("email") or "").strip().lower()
        autre = get_user_model().objects.filter(email__iexact=email).exclude(pk=self.instance.pk).first()
        if autre:
            raise forms.ValidationError(f"Cet e-mail est déjà utilisé par {autre}.")
        return email

    def clean_telephone(self):
        brut = (self.cleaned_data.get("telephone") or "").strip()
        if not brut:
            return ""
        m = TELEPHONE_TN.match(re.sub(r"[\s.\-()]", "", brut))
        if not m:
            raise forms.ValidationError("Numéro tunisien attendu : 8 chiffres, avec +216 en option (ex. +216 22 123 456).")
        n = m.group(1)
        return f"+216 {n[:2]} {n[2:5]} {n[5:]}"

    def clean_date_naissance(self):
        naissance = self.cleaned_data.get("date_naissance")
        if not naissance:
            return naissance
        aujourdhui = date.today()
        if naissance > aujourdhui:
            raise forms.ValidationError("La date de naissance ne peut pas être dans le futur.")
        age = age_au(naissance, aujourdhui)
        if not AGE_MIN <= age <= AGE_MAX:
            raise forms.ValidationError(f"Le joueur doit avoir entre {AGE_MIN} et {AGE_MAX} ans (ici {age} ans).")
        return naissance

    def clean_nationalite(self):
        valeur = " ".join((self.cleaned_data.get("nationalite") or "").split())
        if valeur and (len(valeur) > 60 or not NOM_VALIDE.match(valeur)):
            raise forms.ValidationError("La nationalité ne peut contenir que des lettres, des espaces et des tirets.")
        return valeur

    # ------------------------------------------------------------ profil sportif
    def clean_numero_maillot(self):
        numero = self.cleaned_data.get("numero_maillot")
        if numero is not None and not 1 <= numero <= 99:
            raise forms.ValidationError("Le numéro de maillot doit être compris entre 1 et 99.")
        return numero

    def clean_taille_cm(self):
        taille = self.cleaned_data.get("taille_cm")
        if taille is not None and not TAILLE_MIN <= taille <= TAILLE_MAX:
            raise forms.ValidationError(f"La taille doit être comprise entre {TAILLE_MIN} et {TAILLE_MAX} cm.")
        return taille

    def clean_poids_kg(self):
        poids = self.cleaned_data.get("poids_kg")
        if poids is not None and not POIDS_MIN <= poids <= POIDS_MAX:
            raise forms.ValidationError(f"Le poids doit être compris entre {POIDS_MIN} et {POIDS_MAX} kg.")
        return poids

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if photo and hasattr(photo, "content_type") and photo.size > PHOTO_MAX:
            raise forms.ValidationError("La photo ne doit pas dépasser 5 Mo.")
        return photo

    def clean(self):
        cleaned = super().clean()
        numero = cleaned.get("numero_maillot")
        if numero and "equipe" not in self.errors:
            equipe = cleaned.get("equipe")
            autre = joueurs_meme_groupe(equipe, self.instance.pk).filter(numero_maillot=numero).first()
            if autre:
                ou = f" dans {equipe}" if equipe else " (joueurs sans équipe)"
                libres = numeros_libres(equipe, self.instance.pk)
                message = f"Le numéro {numero} est déjà porté par {autre}{ou}."
                if libres:
                    message += f" Numéros libres : {', '.join(map(str, libres))}…"
                self.add_error("numero_maillot", message)
        return cleaned

    def save(self, commit=True):
        joueur = super().save(commit=False)
        if not joueur.pk:
            # Le joueur est créé par le coach : pas de mot de passe pour l'instant
            joueur.set_unusable_password()
        if commit:
            joueur.save()
        return joueur
