from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from utilisateurApp.permissions import (
    gestion_entraineurs_required,
    lecture_entraineurs_required,
)
from utilisateurApp.roles import peut_gerer_entraineurs, peut_voir_liste_entraineurs
from .forms import AffectationEquipeForm, EntraineurForm
from .comparateur import generer_comparaison, remettre_les_noms, tableau_comparatif
from .ia_bilan import generer_bilan, ia_configuree
from .models import BilanIA, ComparaisonIA, Entraineur
from .stats import (
    adjoints_et_equipe_visibles,
    calculer_evolution_entraineur,
    calculer_performance_entraineur,
    calculer_score_et_rang,
    generer_suggestions_coach,
    resume_suggestions,
    staff_du_coach,
)


def _est_coach_principal(user):
    if not getattr(user, "is_authenticated", False):
        return None
    return Entraineur.objects.select_related("equipe").filter(
        Q(type=Entraineur.TypeEntraineur.PRINCIPAL) | Q(fonction__iexact="PRINCIPAL"),
        pk=user.pk,
    ).first()


def _peut_gerer_cet_adjoint(user, coach):
    if peut_gerer_entraineurs(user):
        return True
    principal = _est_coach_principal(user)
    if not principal or coach.pk == principal.pk:
        return False
    if coach.type == Entraineur.TypeEntraineur.PRINCIPAL:
        return False
    return adjoints_et_equipe_visibles(principal).filter(pk=coach.pk).exists()


def _peut_voir_ce_coach(user, coach):
    """Direction : tous les coachs. Entraîneur : sa fiche, ses adjoints et le staff de son équipe."""
    if peut_gerer_entraineurs(user):
        return True
    coach_connecte = Entraineur.objects.select_related("equipe").filter(pk=user.pk).first()
    return adjoints_et_equipe_visibles(coach_connecte).filter(pk=coach.pk).exists()


@lecture_entraineurs_required
def liste(request):
    """
    Tableau de bord et annuaire du staff technique.
    - Admin / Président : voit tous les entraîneurs.
    - Entraîneur : redirigé vers sa propre fiche (la liste complète est réservée à la direction).
    """
    # Liste complète réservée à l'Admin et au Président ; un entraîneur est renvoyé vers sa fiche
    if not peut_voir_liste_entraineurs(request.user):
        if Entraineur.objects.filter(pk=request.user.pk).exists():
            return redirect("entraineur:detail", pk=request.user.pk)
        messages.error(request, "La liste des entraîneurs est réservée à l'administrateur et au président.")
        return redirect("joueurs:liste")

    q = request.GET.get("q", "").strip()
    specialite_filter = request.GET.get("specialite", "").strip()
    type_filter = request.GET.get("type", "").strip()

    base_qs = Entraineur.objects.select_related("equipe").all().order_by("nom", "prenom")
    peut_gerer = peut_gerer_entraineurs(request.user)

    if not peut_gerer:
        coach_connecte = Entraineur.objects.select_related("equipe").filter(pk=request.user.pk).first()
        base_qs = adjoints_et_equipe_visibles(coach_connecte, base_qs)

    qs = base_qs

    if q:
        qs = qs.filter(
            Q(nom__icontains=q)
            | Q(prenom__icontains=q)
            | Q(email__icontains=q)
            | Q(specialite__icontains=q)
            | Q(type__icontains=q)
        )

    if specialite_filter:
        qs = qs.filter(specialite=specialite_filter)

    if type_filter:
        qs = qs.filter(type=type_filter)

    # Indicateurs statistiques sur le périmètre visible
    total = base_qs.count()
    avec_equipe = base_qs.filter(equipe__isnull=False).count()
    libres = base_qs.filter(equipe__isnull=True).count()
    principaux = base_qs.filter(type=Entraineur.TypeEntraineur.PRINCIPAL).count()

    stats = {
        "total": total,
        "avec_equipe": avec_equipe,
        "libres": libres,
        "principaux": principaux,
    }

    entraineurs_list = list(qs)
    for coach in entraineurs_list:
        perf = calculer_performance_entraineur(coach)
        coach.perf = perf
        coach.eval = calculer_score_et_rang(perf)

    # US 4.6 — Recommandations & suggestions staff : réservées aux entraîneurs (pas à la direction)
    suggestions = []
    if not peut_gerer:
        coach_connecte = next((c for c in entraineurs_list if c.pk == request.user.pk), None)
        if coach_connecte is None:
            coach_connecte = Entraineur.objects.select_related("equipe").filter(pk=request.user.pk).first()
            if coach_connecte is not None:
                coach_connecte.perf = calculer_performance_entraineur(coach_connecte)
        if coach_connecte is not None:
            suggestions = generer_suggestions_coach(coach_connecte, coach_connecte.perf)

    context = {
        "entraineurs": entraineurs_list,
        "stats": stats,
        "q": q,
        "specialite_filter": specialite_filter,
        "type_filter": type_filter,
        "specialites": Entraineur.Specialite.choices,
        "types": Entraineur.TypeEntraineur.choices,
        "peut_gerer": peut_gerer,
        "suggestions": suggestions,
        "suggestions_resume": resume_suggestions(suggestions),
    }
    return render(request, "entraineurApp/liste.html", context)


