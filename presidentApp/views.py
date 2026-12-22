"""Module Présidents : CRUD réservé à l'administrateur.
Recherche simplifiée par nom/prénom, statistiques réelles, calcul automatique de la durée de présidence.
"""
from collections import Counter
from datetime import date
from urllib.parse import urlencode

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from equipeApp.acces import admin_requis
from equipeApp.models import Equipe
from equipeApp.outils import (
    NATIONALITES_SUGGESTIONS,
    normalize_text,
    prochain_id_modele,
)
from utilisateurApp.models import Utilisateur

from .exports import (
    exporter_president_detail_csv,
    exporter_president_detail_excel,
    exporter_president_detail_pdf,
    exporter_presidents_csv,
    exporter_presidents_excel,
    exporter_presidents_pdf,
)
from .forms import PresidentForm
from .ml import executer_classement_presidents
from .models import President

PAR_PAGE = 12


def _est_ajax(request):
    return request.headers.get("x-requested-with") == "XMLHttpRequest"


def _filtrer_presidents(request):
    q = request.GET.get("q", "").strip()
    equipe_id = request.GET.get("equipe", "").strip()

    presidents = (
        President.objects
        .annotate(nb_equipes=Count("equipes", distinct=True))
        .prefetch_related("equipes")
    )
    if q:
        for mot in normalize_text(q).split():
            presidents = presidents.filter(nom_recherche__icontains=mot)

    if equipe_id == "sans":
        presidents = presidents.filter(equipes__isnull=True)
    elif equipe_id:
        if equipe_id.isdigit():
            presidents = presidents.filter(
                pk__in=Equipe.objects.filter(pk=int(equipe_id), president__isnull=False).values("president_id")
            )
        else:
            presidents = presidents.none()

    presidents = presidents.order_by("nom", "prenom")

    equipe_nom_filtre = ""
    if equipe_id == "sans":
        equipe_nom_filtre = "Sans équipe"
    elif equipe_id.isdigit():
        eq_obj = Equipe.objects.filter(pk=int(equipe_id)).only("nom").first()
        equipe_nom_filtre = eq_obj.nom if eq_obj else ""

    return presidents, q, equipe_id, equipe_nom_filtre


def _stats_hero_presidents():
    """Calcule les indicateurs visuels du hero /presidents/ (expérience, nationalités, gouvernance)."""
    presidents_all = list(President.objects.annotate(nb_eq=Count("equipes", distinct=True)))
    total_pres = len(presidents_all)
    actifs = sum(1 for p in presidents_all if p.is_active)
    taux_actifs = round((actifs / total_pres) * 100) if total_pres > 0 else 0

    avec_equipe = sum(1 for p in presidents_all if p.nb_eq > 0)
    sans_equipe = total_pres - avec_equipe
    multi_equipes = sum(1 for p in presidents_all if p.nb_eq >= 2)
    taux_affectation = round((avec_equipe / total_pres) * 100) if total_pres > 0 else 0
    needle_deg = -90.0 + (taux_affectation / 100.0) * 180.0

    total_equipes = Equipe.objects.count()
    equipes_couvertes = Equipe.objects.filter(president__isnull=False).count()

    ages = [p.age for p in presidents_all if p.age is not None]
    moy_age = round(sum(ages) / len(ages)) if ages else 0

    today = date.today()
    exp_counts = {"lt2": 0, "2to5": 0, "gt5": 0}
    nat_counter = Counter()
    for p in presidents_all:
        if p.nationalite:
            nat_counter[p.nationalite] += 1
        if p.date_debut_presidence and p.date_debut_presidence <= today:
            mois = (today.year - p.date_debut_presidence.year) * 12 + (today.month - p.date_debut_presidence.month)
            if mois < 24:
                exp_counts["lt2"] += 1
            elif mois < 60:
                exp_counts["2to5"] += 1
            else:
                exp_counts["gt5"] += 1
        else:
            exp_counts["lt2"] += 1

    exp_stats = [
        {
            "label": "5+ ans",
            "css": "pro",
            "count": exp_counts["gt5"],
            "pct": round((exp_counts["gt5"] / total_pres) * 100) if total_pres > 0 else 0,
        },
        {
            "label": "2–5 ans",
            "css": "semipro",
            "count": exp_counts["2to5"],
            "pct": round((exp_counts["2to5"] / total_pres) * 100) if total_pres > 0 else 0,
        },
        {
            "label": "< 2 ans",
            "css": "amateur",
            "count": exp_counts["lt2"],
            "pct": round((exp_counts["lt2"] / total_pres) * 100) if total_pres > 0 else 0,
        },
    ]

    nat_stats = [
        {
            "nom": nom,
            "count": cnt,
            "pct": round((cnt / total_pres) * 100) if total_pres > 0 else 0,
        }
        for nom, cnt in nat_counter.most_common(3)
    ]

    return {
        "total": total_pres,
        "actifs": actifs,
        "taux_actifs": taux_actifs,
        "avec_equipe": avec_equipe,
        "sans_equipe": sans_equipe,
        "multi_equipes": multi_equipes,
        "taux_affectation": taux_affectation,
        "needle_deg": f"{needle_deg:.1f}",
        "total_equipes": total_equipes,
        "equipes_couvertes": equipes_couvertes,
        "moy_age": moy_age,
        "exp_stats": exp_stats,
        "nationalites_count": len(nat_counter),
        "nat_stats": nat_stats,
    }


