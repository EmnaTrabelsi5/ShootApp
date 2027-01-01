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
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from competitionApp.models import Match
from joueurApp.models import Joueur
from utilisateurApp.roles import est_admin, est_president

from .acces import admin_ou_president_requis, admin_requis, equipes_de, peut_consulter, peut_modifier
from .chatbot import appliquer_action_chat, appliquer_lot_chat, traiter_message_chat
from .forms import EquipeForm, NIVEAUX
from .ia import alertes_pour_president, executer_analyse_equipes
from .models import Equipe
from .outils import normalize_text, PAYS_LISTE, PAYS_VILLES_MONDE, prochain_id_modele
from presidentApp.models import President

PAR_PAGE = 12


def _est_ajax(request):
    return request.headers.get("x-requested-with") == "XMLHttpRequest"


def _stats_hero_equipes():
    """Calcule les statistiques du hero /equipes/ (Équipes/Niveaux, Pays/Villes et jauge à aiguille Effectif & Santé)."""
    total_eq = Equipe.objects.count()
    pays_count = Equipe.objects.exclude(pays="").values("pays").distinct().count()
    villes_count = Equipe.objects.exclude(ville="").values("ville").distinct().count()

    niveaux_meta = [
        ("Pro", "pro"),
        ("Semi-pro", "semipro"),
        ("Amateur", "amateur"),
    ]
    niveaux_stats = []
    for label, css in niveaux_meta:
        nb = Equipe.objects.filter(niveau__iexact=label).count()
        pct = round((nb / total_eq) * 100) if total_eq > 0 else 0
        niveaux_stats.append({"label": label, "css": css, "count": nb, "pct": pct})

    pays_rows = (
        Equipe.objects.exclude(pays="")
        .values("pays")
        .annotate(nb=Count("id"))
        .order_by("-nb", "pays")[:3]
    )
    pays_stats = [
        {
            "nom": row["pays"],
            "count": row["nb"],
            "pct": round((row["nb"] / total_eq) * 100) if total_eq > 0 else 0,
        }
        for row in pays_rows
    ]

    affectes = Joueur.objects.filter(equipe__isnull=False)
    nb_joueurs = affectes.count()
    nb_libres = Joueur.objects.filter(equipe__isnull=True).count()
    nb_dispo = affectes.filter(statut=Joueur.Statut.DISPONIBLE).count()
    nb_blesses = affectes.filter(statut=Joueur.Statut.BLESSE).count()
    nb_dispenses = affectes.filter(statut=Joueur.Statut.DISPENSE).count()

    taux_dispo = round((nb_dispo / nb_joueurs) * 100) if nb_joueurs > 0 else 0
    needle_deg = -90.0 + (taux_dispo / 100.0) * 180.0

    return {
        "total": total_eq,
        "pays": pays_count,
        "villes": villes_count,
        "niveaux": niveaux_stats,
        "pays_stats": pays_stats,
        "joueurs": nb_joueurs,
        "joueurs_libres": nb_libres,
        "joueurs_dispo": nb_dispo,
        "joueurs_blesses": nb_blesses,
        "joueurs_dispenses": nb_dispenses,
        "taux_dispo": taux_dispo,
        "needle_deg": f"{needle_deg:.1f}",
    }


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
        "stats": _stats_hero_equipes(),
        "equipes_chat": list(Equipe.objects.order_by("nom").values("id", "nom")) if is_admin else [],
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
    is_admin = est_admin(request.user)
    resultat = executer_analyse_equipes(est_admin=is_admin, user=request.user)
    if not is_admin:
        if request.GET.get("mode") == "liste":
            resultat["alertes"] = []
            resultat["stats_alertes"] = {"critiques": 0, "moyennes": 0, "total": 0}
        else:
            eq_id_raw = (request.GET.get("equipe_id") or "").strip()
            if eq_id_raw.isdigit():
                eq_id = int(eq_id_raw)
                alertes = [a for a in resultat.get("alertes", []) if a.get("equipe_id") == eq_id]
                resultat["alertes"] = alertes
                resultat["stats_alertes"] = {
                    "critiques": sum(1 for a in alertes if a.get("priorite") == "CRITIQUE"),
                    "moyennes": sum(1 for a in alertes if a.get("priorite") == "MOYENNE"),
                    "total": len(alertes),
                }
    return JsonResponse(resultat)


@admin_requis
@require_POST
def chat_ia(request):
    """Chatbot IA local (Admin uniquement) : répond uniquement sur question ou bouton rapide."""
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "error": "Requête JSON invalide."}, status=400)

    equipe_id_raw = payload.get("equipe_id")
    equipe_id = None
    if equipe_id_raw not in (None, "", "null"):
        try:
            equipe_id = int(equipe_id_raw)
        except (TypeError, ValueError):
            return JsonResponse({"ok": False, "error": "Identifiant d'équipe invalide."}, status=400)

    exclude_ids = payload.get("exclude_ids") or []
    if not isinstance(exclude_ids, list):
        exclude_ids = []

    res = traiter_message_chat(
        equipe_id=equipe_id,
        alerte_id=(payload.get("alerte_id") or "").strip() or None,
        intent=(payload.get("intent") or "").strip() or None,
        message=str(payload.get("message") or ""),
        exclude_ids=[str(x) for x in exclude_ids[:50]],
    )
    res["ok"] = True
    return JsonResponse(res)