@lecture_entraineurs_required
def detail(request, pk):
    """
    Fiche profil complète de l'entraîneur.
    Un entraîneur ne peut consulter que son profil, ceux de son équipe et ses adjoints.
    """
    coach = get_object_or_404(Entraineur.objects.select_related("equipe"), pk=pk)

    if not _peut_voir_ce_coach(request.user, coach):
        messages.error(
            request,
            "Vous ne pouvez consulter que votre fiche, vos adjoints et le staff de votre équipe."
        )
        return redirect("entraineur:liste")

    seances = coach.entrainements.all()[:6]
    perf = calculer_performance_entraineur(coach)
    evaluation = calculer_score_et_rang(perf)

    # US 4.5 — Évolution mensuelle, bilan Domicile / Extérieur et progression des adjoints (bilan PDF)
    evolution = calculer_evolution_entraineur(coach)
    adjoints_progression = []
    for adj in staff_du_coach(coach):
        p_adj = calculer_performance_entraineur(adj)
        adjoints_progression.append({"coach": adj, "perf": p_adj, "eval": calculer_score_et_rang(p_adj)})
    adjoints_progression.sort(key=lambda item: (-item["eval"]["score"], item["coach"].nom))

    principal_connecte = _est_coach_principal(request.user)
    peut_modifier = _peut_gerer_cet_adjoint(request.user, coach) or (request.user.pk == coach.pk)
    peut_supprimer = _peut_gerer_cet_adjoint(request.user, coach) and (request.user.pk != coach.pk)

    context = {
        "entraineur": coach,
        "seances": seances,
        "perf": perf,
        "evaluation": evaluation,
        "evolution": evolution,
        "adjoints_progression": adjoints_progression,
        "peut_modifier": peut_modifier,
        "peut_supprimer": peut_supprimer,
        "peut_affecter": peut_gerer_entraineurs(request.user),
        "peut_recruter": bool(principal_connecte) and coach.est_libre and coach.pk != request.user.pk,
        "peut_retirer": bool(coach.staff_de_id) and (
            peut_gerer_entraineurs(request.user) or coach.staff_de_id == request.user.pk
        ),
        "affectation_form": AffectationEquipeForm(coach=coach) if peut_gerer_entraineurs(request.user) else None,
        # Bilan rédigé par IA : le dernier généré pour ce coach
        "bilan_ia": coach.bilans_ia.select_related("cree_par").first(),
        "nb_bilans_ia": coach.bilans_ia.count(),
        "ia_configuree": ia_configuree(),
    }
    return render(request, "entraineurApp/detail.html", context)


# ---------------------------------------------------------------------------
# Bilan du coach rédigé par IA (API Gemini)
# ---------------------------------------------------------------------------

