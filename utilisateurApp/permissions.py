from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect

from .roles import a_acces_dashboard, est_admin, peut_gerer_entraineurs, peut_voir_entraineurs


def admin_required(vue):
    """Accès réservé aux administrateurs du club."""
    @login_required
    @wraps(vue)
    def verifie(request, *args, **kwargs):
        if not est_admin(request.user):
            messages.error(request, "Accès réservé aux administrateurs.")
            return redirect("comptes:dashboard" if request.user.is_authenticated else "comptes:connexion")
        return vue(request, *args, **kwargs)
    return verifie


def dashboard_required(vue):
    """Accès réservé à la direction (Président, Admin) et aux Entraîneurs."""
    @login_required
    @wraps(vue)
    def verifie(request, *args, **kwargs):
        if not a_acces_dashboard(request.user):
            messages.error(request, "Le tableau de bord est réservé aux entraîneurs, présidents et administrateurs.")
            return redirect("joueurs:liste")
        return vue(request, *args, **kwargs)
    return verifie


def lecture_entraineurs_required(vue):
    """Consultation de l'effectif des entraîneurs : Admin, Président ou Entraîneur."""
    @login_required
    @wraps(vue)
    def verifie(request, *args, **kwargs):
        if not peut_voir_entraineurs(request.user):
            messages.error(request, "Accès réservé aux entraîneurs et à la direction du club.")
            return redirect("joueurs:liste")
        return vue(request, *args, **kwargs)
    return verifie


def gestion_entraineurs_required(vue):
    """Création, modification et suppression : réservé à la direction (Admin et Président)."""
    @login_required
    @wraps(vue)
    def verifie(request, *args, **kwargs):
        if not peut_gerer_entraineurs(request.user):
            messages.error(request, "Seuls le président et l'administrateur peuvent gérer les entraîneurs.")
            return redirect("entraineur:liste")
        return vue(request, *args, **kwargs)
    return verifie


# ---------------------------------------------------------------------------
# Contrôle d'accès générique (règles de utilisateurApp/roles.py)
# ---------------------------------------------------------------------------

def acces_requis(regle, message="Vous n'avez pas accès à cette page."):
    """Décorateur de vue : connexion obligatoire puis regle(user) doit être vraie."""
    def decorateur(vue):
        @login_required
        @wraps(vue)
        def verifie(request, *args, **kwargs):
            if not regle(request.user):
                messages.error(request, message)
                return redirect("accueil")
            return vue(request, *args, **kwargs)
        return verifie
    return decorateur


class AccesRequisMixin:
    """Mixin de vue classe : connexion obligatoire puis regle_acces(user) doit être vraie."""

    regle_acces = None
    message_acces = "Vous n'avez pas accès à cette page."

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            from django.contrib.auth.views import redirect_to_login

            return redirect_to_login(request.get_full_path())
        regle = type(self).regle_acces
        if regle is not None and not regle(request.user):
            messages.error(request, self.message_acces)
            return redirect("accueil")
        return super().dispatch(request, *args, **kwargs)
