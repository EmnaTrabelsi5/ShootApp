"""Module Équipes : CRUD (administrateur), lecture seule + « Mon/Mes équipe(s) » (président),
« Mon équipe » (autres rôles), recherche dynamique par nom + filtre par niveau,
et analyse IA (K-Means + Score /100 + Alertes intelligentes).
"""
import json
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from competitionApp.models import Match
from joueurApp.models import Joueur
from utilisateurApp.roles import est_admin, est_president

from .acces import admin_ou_president_requis, admin_requis, equipes_de, peut_consulter
from .forms import EquipeForm, NIVEAUX
from .ia import executer_analyse_equipes
from .models import Equipe
from .outils import normalize_text, PAYS_LISTE, PAYS_VILLES_MONDE, prochain_id_modele

PAR_PAGE = 12


def _est_ajax(request):
    return request.headers.get("x-requested-with") == "XMLHttpRequest"


def _contexte_liste(request):
    q = request.GET.get("q", "").strip()
    niveau = request.GET.get("niveau", "").strip()

    equipes = (
        Equipe.objects
        .select_related("president", "entraineur")
        .prefetch_related("staff", "scouts", "joueurs")
    )
    if q:
        equipes = equipes.filter(nom_recherche__icontains=normalize_text(q))
    if niveau:
        equipes = equipes.filter(niveau__iexact=niveau)
    equipes = equipes.order_by("nom")

    page = Paginator(equipes, PAR_PAGE).get_page(request.GET.get("page", 1))
    params = {}
    if q:
        params["q"] = q
    if niveau:
        params["niveau"] = niveau
    qs = urlencode(params)

    niveaux_filtre = list(NIVEAUX)
    for niv in Equipe.objects.exclude(niveau="").values_list("niveau", flat=True).distinct():
        if niv not in niveaux_filtre:
            niveaux_filtre.append(niv)

    is_admin = est_admin(request.user)
    is_pres = est_president(request.user)
    nb_equipes_pres = Equipe.objects.filter(president_id=request.user.pk).count() if is_pres else 0
    mon_equipe_label = "Mon équipe" if nb_equipes_pres == 1 else "Mes équipes"

    return {
        "page": page,
        "total": page.paginator.count,
        "q": q,
        "niveau_selectionne": niveau,
        "niveaux_filtre": niveaux_filtre,
        "qs": qs,
        "filtre_actif": bool(q or niveau),
        "peut_gerer": is_admin,
        "est_president": is_pres,
        "peut_analyser": is_admin or is_pres,
        "mon_equipe_label": mon_equipe_label,
        "nb_equipes_pres": nb_equipes_pres,
        "stats": {
            "total": Equipe.objects.count(),
            "pays": Equipe.objects.exclude(pays="").values("pays").distinct().count(),
            "joueurs": Joueur.objects.filter(equipe__isnull=False).count(),
        },
    }


# ─────────────────────────── Consultation : Admin & Président ───────────────────────────
@admin_ou_president_requis
def liste(request):
    """Liste des équipes : recherche dynamique par nom + filtre par niveau."""
    contexte = _contexte_liste(request)
    if _est_ajax(request):
        return render(request, "equipeApp/_grille.html", contexte)

    return render(request, "equipeApp/liste.html", contexte)


@admin_ou_president_requis
def analyse_ia(request):
    """Pipeline IA (K-Means + Score /100 + Classement + Alertes intelligentes) en JSON."""
    resultat = executer_analyse_equipes(est_admin=est_admin(request.user))
    return JsonResponse(resultat)


@admin_requis
def creer(request):
    """Création d'une équipe avec consultation automatique de l'ID prévisionnel."""
    prochain_id = prochain_id_modele(Equipe)
    form = EquipeForm(request.POST or None, request.FILES or None)

    if request.method == "POST":
        if form.is_valid():
            equipe = form.save()
            messages.success(request, f"L'équipe « {equipe.nom} » (ID #{equipe.pk}) a été créée avec succès.")
            return redirect("equipes:detail", pk=equipe.pk)
        messages.error(request, "Veuillez corriger les erreurs indiquées dans le formulaire.")

    return render(request, "equipeApp/formulaire.html", {
        "form": form,
        "mode": "creer",
        "prochain_id": prochain_id,
        "id_equipe": prochain_id,
        "pays_liste": PAYS_LISTE,
        "pays_villes_json": json.dumps(PAYS_VILLES_MONDE),
    })