DELAI_ENTRE_DEUX_BILANS = timedelta(seconds=30)   # évite de vider le quota de l'API par double-clic


@lecture_entraineurs_required
@require_POST
def generer_bilan_ia(request, pk):
    """Envoie les statistiques du coach à l'IA et enregistre le bilan obtenu."""
    coach = get_object_or_404(Entraineur.objects.select_related("equipe"), pk=pk)
    if not _peut_voir_ce_coach(request.user, coach):
        messages.error(request, "Vous ne pouvez pas générer le bilan de cet entraîneur.")
        return redirect("entraineur:liste")

    retour = reverse("entraineur:detail", args=[coach.pk]) + "#bilan-ia"

    dernier = coach.bilans_ia.first()
    if dernier and timezone.now() - dernier.cree_le < DELAI_ENTRE_DEUX_BILANS:
        messages.info(request, "Un bilan vient d'être généré. Patientez quelques secondes avant d'en demander un autre.")
        return redirect(retour)

    perf = calculer_performance_entraineur(coach)
    evaluation = calculer_score_et_rang(perf)
    evolution = calculer_evolution_entraineur(coach)
    contenu, source, erreur = generer_bilan(coach, perf, evaluation, evolution)

    BilanIA.objects.create(
        entraineur=coach,
        contenu=contenu,
        source=source,
        score_au_moment=evaluation["score"],
        cree_par=request.user,
    )
    if source == BilanIA.Source.GEMINI:
        messages.success(request, "Bilan IA généré avec succès.")
    else:
        messages.warning(request, f"IA indisponible ({erreur}) : bilan calculé automatiquement à la place.")
    return redirect(retour)


@login_required
def creer(request):
    """Création conjointe compte/profil (Président, Admin, ou Coach Principal pour ses adjoints)."""
    principal = _est_coach_principal(request.user)
    est_direction = peut_gerer_entraineurs(request.user)
    if not (est_direction or principal):
        messages.error(request, "Seuls le président, l'administrateur ou un coach principal peuvent ajouter un membre du staff.")
        return redirect("entraineur:liste")

    if request.method == "POST":
        form = EntraineurForm(request.POST, request.FILES)
        if not est_direction:
            form.fields.pop("equipe", None)
            form.fields.pop("staff_de", None)
            form.fields["type"].choices = [
                c for c in Entraineur.TypeEntraineur.choices if c[0] != Entraineur.TypeEntraineur.PRINCIPAL
            ]
        if form.is_valid():
            coach = form.save(commit=False)
            if not est_direction:
                coach.equipe = None
                # Un coach principal qui ajoute un profil le rattache à son staff
                coach.staff_de = principal
            coach.save()
            messages.success(
                request,
                f"L'entraîneur {coach.prenom} {coach.nom} a été créé avec succès."
            )
            return redirect("entraineur:detail", pk=coach.pk)
        else:
            messages.error(request, "Veuillez vérifier les informations saisies.")
    else:
        # Formulaire pré-rempli depuis une recommandation (?type=…&specialite=…&fonction=…)
        initial = {}
        for champ, choix in (
            ("type", Entraineur.TypeEntraineur),
            ("specialite", Entraineur.Specialite),
            ("fonction", Entraineur.Fonction),
        ):
            valeur = request.GET.get(champ, "")
            if valeur in choix.values and not (champ == "type" and valeur == "PRINCIPAL" and not est_direction):
                initial[champ] = valeur
        form = EntraineurForm(initial=initial)
        if not est_direction:
            form.fields.pop("equipe", None)
            form.fields.pop("staff_de", None)
            form.fields["type"].choices = [
                c for c in Entraineur.TypeEntraineur.choices if c[0] != Entraineur.TypeEntraineur.PRINCIPAL
            ]

    context = {
        "form": form,
        "mode": "creer",
        "prerempli": request.method == "GET" and bool(request.GET.get("type") or request.GET.get("specialite")),
        "rattachement_auto": principal if not est_direction else None,
    }
    return render(request, "entraineurApp/formulaire.html", context)