@admin_requis
@require_POST
def chat_ia_appliquer(request):
    """Applique une ou plusieurs recommandations confirmées par l'Admin et renvoie le nouveau score et les alertes."""
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "error": "Requête JSON invalide."}, status=400)

    try:
        equipe_id = int(payload.get("equipe_id"))
    except (TypeError, ValueError):
        return JsonResponse({"ok": False, "error": "Paramètre équipe invalide."}, status=400)

    alerte_id = (str(payload.get("alerte_id") or "").strip()) or None
    lot_raw = payload.get("actions")
    if isinstance(lot_raw, list):
        actions_valides = []
        for item in lot_raw[:15]:
            if not isinstance(item, dict):
                return JsonResponse({"ok": False, "error": "Format d'action invalide."}, status=400)
            try:
                tid = int(item.get("target_id"))
            except (TypeError, ValueError):
                return JsonResponse({"ok": False, "error": "Identifiant cible invalide."}, status=400)
            actions_valides.append({
                "action_type": str(item.get("action_type") or "").strip(),
                "target_id": tid,
            })
        data, status = appliquer_lot_chat(
            equipe_id=equipe_id,
            actions_list=actions_valides,
            alerte_id=alerte_id,
        )
        return JsonResponse(data, status=status)

    try:
        target_id = int(payload.get("target_id"))
    except (TypeError, ValueError):
        return JsonResponse({"ok": False, "error": "Paramètres équipe ou cible invalides."}, status=400)

    action_type = str(payload.get("action_type") or "").strip()
    data, status = appliquer_action_chat(
        equipe_id=equipe_id,
        action_type=action_type,
        target_id=target_id,
        alerte_id=alerte_id,
    )
    return JsonResponse(data, status=status)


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


@login_required
def modifier(request, pk):
    """Modification d'une équipe : Admin (toutes) ou Président (uniquement la/les sienne(s))."""
    equipe = get_object_or_404(
        Equipe.objects.select_related("president", "entraineur").prefetch_related("staff", "scouts", "joueurs"),
        pk=pk,
    )
    if not peut_modifier(request.user, equipe):
        if est_president(request.user):
            messages.error(request, "Vous ne pouvez modifier que votre propre équipe.")
        else:
            messages.error(request, "Cette action est réservée à l'administrateur.")
        return redirect("equipes:mon_equipe")

    is_admin = est_admin(request.user)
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
    if not is_admin:
        form.fields["president"].queryset = President.objects.filter(pk=request.user.pk)
        form.fields["president"].empty_label = None

    retour = (request.POST.get("retour") or request.GET.get("retour") or "").strip()
    alerte_id = (request.POST.get("alerte_id") or request.GET.get("alerte_id") or "").strip()
    if (
        retour
        and url_has_allowed_host_and_scheme(
            retour, allowed_hosts={request.get_host()}, require_https=request.is_secure()
        )
        and (is_admin or "/presidents/" not in retour)
    ):
        retour_url = retour
        if "ia=1" in retour:
            retour_label = "Retour à l'alerte"
        elif "/mon-equipe" in retour:
            retour_label = "Retour à mon équipe"
        else:
            retour_label = "Retour"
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
                messages.success(request, f"L'équipe « {equipe.nom} » a été modifiée avec succès.")
                if retour:
                    sep = "&" if "?" in retour else "?"
                    if "ia=1" in retour and alerte_id:
                        from .ia import alertes_pour_president, executer_analyse_equipes

                        res_ia = executer_analyse_equipes(est_admin=is_admin, user=request.user)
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
    is_pres = est_president(request.user)
    peut_voir_liste = is_admin or is_pres
    peut_modifier_eq = peut_modifier(request.user, equipe)
    est_mon_equipe_pres = is_pres and equipe.president_id == request.user.pk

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
    alertes_pres = alertes_pour_president(request.user, equipe_id=equipe.pk) if est_mon_equipe_pres else []

    return render(request, "equipeApp/detail.html", {
        "equipe": equipe,
        "entraineur": entraineur,
        "president": equipe.president,
        "staff_membres": equipe.staff.all(),
        "scouts_membres": equipe.scouts.all(),
        "joueurs": joueurs,
        "nb_joueurs": joueurs.count(),
        "peut_gerer": is_admin,
        "peut_modifier_equipe": peut_modifier_eq,
        "est_president": is_pres,
        "est_mon_equipe_pres": est_mon_equipe_pres,
        "alertes_pres": alertes_pres,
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
    is_pres = est_president(request.user)
    alertes_pres = alertes_pour_president(request.user) if (is_pres and equipes) else []
    return render(request, "equipeApp/mes_equipes.html", {
        "equipes": equipes,
        "est_president": is_pres,
        "alertes_pres": alertes_pres,
        "equipes_presidees_ids": ",".join(str(eq.pk) for eq in equipes) if is_pres else "",
    })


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
