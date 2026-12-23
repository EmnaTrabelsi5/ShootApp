from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import visage
from .forms import ConnexionForm, InscriptionForm
from .models import Utilisateur
from .permissions import dashboard_required
from .roles import accueil_du_role, a_acces_dashboard, est_admin
from .visage_views import remettre_essais

# Comptes de démonstration (créés par la migration 0002), affichés en mode DEBUG
COMPTES_TEST = [
    ("president1", "Président"),
    ("entraineur1", "Entraîneur"),
    ("staff1", "Staff"),
    ("scout1", "Scout"),
    ("joueur1", "Joueur"),
    ("admin", "Admin"),
]


def connexion(request):
    suivant = request.POST.get("next") or request.GET.get("next") or ""
    if not url_has_allowed_host_and_scheme(suivant, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        suivant = ""
    if request.user.is_authenticated and request.method == "GET":
        return redirect(suivant or accueil_du_role(request.user))

    form = ConnexionForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        login(request, user)
        remettre_essais(user)
        messages.success(request, f"Bienvenue {user.prenom or user.email} !")
        return redirect(suivant or accueil_du_role(user))
    return render(request, "utilisateurApp/connexion.html", {
        "form": form,
        "next": suivant,
        "visage_disponible": visage.disponible(),
        "comptes_test": COMPTES_TEST if settings.DEBUG else [],
    }, status=400 if form.errors else 200)


def inscription(request):
    if request.user.is_authenticated and request.method == "GET":
        return redirect(accueil_du_role(request.user))

    form = InscriptionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        user = Utilisateur.objects.create_user(
            email=data["email"],
            password=data["password1"],
            prenom=data["prenom"],
            nom=data["nom"],
            telephone=data["telephone"],
            role=data["role"],
        )
        login(request, user)
        messages.success(request, f"Compte créé avec succès ! Bienvenue {user.prenom} !")
        return redirect(accueil_du_role(user))

    return render(request, "utilisateurApp/inscription.html", {
        "form": form,
        "comptes_test": COMPTES_TEST if settings.DEBUG else [],
    }, status=400 if form.errors else 200)


@require_POST
def deconnexion(request):
    logout(request)
    return redirect("accueil")


@dashboard_required
def dashboard(request):
    from django.db.models import Count

    from entraineurApp.models import Entraineur
    from entraineurApp.stats import (
        adjoints_et_equipe_visibles,
        calculer_evolution_entraineur,
        calculer_performance_entraineur,
        calculer_score_et_rang,
        generer_suggestions_coach,
        resume_suggestions,
        staff_du_coach,
    )
    from .models import Utilisateur
    from .roles import LIBELLES, est_admin, est_president

    est_direction = est_admin(request.user) or est_president(request.user)
    coach_connecte = Entraineur.objects.select_related("equipe").filter(pk=request.user.pk).first()

    tous_coachs = list(
        Entraineur.objects.select_related("equipe").all().order_by("nom", "prenom")
    )

    coach_actif = None
    if est_direction:
        coach_id = request.GET.get("coach_id")
        if coach_id:
            coach_actif = next((c for c in tous_coachs if str(c.pk) == str(coach_id)), None)
        if coach_actif is None:
            coach_actif = (
                coach_connecte
                or next((c for c in tous_coachs if c.equipe and c.type == Entraineur.TypeEntraineur.PRINCIPAL), None)
                or (tous_coachs[0] if tous_coachs else None)
            )
    else:
        coach_actif = coach_connecte

    perf = calculer_performance_entraineur(coach_actif) if coach_actif else None
    evaluation = calculer_score_et_rang(perf) if perf else None

    # Adjoints et staff de son équipe visibles par le coach (et leur progression)
    adjoints_progression = []
    if coach_actif:
        # Staff rattaché au coach (adjoints et spécialistes)
        for adj in staff_du_coach(coach_actif):
            p_adj = calculer_performance_entraineur(adj)
            e_adj = calculer_score_et_rang(p_adj)
            adjoints_progression.append({"coach": adj, "perf": p_adj, "eval": e_adj})
        adjoints_progression.sort(key=lambda item: (-item["eval"]["score"], item["coach"].nom))

    # US 4.5 / 4.6 — Évolution mensuelle, Domicile / Extérieur et recommandations staff
    evolution = calculer_evolution_entraineur(coach_actif) if coach_actif else None
    # Recommandations réservées aux entraîneurs (l'Admin et le Président ne les voient pas)
    suggestions = (
        generer_suggestions_coach(coach_actif, perf, adjoints_progression)
        if coach_actif and not est_direction
        else []
    )

    # Rappels e-mail des séances du planning (envoyés 1 h avant aux joueurs convoqués)
    from entraineurApp.notifications import etat_rappels

    rappels_seances = etat_rappels(limite=5, user=request.user)

    # Comparateur global & comptes (Admin / Président)
    classement_coachs = []
    comptes_par_role = []
    total_comptes = 0

    if est_direction:
        for c in tous_coachs:
            p_c = calculer_performance_entraineur(c)
            e_c = calculer_score_et_rang(p_c)
            p_c["eval"] = e_c
            classement_coachs.append(p_c)
        classement_coachs.sort(
            key=lambda p: (-p["eval"]["score"], -p["taux_victoire"], -p["matchs_joues"])
        )

        counts = {
            row["role"]: row["total"]
            for row in Utilisateur.objects.values("role").annotate(total=Count("id"))
        }
        total_comptes = sum(counts.values())
        comptes_par_role = [
            {"code": code, "libelle": LIBELLES.get(code, label), "total": counts.get(code, 0)}
            for code, label in Utilisateur.Role.choices
        ]

    context = {
        "est_direction": est_direction,
        "coach_actif": coach_actif,
        "tous_coachs": tous_coachs,
        "perf": perf,
        "evaluation": evaluation,
        "adjoints_progression": adjoints_progression,
        "evolution": evolution,
        "suggestions": suggestions,
        "suggestions_resume": resume_suggestions(suggestions),
        "rappels_seances": rappels_seances,
        "classement_coachs": classement_coachs,
        "comptes_par_role": comptes_par_role,
        "total_comptes": total_comptes,
    }
    return render(request, "utilisateurApp/dashboard.html", context)