@login_required
def editer(request, pk):
    """
    Mise à jour d'un entraîneur.
    Autorisé au Président, à l'Admin, ou à l'entraîneur lui-même pour son propre profil.
    """
    coach = get_object_or_404(Entraineur, pk=pk)

    if not (_peut_gerer_cet_adjoint(request.user, coach) or request.user.pk == coach.pk):
        messages.error(request, "Vous n'avez pas l'autorisation de modifier ce profil.")
        return redirect("entraineur:liste")

    if request.method == "POST":
        form = EntraineurForm(request.POST, request.FILES, instance=coach)
        if not peut_gerer_entraineurs(request.user):
            # L'affectation d'équipe et le rattachement sont réservés à l'Admin et au Président
            form.fields.pop("equipe", None)
            form.fields.pop("staff_de", None)
        if form.is_valid():
            coach = form.save()
            messages.success(
                request,
                f"Le profil de {coach.prenom} {coach.nom} a été mis à jour."
            )
            return redirect("entraineur:detail", pk=coach.pk)
        else:
            messages.error(request, "Veuillez corriger les erreurs du formulaire.")
    else:
        form = EntraineurForm(instance=coach)
        if not peut_gerer_entraineurs(request.user):
            form.fields.pop("equipe", None)
            form.fields.pop("staff_de", None)

    context = {
        "form": form,
        "mode": "editer",
        "entraineur": coach,
    }
    return render(request, "entraineurApp/formulaire.html", context)


@login_required
@require_http_methods(["POST"])
def affecter_equipe(request, pk):
    """
    Affectation rapide d'un entraîneur à une équipe (Admin / Président uniquement).
    Une équipe n'a qu'un entraîneur : si elle en avait déjà un, il est libéré.
    """
    coach = get_object_or_404(Entraineur.objects.select_related("equipe"), pk=pk)
    if not peut_gerer_entraineurs(request.user):
        messages.error(request, "Seuls l'administrateur et le président peuvent affecter un entraîneur à une équipe.")
        return redirect("entraineur:detail", pk=coach.pk)

    form = AffectationEquipeForm(request.POST, coach=coach)
    if not form.is_valid():
        messages.error(request, "Équipe invalide.")
        return redirect("entraineur:detail", pk=coach.pk)

    equipe = form.cleaned_data["equipe"]
    if equipe is not None and coach.equipe_id == equipe.pk:
        messages.info(request, f"{coach.prenom} {coach.nom} est déjà affecté à {equipe.nom}.")
        return redirect("entraineur:detail", pk=coach.pk)

    ancien = None
    with transaction.atomic():
        if equipe is not None:
            ancien = Entraineur.objects.filter(equipe=equipe).exclude(pk=coach.pk).first()
            if ancien is not None:
                ancien.equipe = None
                ancien.save(update_fields=["equipe"])
        coach.equipe = equipe
        coach.save(update_fields=["equipe"])

    if equipe is None:
        messages.success(request, f"{coach.prenom} {coach.nom} n'est plus affecté à aucune équipe.")
    elif ancien is not None:
        messages.success(
            request,
            f"{coach.prenom} {coach.nom} est maintenant l'entraîneur de {equipe.nom} "
            f"({ancien.prenom} {ancien.nom} a été libéré).",
        )
    else:
        messages.success(request, f"{coach.prenom} {coach.nom} est maintenant l'entraîneur de {equipe.nom}.")
    return redirect("entraineur:detail", pk=coach.pk)


def _retour(request, defaut):
    """Revient à la page d'origine (liste, dashboard…) si elle est sur le même site."""
    from django.utils.http import url_has_allowed_host_and_scheme

    suivant = request.POST.get("next", "")
    if suivant and url_has_allowed_host_and_scheme(suivant, allowed_hosts={request.get_host()}):
        return redirect(suivant)
    return redirect(defaut)