def _contexte_liste(request):
    presidents, q, equipe_id, equipe_nom_filtre = _filtrer_presidents(request)

    page = Paginator(presidents, PAR_PAGE).get_page(request.GET.get("page", 1))
    params = {}
    if q:
        params["q"] = q
    if equipe_id:
        params["equipe"] = equipe_id
    qs = urlencode(params)

    return {
        "page": page,
        "total": page.paginator.count,
        "q": q,
        "equipe_selectionnee": equipe_id,
        "equipe_nom_filtre": equipe_nom_filtre,
        "equipes_filtre": Equipe.objects.order_by("nom"),
        "qs": qs,
        "filtre_actif": bool(q or equipe_id),
        "stats": _stats_hero_presidents(),
    }


@admin_requis
def liste(request):
    """Liste des présidents : recherche simple par nom ou prénom, sans filtres superflus."""
    contexte = _contexte_liste(request)
    if _est_ajax(request):
        return render(request, "presidentApp/_grille.html", contexte)

    return render(request, "presidentApp/liste.html", contexte)


@admin_requis
def exporter_liste_excel(request):
    """Exporte en Excel (.xlsx) la liste des présidents selon la recherche et les filtres actifs."""
    presidents, q, _eq_id, equipe_nom = _filtrer_presidents(request)
    return exporter_presidents_excel(list(presidents), q=q, equipe_nom=equipe_nom)


@admin_requis
def exporter_liste_csv(request):
    """Exporte en CSV la liste des présidents selon la recherche et les filtres actifs."""
    presidents, q, _eq_id, equipe_nom = _filtrer_presidents(request)
    return exporter_presidents_csv(list(presidents), q=q, equipe_nom=equipe_nom)


@admin_requis
def exporter_liste_pdf(request):
    """Exporte en PDF la liste des présidents selon la recherche et les filtres actifs."""
    presidents, q, _eq_id, equipe_nom = _filtrer_presidents(request)
    return exporter_presidents_pdf(list(presidents), q=q, equipe_nom=equipe_nom)


@admin_requis
def meilleur_president_api(request):
    """API JSON : modèle supervisé Ridge (StandardScaler + LeaveOneOut MAE) pour désigner le Meilleur Président."""
    return JsonResponse(executer_classement_presidents())


