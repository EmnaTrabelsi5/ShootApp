"""Page « Recrutement du staff », réponses aux demandes et popup de notification."""
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from utilisateurApp.permissions import lecture_entraineurs_required
from utilisateurApp.roles import peut_gerer_entraineurs, peut_voir_entraineurs

from . import recrutement as regles
from .models import DemandeRecrutement, Entraineur
from .stats import dirige_un_staff


def _retour(request):
    suivant = request.POST.get("next", "")
    if suivant and url_has_allowed_host_and_scheme(suivant, allowed_hosts={request.get_host()}):
        return redirect(suivant)
    return redirect("entraineur:recrutement")


@lecture_entraineurs_required
@require_GET
def page(request):
    """Coach principal : demander et suivre. Président / admin : décider. Autre entraîneur : répondre."""
    coach = regles.coach_connecte(request.user)
    peut_demander = coach is not None and dirige_un_staff(coach) and coach.equipe_id is not None
    demandes = list(regles.demandes_visibles(request.user))
    for demande in demandes:
        demande.action = regles.role_pour(request.user, demande)

    candidats, type_filtre = [], request.GET.get("type", "")
    if peut_demander:
        en_cours = {d.candidat_id for d in demandes if d.est_ouverte and d.demandeur_id == coach.pk}
        libres = regles.candidats_libres().exclude(pk=coach.pk)
        if type_filtre in Entraineur.TypeEntraineur.values:
            libres = libres.filter(type=type_filtre)
        candidats = list(libres)
        for candidat in candidats:
            candidat.demande_en_cours = candidat.pk in en_cours

    return render(request, "entraineurApp/recrutement.html", {
        "coach": coach,
        "est_direction": peut_gerer_entraineurs(request.user),
        "peut_demander": peut_demander,
        "principal_sans_equipe": coach is not None and dirige_un_staff(coach) and coach.equipe_id is None,
        "candidats": candidats,
        "candidat_choisi": request.GET.get("candidat", ""),
        "type_filtre": type_filtre,
        "types": [c for c in Entraineur.TypeEntraineur.choices if c[0] != Entraineur.TypeEntraineur.PRINCIPAL],
        "demandes": demandes,
        "a_traiter": sum(d.action in ("decider", "repondre") for d in demandes),
    })


@lecture_entraineurs_required
@require_POST
def demander(request, pk):
    candidat = get_object_or_404(Entraineur, pk=pk)
    try:
        demande = regles.creer_demande(request.user, candidat, request.POST.get("message", ""))
    except regles.ErreurRecrutement as err:
        messages.error(request, str(err))
    else:
        decideur = "au président" if demande.equipe.president_id else "à l'administrateur"
        messages.success(request, f"Demande envoyée {decideur} pour {candidat.prenom} {candidat.nom}.")
    return _retour(request)


@lecture_entraineurs_required
@require_POST
def repondre(request, pk):
    demande = get_object_or_404(regles.demandes_visibles(request.user), pk=pk)
    decision = request.POST.get("decision")
    if decision not in ("accepter", "refuser"):
        messages.error(request, "Choisissez d'accepter ou de refuser.")
        return _retour(request)
    try:
        demande = regles.repondre(request.user, demande, decision == "accepter", request.POST.get("motif", ""))
    except regles.ErreurRecrutement as err:
        messages.error(request, str(err))
        return _retour(request)
    candidat, coach = demande.candidat, demande.demandeur
    messages.success(request, {
        "ATTENTE_CANDIDAT": f"Demande acceptée : {candidat.prenom} {candidat.nom} doit maintenant donner sa réponse.",
        "REFUSEE_PRESIDENT": "Demande refusée. Le coach en sera informé.",
        "ACCEPTEE": f"Bienvenue dans le staff de {coach.prenom} {coach.nom} !",
        "REFUSEE_CANDIDAT": "Proposition refusée. Le coach en sera informé.",
    }[demande.statut])
    return _retour(request)


@lecture_entraineurs_required
@require_POST
def annuler(request, pk):
    demande = get_object_or_404(DemandeRecrutement, pk=pk, demandeur_id=request.user.pk)
    try:
        regles.annuler(request.user, demande)
        messages.success(request, "Demande annulée.")
    except regles.ErreurRecrutement as err:
        messages.error(request, str(err))
    return _retour(request)


@lecture_entraineurs_required
@require_POST
def marquer_vu(request, pk):
    DemandeRecrutement.objects.filter(pk=pk, demandeur_id=request.user.pk).exclude(
        statut__in=DemandeRecrutement.OUVERTES).update(resultat_vu=True)
    return _retour(request)


@require_GET
@never_cache
def notification(request):
    """Popup à afficher, en HTML dans du JSON ({} s'il n'y a rien). Appelé par static/js/recrutement.js."""
    if not peut_voir_entraineurs(request.user):
        return JsonResponse({})
    demande, genre = regles.prochaine_notification(request.user)
    if demande is None:
        return JsonResponse({})
    html = render_to_string(
        "entraineurApp/_popup_recrutement.html",
        {"d": demande, "genre": genre, "page_url": reverse("entraineur:recrutement")}, request=request)
    return JsonResponse({"cle": f"{request.user.pk}-{demande.pk}-{demande.statut}", "html": html})