@login_required
@require_http_methods(["POST"])
def recruter(request, pk):
    """Un entraîneur principal recrute un profil libre (sans club) dans son staff."""
    candidat = get_object_or_404(Entraineur, pk=pk)
    principal = _est_coach_principal(request.user)
    if principal is None:
        messages.error(request, "Seul un entraîneur principal peut recruter un membre dans son staff.")
        return redirect("entraineur:detail", pk=candidat.pk)
    if not candidat.est_libre or candidat.pk == principal.pk:
        messages.error(request, f"{candidat.prenom} {candidat.nom} n'est plus disponible.")
        return _retour(request, "entraineur:liste")
    candidat.staff_de = principal
    candidat.save(update_fields=["staff_de"])
    messages.success(
        request,
        f"{candidat.prenom} {candidat.nom} ({candidat.get_type_display() or 'Staff'}) a rejoint votre staff.",
    )
    return _retour(request, reverse("entraineur:detail", args=[candidat.pk]))


@login_required
@require_http_methods(["POST"])
def retirer_du_staff(request, pk):
    """Libère un membre du staff (coach principal concerné, Admin ou Président)."""
    membre = get_object_or_404(Entraineur, pk=pk)
    if not membre.staff_de_id or not (
        peut_gerer_entraineurs(request.user) or membre.staff_de_id == request.user.pk
    ):
        messages.error(request, "Vous ne pouvez pas modifier le staff de cet entraîneur.")
        return redirect("entraineur:detail", pk=membre.pk)
    membre.staff_de = None
    membre.save(update_fields=["staff_de"])
    messages.success(request, f"{membre.prenom} {membre.nom} ne fait plus partie du staff : son profil est de nouveau libre.")
    return redirect("entraineur:detail", pk=membre.pk)


@login_required
@require_http_methods(["GET", "POST"])
def supprimer_entraineur(request, pk):
    """
    Suppression d'un entraîneur (Président, Admin, ou Coach Principal pour ses adjoints).
    Sécurité : interdiction de supprimer son propre compte.
    """
    coach = get_object_or_404(Entraineur, pk=pk)
    if not _peut_gerer_cet_adjoint(request.user, coach):
        messages.error(request, "Vous n'avez pas l'autorisation de supprimer ce profil.")
        return redirect("entraineur:liste")

    if request.user.pk == coach.pk:
        messages.error(
            request,
            "Sécurité : vous ne pouvez pas supprimer votre propre compte."
        )
        return redirect("entraineur:liste")

    if request.method == "POST":
        nom_complet = f"{coach.prenom} {coach.nom}"
        coach.delete()
        messages.success(
            request,
            f"L'entraîneur {nom_complet} et son compte ont été supprimés avec succès."
        )
        return redirect("entraineur:liste")

    context = {
        "entraineur": coach,
    }
    return render(request, "entraineurApp/confirmer_suppression.html", context)


@lecture_entraineurs_required
def apercu_rappel_seance(request, pk):
    """Aperçu dans le navigateur de l'e-mail de rappel d'une séance du planning (envoyé 1 h avant)."""
    from types import SimpleNamespace

    from django.http import HttpResponse
    from training.models import Seance

    from .notifications import construire_email, joueurs_de_la_seance

    from utilisateurApp.roles import seances_visibles

    seance = get_object_or_404(seances_visibles(request.user, Seance.objects.all()), pk=pk)
    if not seance.heure_debut:
        messages.error(request, "Cette séance n'a pas d'heure de début : aucun rappel ne sera envoyé.")
        return redirect("comptes:dashboard")
    joueur = joueurs_de_la_seance(seance).first() or SimpleNamespace(
        prenom="Joueur", nom="Exemple", email="", equipe=None, statut="DISPONIBLE",
        get_statut_display=lambda: "Disponible",
    )
    _sujet, html, _texte = construire_email(seance, joueur)
    return HttpResponse(html)


# ---------------------------------------------------------------------------
# Comparateur de 2 entraîneurs (tableau + analyse IA)
# ---------------------------------------------------------------------------

