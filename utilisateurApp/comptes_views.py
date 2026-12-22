"""
Gestion des comptes par l'administrateur : voir, suspendre, supprimer.

Les mots de passe ne sont jamais affichés : la base n'en garde qu'une empreinte illisible.
Un administrateur ne peut ni suspendre ni supprimer son propre compte : il reste donc
toujours au moins un administrateur actif.
"""
from django.contrib import messages
from django.contrib.admin.utils import NestedObjects
from django.core.paginator import Paginator
from django.db import router, transaction
from django.db.models import Count, ProtectedError, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import alertes
from .models import AlerteVisage, Utilisateur
from .permissions import admin_required
from .roles import est_admin

PAR_PAGE = 25


def _refus(admin, compte):
    """Raison pour laquelle l'administrateur ne peut pas toucher à ce compte ("" si c'est permis)."""
    if compte.pk == admin.pk:
        return "Vous ne pouvez ni suspendre ni supprimer votre propre compte."
    if compte.is_superuser and not admin.is_superuser:
        return "Seul un super-administrateur peut modifier ce compte."
    return ""


def _retour(request):
    suivant = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(suivant, allowed_hosts={request.get_host()}):
        return redirect(suivant)
    return redirect("comptes:gestion")


def donnees_liees(compte):
    """Ce que la suppression effacera aussi : [("bilan IA", 3), …]."""
    collecteur = NestedObjects(using=router.db_for_write(Utilisateur))
    collecteur.collect([compte])
    lignes = []
    for modele, objets in collecteur.model_objs.items():
        # Le compte et sa fiche (Joueur, Entraineur…) sont le même objet ; les tables de liaison n'ont pas d'intérêt
        if issubclass(modele, Utilisateur) or modele._meta.auto_created:
            continue
        nom = modele._meta.verbose_name if len(objets) == 1 else modele._meta.verbose_name_plural
        lignes.append((str(nom), len(objets)))
    return sorted(lignes, key=lambda ligne: -ligne[1])


@admin_required
@require_GET
def gestion(request):
    q, role, etat = (request.GET.get(cle, "").strip() for cle in ("q", "role", "etat"))
    comptes = Utilisateur.objects.order_by("nom", "prenom", "pk")
    for mot in q.split():
        filtre = Q(nom__icontains=mot) | Q(prenom__icontains=mot) | Q(email__icontains=mot)
        if mot.lstrip("#").isdigit():
            filtre |= Q(pk=int(mot.lstrip("#")[:12]))
        comptes = comptes.filter(filtre)
    if role in Utilisateur.Role.values:
        comptes = comptes.filter(role=role)
    if etat in ("actif", "suspendu"):
        comptes = comptes.filter(is_active=etat == "actif")

    page = Paginator(comptes, PAR_PAGE).get_page(request.GET.get("page"))
    for compte in page:
        compte.modifiable = not _refus(request.user, compte)
    parametres = request.GET.copy()
    parametres.pop("page", None)
    totaux = dict(Utilisateur.objects.order_by().values_list("role").annotate(Count("pk")))
    return render(request, "utilisateurApp/comptes.html", {
        "page": page,
        "q": q, "role": role, "etat": etat,
        "roles": [(code, libelle, totaux.get(code, 0)) for code, libelle in Utilisateur.Role.choices],
        "total": sum(totaux.values()),
        "suspendus": Utilisateur.objects.filter(is_active=False).count(),
        "parametres": parametres.urlencode(),
        "nb_alertes": AlerteVisage.objects.filter(vue=False).count(),
    })


@admin_required
@require_POST
def changer_etat(request, pk):
    """Suspend ou réactive un compte. Un compte suspendu garde ses données mais ne peut plus se connecter."""
    compte = get_object_or_404(Utilisateur, pk=pk)
    refus = _refus(request.user, compte)
    if refus:
        messages.error(request, refus)
        return _retour(request)
    # L'état voulu est envoyé par le formulaire : un double clic ne l'inverse pas
    compte.is_active = request.POST.get("etat") == "actif"
    compte.save(update_fields=["is_active"])
    messages.success(request, f"Le compte de {compte} est {'réactivé' if compte.is_active else 'suspendu'}.")
    return _retour(request)


@admin_required
@require_http_methods(["GET", "POST"])
def supprimer(request, pk):
    """Page de confirmation (GET), puis suppression définitive (POST)."""
    compte = get_object_or_404(Utilisateur, pk=pk)
    refus = _refus(request.user, compte)
    if refus:
        messages.error(request, refus)
        return redirect("comptes:gestion")
    if request.method == "POST":
        if request.POST.get("confirmation") != "oui":
            messages.error(request, "Cochez la case pour confirmer la suppression.")
            return redirect("comptes:supprimer", pk=compte.pk)
        nom = str(compte)
        try:
            with transaction.atomic():
                compte.delete()
        except ProtectedError:
            messages.error(request, f"{nom} est lié à des données protégées : suspendez plutôt ce compte.")
        else:
            messages.success(request, f"Le compte de {nom} a été supprimé.")
        return redirect("comptes:gestion")
    return render(request, "utilisateurApp/compte_supprimer.html", {"compte": compte, "liees": donnees_liees(compte)})


# ---------- Alertes de la connexion par visage ----------

@admin_required
@require_GET
def liste_alertes(request):
    alertes.supprimer_vieilles_photos()
    lignes = list(AlerteVisage.objects.select_related("utilisateur")[:50])
    for ligne in lignes:
        ligne.nouvelle = not ligne.vue
        ligne.exemple = ligne.navigateur == alertes.EXEMPLE
        ligne.a_photo = bool(ligne.photo) and (alertes.DOSSIER / ligne.photo).exists()
    AlerteVisage.objects.filter(pk__in=[ligne.pk for ligne in lignes], vue=False).update(vue=True)
    return render(request, "utilisateurApp/alertes.html", {
        "alertes": lignes, "jours": alertes.JOURS_PHOTO, "mail_configure": alertes.mail_configure()})


@admin_required
@require_GET
def alerte_photo(request, pk):
    photo = alertes.lire_photo(get_object_or_404(AlerteVisage, pk=pk))
    if photo is None:
        raise Http404
    return HttpResponse(photo, content_type="image/jpeg", headers={"Cache-Control": "no-store"})


@admin_required
@require_POST
def alerte_effacer(request, pk):
    alertes.effacer(get_object_or_404(AlerteVisage, pk=pk))
    messages.success(request, "Alerte effacée.")
    return redirect("comptes:alertes")


@require_GET
def alerte_nouvelle(request):
    """Popup de la dernière alerte non lue. Interrogé toutes les 20 s : réponse vide pour les autres rôles."""
    if not est_admin(request.user):
        return JsonResponse({})
    non_lues = AlerteVisage.objects.filter(vue=False)
    alerte = non_lues.select_related("utilisateur").first()
    if alerte is None:
        return JsonResponse({})
    return JsonResponse({"cle": f"alerte-visage-{alerte.pk}", "html": render_to_string("utilisateurApp/_popup_alerte.html", {
        "a": alerte, "autres": non_lues.count() - 1,
        "a_photo": bool(alerte.photo) and (alertes.DOSSIER / alerte.photo).exists()}, request)})