@admin_requis
def detail(request, pk):
    """Fiche détaillée du président :
    Cadre 1 : Informations personnelles complètes (e-mail, téléphone, date début présidence et durée calculée).
    Cadre 2 : Équipes associées (logo, nom, nombre de joueurs).
    """
    president = get_object_or_404(President, pk=pk)
    equipes = president.equipes.annotate(nb_joueurs=Count("joueurs", distinct=True)).order_by("nom")

    retour = (request.GET.get("retour") or "").strip()
    if retour and url_has_allowed_host_and_scheme(
        retour, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        retour_url = retour
        if "/equipes/creer/" in retour:
            retour_label = "Retour à l'ajout d'équipe"
        elif "/equipes/" in retour and "/modifier/" in retour:
            retour_label = "Retour à la modification d'équipe"
        elif "/equipes/" in retour:
            retour_label = "Retour à la fiche équipe"
        else:
            retour_label = "Retour"
    else:
        retour_url = reverse("presidents:liste")
        retour_label = "Retour aux présidents"

    return render(request, "presidentApp/detail.html", {
        "president": president,
        "equipes": equipes,
        "duree_presidence": president.duree_presidence,
        "retour_url": retour_url,
        "retour_label": retour_label,
    })


@admin_requis
def exporter_detail_excel(request, pk):
    """Exporte en Excel (.xlsx) la fiche détaillée du président."""
    president = get_object_or_404(President, pk=pk)
    equipes = list(president.equipes.annotate(nb_joueurs=Count("joueurs", distinct=True)).order_by("nom"))
    return exporter_president_detail_excel(president, equipes)


@admin_requis
def exporter_detail_csv(request, pk):
    """Exporte en CSV la fiche détaillée du président."""
    president = get_object_or_404(President, pk=pk)
    equipes = list(president.equipes.annotate(nb_joueurs=Count("joueurs", distinct=True)).order_by("nom"))
    return exporter_president_detail_csv(president, equipes)


@admin_requis
def exporter_detail_pdf(request, pk):
    """Exporte en PDF la fiche détaillée du président."""
    president = get_object_or_404(President, pk=pk)
    equipes = list(president.equipes.annotate(nb_joueurs=Count("joueurs", distinct=True)).order_by("nom"))
    return exporter_president_detail_pdf(president, equipes)


@admin_requis
def creer(request):
    """Création conjointe du compte utilisateur et du profil président."""
    prochain_id = prochain_id_modele(Utilisateur)
    form = PresidentForm(request.POST or None, request.FILES or None)

    retour = (request.POST.get("retour") or request.GET.get("retour") or "").strip()
    if retour and url_has_allowed_host_and_scheme(
        retour, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        retour_url = retour
        if "/equipes/creer/" in retour:
            retour_label = "Retour à l'ajout d'équipe"
        elif "/equipes/" in retour and "/modifier/" in retour:
            retour_label = "Retour à la modification d'équipe"
        else:
            retour_label = "Retour"
    else:
        retour = ""
        retour_url = reverse("presidents:liste")
        retour_label = "Retour aux présidents"

    if request.method == "POST":
        if form.is_valid():
            president = form.save()
            messages.success(request, f"Le président {president.nom_complet} (ID #{president.pk}) a été créé avec succès.")
            detail_url = reverse("presidents:detail", kwargs={"pk": president.pk})
            if retour:
                return redirect(f"{detail_url}?{urlencode({'retour': retour})}")
            return redirect(detail_url)
        messages.error(request, "Veuillez corriger les erreurs indiquées dans le formulaire.")

    return render(request, "presidentApp/formulaire.html", {
        "form": form,
        "mode": "creer",
        "prochain_id": prochain_id,
        "id_president": prochain_id,
        "nationalites": NATIONALITES_SUGGESTIONS,
        "retour_url": retour_url,
        "retour_label": retour_label,
        "retour_param": retour,
    })


@admin_requis
def modifier(request, pk):
    """Modification d'un président existant (mêmes règles et disposition)."""
    president = get_object_or_404(President, pk=pk)
    form = PresidentForm(request.POST or None, request.FILES or None, instance=president)

    if request.method == "POST":
        if form.is_valid():
            president = form.save()
            messages.success(request, f"Le président {president.nom_complet} a été modifié avec succès.")
            return redirect("presidents:detail", pk=president.pk)
        messages.error(request, "Veuillez corriger les erreurs indiquées dans le formulaire.")

    return render(request, "presidentApp/formulaire.html", {
        "form": form,
        "mode": "editer",
        "president": president,
        "id_president": president.pk,
        "prochain_id": president.pk,
        "nationalites": NATIONALITES_SUGGESTIONS,
    })


@admin_requis
def supprimer(request, pk):
    president = get_object_or_404(President, pk=pk)
    equipes = list(president.equipes.order_by("nom"))

    if request.user.pk == president.pk:
        messages.error(request, "Sécurité : vous ne pouvez pas supprimer votre propre compte.")
        return redirect("presidents:detail", pk=pk)

    if request.method == "POST":
        nom = president.nom_complet
        # Equipe.president a on_delete=SET_NULL : les équipes restent sans président
        president.delete()
        messages.success(request, f"Le président {nom} a été supprimé avec succès.")
        return redirect("presidents:liste")

    contexte = _contexte_liste(request)
    contexte["president"] = president
    contexte["equipes"] = equipes
    return render(request, "presidentApp/confirmer_suppression.html", contexte)