def _coachs_comparables(user):
    """Direction : tous les entraîneurs. Entraîneur : ceux qu'il a le droit de consulter."""
    qs = Entraineur.objects.select_related("equipe").order_by("nom", "prenom")
    if peut_gerer_entraineurs(user):
        return qs
    coach_connecte = Entraineur.objects.filter(pk=user.pk).first()
    return adjoints_et_equipe_visibles(coach_connecte, qs)


def _stats(coach):
    perf = calculer_performance_entraineur(coach)
    return perf, calculer_score_et_rang(perf), calculer_evolution_entraineur(coach)


def _paire_choisie(params, coachs):
    """Les 2 coachs choisis (a, b), rangés par identifiant croissant ; (None, None) si choix invalide."""
    try:
        ids = {int(params.get("a", "")), int(params.get("b", ""))}
    except ValueError:
        return None, None
    if len(ids) != 2:
        return None, None
    paire = sorted(coachs.filter(pk__in=ids), key=lambda c: c.pk)
    return (paire[0], paire[1]) if len(paire) == 2 else (None, None)


@lecture_entraineurs_required
@require_http_methods(["GET", "POST"])
def comparer(request):
    """Choix de 2 coachs, tableau critère par critère et analyse rédigée par l'IA."""
    coachs = _coachs_comparables(request.user)
    params = request.POST if request.method == "POST" else request.GET
    coach_a, coach_b = _paire_choisie(params, coachs)

    if request.method == "POST":
        if coach_a is None:
            messages.error(request, "Choisissez deux entraîneurs différents.")
            return redirect("entraineur:comparer")
        retour = f"{reverse('entraineur:comparer')}?a={coach_a.pk}&b={coach_b.pk}#avis-ia"
        derniere = ComparaisonIA.objects.filter(coach_a=coach_a, coach_b=coach_b).first()
        if derniere and timezone.now() - derniere.cree_le < DELAI_ENTRE_DEUX_BILANS:
            messages.info(request, "Une analyse vient d'être générée. Patientez quelques secondes.")
            return redirect(retour)

        stats_a, stats_b = _stats(coach_a), _stats(coach_b)
        tableau = tableau_comparatif(stats_a, stats_b)
        analyse, source, erreur = generer_comparaison(coach_a, stats_a, coach_b, stats_b, tableau)
        ComparaisonIA.objects.create(
            coach_a=coach_a, coach_b=coach_b, contenu=analyse, source=source, cree_par=request.user,
        )
        if source == "gemini":
            messages.success(request, "Analyse IA générée avec succès.")
        else:
            messages.warning(request, f"IA indisponible ({erreur}) : analyse calculée automatiquement à la place.")
        return redirect(retour)

    if params.get("a") and params.get("b") and coach_a is None:
        messages.error(request, "Choisissez deux entraîneurs différents parmi ceux que vous pouvez consulter.")

    context = {
        "coachs": coachs,
        "coach_a": coach_a,
        "coach_b": coach_b,
        "choix_a": params.get("a", ""),
        "choix_b": params.get("b", ""),
        "ia_configuree": ia_configuree(),
    }
    if coach_a:
        stats_a, stats_b = _stats(coach_a), _stats(coach_b)
        comparaison = ComparaisonIA.objects.filter(coach_a=coach_a, coach_b=coach_b).select_related("cree_par").first()
        context.update({
            "eval_a": stats_a[1],
            "eval_b": stats_b[1],
            "tableau": tableau_comparatif(stats_a, stats_b),
            "comparaison": comparaison,
            "analyse": remettre_les_noms(
                comparaison.contenu, f"{coach_a.prenom} {coach_a.nom}", f"{coach_b.prenom} {coach_b.nom}"
            ) if comparaison else None,
            "nb_comparaisons": ComparaisonIA.objects.filter(coach_a=coach_a, coach_b=coach_b).count(),
        })
    return render(request, "entraineurApp/comparer.html", context)
