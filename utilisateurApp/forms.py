import re

from django import forms
from django.contrib.auth.forms import AuthenticationForm

from .models import Utilisateur

# Domaines e-mail reconnus et acceptés à l'inscription
DOMAINES_AUTORISES = {
    "gmail.com",
    "yahoo.com",
    "yahoo.fr",
    "outlook.com",
    "outlook.fr",
    "hotmail.com",
    "hotmail.fr",
    "live.com",
    "live.fr",
    "icloud.com",
    "me.com",
    "proton.me",
    "protonmail.com",
    "orange.fr",
    "free.fr",
    "sfr.fr",
    "laposte.net",
    "wanadoo.fr",
    "gnet.tn",
    "topnet.tn",
    "hexabyte.tn",
    "tunet.tn",
    "yalla.tn",
    "shootapp.tn",
}

ROLES_INSCRIPTION = [
    (Utilisateur.Role.JOUEUR, "Joueur"),
    (Utilisateur.Role.ENTRAINEUR, "Entraîneur"),
    (Utilisateur.Role.STAFF, "Staff"),
    (Utilisateur.Role.SCOUT, "Scout"),
]

_NOM_RE = re.compile(r"^[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ\s'\-]{1,98}$")
_EMAIL_RE = re.compile(r"^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,10}$")
_TEL_RE = re.compile(r"^\+?[\d\s\-]{8,20}$")


class ConnexionForm(AuthenticationForm):
    username = forms.CharField(
        label="Identifiant",
        widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "username", "autocapitalize": "none",
                                      "spellcheck": "false", "placeholder": "ex. president1"}),
    )
    password = forms.CharField(
        label="Mot de passe", strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password", "placeholder": "••••••••"}),
    )
    error_messages = {
        "invalid_login": "Identifiant ou mot de passe incorrect.",
        "inactive": "Ce compte est désactivé.",
    }


class InscriptionForm(forms.Form):
    prenom = forms.CharField(
        label="Prénom",
        max_length=100,
        widget=forms.TextInput(attrs={"placeholder": "ex. Youssef", "autocomplete": "given-name"}),
    )
    nom = forms.CharField(
        label="Nom",
        max_length=100,
        widget=forms.TextInput(attrs={"placeholder": "ex. Msakni", "autocomplete": "family-name"}),
    )
    email = forms.EmailField(
        label="Adresse e-mail",
        widget=forms.EmailInput(attrs={"placeholder": "ex. youssef@gmail.com", "autocomplete": "email"}),
    )
    telephone = forms.CharField(
        label="Téléphone (optionnel)",
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "ex. +216 22 333 444", "autocomplete": "tel"}),
    )
    role = forms.ChoiceField(
        label="Rôle",
        choices=ROLES_INSCRIPTION,
    )
    password1 = forms.CharField(
        label="Mot de passe",
        strip=False,
        widget=forms.PasswordInput(attrs={"placeholder": "8 caractères min. (lettres + chiffres)", "autocomplete": "new-password"}),
    )
    password2 = forms.CharField(
        label="Confirmer le mot de passe",
        strip=False,
        widget=forms.PasswordInput(attrs={"placeholder": "••••••••", "autocomplete": "new-password"}),
    )

    def _clean_person_name(self, value, field_label):
        cleaned = " ".join((value or "").strip().split())
        if len(cleaned) < 2:
            raise forms.ValidationError(f"Le {field_label} doit contenir au moins 2 caractères.")
        if not _NOM_RE.match(cleaned):
            raise forms.ValidationError(f"Le {field_label} ne doit contenir que des lettres, espaces ou tirets.")
        return cleaned

    def clean_prenom(self):
        return self._clean_person_name(self.cleaned_data.get("prenom"), "prénom")

    def clean_nom(self):
        return self._clean_person_name(self.cleaned_data.get("nom"), "nom")

    def clean_email(self):
        email = (self.cleaned_data.get("email") or "").strip().lower()
        if not _EMAIL_RE.match(email):
            raise forms.ValidationError("Format d'adresse e-mail invalide (ex. nom@gmail.com).")
        local, domain = email.split("@", 1)
        if len(local) < 2 or ".." in email or domain.startswith(".") or domain.endswith("."):
            raise forms.ValidationError("Adresse e-mail invalide.")
        if domain not in DOMAINES_AUTORISES:
            raise forms.ValidationError(
                "Utilisez une adresse e-mail reconnue (ex. @gmail.com, @yahoo.com, @outlook.com, @hotmail.com, @icloud.com)."
            )
        if Utilisateur.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Un compte existe déjà avec cette adresse e-mail.")
        return email

    def clean_telephone(self):
        tel = (self.cleaned_data.get("telephone") or "").strip()
        if not tel:
            return ""
        digits = re.sub(r"\D", "", tel)
        if not _TEL_RE.match(tel) or len(digits) < 8 or len(digits) > 15:
            raise forms.ValidationError("Numéro de téléphone invalide (8 à 15 chiffres).")
        return tel

    def clean_password1(self):
        pwd = self.cleaned_data.get("password1") or ""
        if len(pwd) < 8:
            raise forms.ValidationError("Le mot de passe doit contenir au moins 8 caractères.")
        if not re.search(r"[A-Za-z]", pwd) or not re.search(r"\d", pwd):
            raise forms.ValidationError("Le mot de passe doit contenir au moins une lettre et un chiffre.")
        return pwd

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get("password1")
        p2 = cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "Les deux mots de passe ne correspondent pas.")
        return cleaned