@admin_requis
def modifier(request, pk):
    """Modification d'une équipe : même disposition, ID visible et mêmes contrôles."""
    equipe = get_object_or_404(
        Equipe.objects.select_related("president", "entraineur").prefetch_related("staff", "scouts", "joueurs"),
        pk=pk,
    )
    etat_avant = (
        equipe.nom,
        equipe.niveau or "",
        equipe.pays or "",
        equipe.ville or "",
        equipe.date_creation,
        (equipe.description or "").strip(),
        equipe.president_id,
        getattr(getattr(equipe, "entraineur", None), "pk", None),
        tuple(sorted(equipe.staff.values_list("pk", flat=True))),
        tuple(sorted(equipe.scouts.values_list("pk", flat=True))),
        tuple(sorted(equipe.joueurs.values_list("pk", flat=True))),
    )
    form = EquipeForm(request.POST or None, request.FILES or None, instance=equipe)

    retour = (request.POST.get("retour") or request.GET.get("retour") or "").strip()
    alerte_id = (request.POST.get("alerte_id") or request.GET.get("alerte_id") or "").strip()
    if retour and url_has_allowed_host_and_scheme(
        retour, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        retour_url = retour
        retour_label = "Retour à l'alerte" if "ia=1" in retour else "Retour"
    else:
        retour = ""
        retour_url = reverse("equipes:detail", kwargs={"pk": equipe.pk})
        retour_label = "Retour à la fiche"

    erreur_aucune_modif = ""
    if request.method == "POST":
        if form.is_valid():
            cd = form.cleaned_data
            a_nouveau_logo = bool(request.FILES.get("logo"))
            supprimer_logo = bool(cd.get("supprimer_logo"))
            etat_apres = (
                cd.get("nom") or "",
                cd.get("niveau") or "",
                cd.get("pays") or "",
                cd.get("ville") or "",
                cd.get("date_creation"),
                (cd.get("description") or "").strip(),
                cd["president"].pk if cd.get("president") else None,
                cd["entraineur"].pk if cd.get("entraineur") else None,
                tuple(sorted(s.pk for s in cd.get("staff", []))),
                tuple(sorted(sc.pk for sc in cd.get("scouts", []))),
                tuple(sorted(j.pk for j in cd.get("joueurs", []))),
            )
            if not a_nouveau_logo and not supprimer_logo and etat_apres == etat_avant:
                erreur_aucune_modif = (
                    "Aucune modification détectée. Veuillez modifier au moins un champ avant d'enregistrer, ou cliquez sur Annuler."
                )
                messages.error(request, erreur_aucune_modif)
            else:
                equipe = form.save()
                if retour:
                    sep = "&" if "?" in retour else "?"
                    if "ia=1" in retour and alerte_id:
                        from .ia import executer_analyse_equipes

                        res_ia = executer_analyse_equipes(est_admin=True)
                        alertes_restantes = {a["id"] for a in res_ia.get("alertes", [])}
                        param = "corrige" if alerte_id not in alertes_restantes else "non_corrige"
                        suffix = urlencode({param: alerte_id})
                    else:
                        suffix = urlencode({"corrige": alerte_id} if alerte_id else {"corrige_eq": equipe.pk})
                    return redirect(f"{retour}{sep}{suffix}")
                return redirect("equipes:detail", pk=equipe.pk)
        else:
            messages.error(request, "Veuillez corriger les erreurs indiquées dans le formulaire.")

    return render(request, "equipeApp/formulaire.html", {
        "form": form,
        "mode": "editer",
        "equipe": equipe,
        "id_equipe": equipe.pk,
        "prochain_id": equipe.pk,
        "pays_liste": PAYS_LISTE,
        "pays_villes_json": json.dumps(PAYS_VILLES_MONDE),
        "retour_url": retour_url,
        "retour_label": retour_label,
        "retour_param": retour,
        "alerte_id": alerte_id,
        "erreur_aucune_modif": erreur_aucune_modif,
    })


@admin_requis
def corriger(request, pk):
    """Route désactivée : le bouton Remplacer a été retiré ; redirige vers l'origine ou la liste."""
    retour = (request.POST.get("retour") or request.GET.get("retour") or "").strip()
    if retour and url_has_allowed_host_and_scheme(
        retour, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return redirect(retour)
    return redirect("equipes:liste")


@admin_requis
def supprimer(request, pk):
    equipe = get_object_or_404(Equipe, pk=pk)
    if request.method == "POST":
        nom = equipe.nom
        with transaction.atomic():
            Match.objects.filter(Q(equipe_domicile=equipe) | Q(equipe_exterieur=equipe)).delete()
            equipe.delete()
        messages.success(request, f"L'équipe « {nom} » et ses matchs associés ont été supprimés avec succès.")
        return redirect("equipes:liste")

    contexte = _contexte_liste(request)
    contexte["equipe"] = equipe
    return render(request, "equipeApp/confirmer_suppression.html", contexte)


# ─────────────────────────── Consultation : tous les rôles ───────────────────────────
@login_required
def detail(request, pk):
    """Fiche détaillée d'une équipe :
    Cadre 1 : Informations générales (nom, niveau, pays, ville, date_création, description).
    Cadre 2 : Composition (président, entraîneur, scout, staff, joueurs, effectif total).
    """
    equipe = get_object_or_404(
        Equipe.objects
        .select_related("president", "entraineur")
        .prefetch_related("staff", "scouts", "joueurs"),
        pk=pk,
    )
    if not peut_consulter(request.user, equipe):
        messages.error(request, "Vous ne pouvez consulter que votre propre équipe.")
        return redirect("equipes:mon_equipe")

    is_admin = est_admin(request.user)
    peut_voir_liste = is_admin or est_president(request.user)

    retour = (request.GET.get("retour") or "").strip()
    depuis_alerte = False
    if (
        retour
        and url_has_allowed_host_and_scheme(
            retour, allowed_hosts={request.get_host()}, require_https=request.is_secure()
        )
        and (is_admin or "/presidents/" not in retour)
    ):
        retour_url = retour
        if "ia=1" in retour or "alerte_id=" in retour:
            retour_label = "Retour à l'alerte"
            depuis_alerte = True
        elif "/presidents/" in retour:
            retour_label = "Retour à la fiche président"
        else:
            retour_label = "Retour"
    else:
        retour_url = reverse("equipes:liste")
        retour_label = "Retour aux équipes"

    entraineur = getattr(equipe, "entraineur", None)
    joueurs = equipe.joueurs.order_by("numero_maillot", "nom")

    return render(request, "equipeApp/detail.html", {
        "equipe": equipe,
        "entraineur": entraineur,
        "president": equipe.president,
        "staff_membres": equipe.staff.all(),
        "scouts_membres": equipe.scouts.all(),
        "joueurs": joueurs,
        "nb_joueurs": joueurs.count(),
        "peut_gerer": is_admin,
        "depuis_alerte": depuis_alerte,
        "peut_voir_liste": peut_voir_liste,
        "retour_url": retour_url,
        "retour_label": retour_label,
    })


@login_required
def mon_equipe(request):
    """« Consulter mon équipe » pour les autres utilisateurs avec toutes les informations requises."""
    if est_admin(request.user):
        return redirect("equipes:liste")
    equipes = list(
        equipes_de(request.user)
        .select_related("president", "entraineur")
        .prefetch_related("staff", "scouts", "joueurs")
    )
    for eq in equipes:
        eq.joueurs_tries = eq.joueurs.order_by("numero_maillot", "nom")
    return render(request, "equipeApp/mes_equipes.html", {"equipes": equipes})


# ─────────────────────────── API Villes selon le Pays ───────────────────────────
@login_required
def api_villes(request):
    """Retourne la liste des villes réelles pour un pays donné."""
    pays = request.GET.get("pays", "").strip()
    if not pays:
        return JsonResponse({"villes": []})
    norm = normalize_text(pays)
    for p, villes in PAYS_VILLES_MONDE.items():
        if normalize_text(p) == norm:
            return JsonResponse({"pays": p, "villes": sorted(villes)})
    return JsonResponse({"villes": []})


def service_worker(request):
    """Service Worker léger pour les notifications navigateur (desktop & téléphone)."""
    js = (
        "self.addEventListener('install', function(){ self.skipWaiting(); });\n"
        "self.addEventListener('activate', function(e){ e.waitUntil(self.clients.claim()); });\n"
        "self.addEventListener('notificationclick', function(event) {\n"
        "  event.notification.close();\n"
        "  var data = event.notification.data || {};\n"
        "  var targetUrl = data.url || '/equipes/';\n"
        "  event.waitUntil(\n"
        "    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function(list) {\n"
        "      for (var i = 0; i < list.length; i++) {\n"
        "        var c = list[i];\n"
        "        if (c.url && c.url.indexOf('/equipes/') !== -1 && 'focus' in c) {\n"
        "          c.postMessage({ type: 'OPEN_ALERTE', data: data });\n"
        "          return c.focus();\n"
        "        }\n"
        "      }\n"
        "      if (self.clients.openWindow) return self.clients.openWindow(targetUrl);\n"
        "    })\n"
        "  );\n"
        "});\n"
    )
    resp = HttpResponse(js, content_type="application/javascript")
    resp["Service-Worker-Allowed"] = "/equipes/"
    return resp
