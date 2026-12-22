"""
Connexion par visage : activation volontaire, puis connexion à SON compte (l'identifiant est toujours demandé).

Le mot de passe reste disponible. Les administrateurs n'y ont pas droit : leur compte peut tout supprimer.
"""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db.models import F
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from . import alertes, visage
from .backends import email_depuis_identifiant
from .models import EmpreinteVisage
from .roles import accueil_du_role, est_admin

CLE_SESSION = "epreuve_visage"
BACKEND = "utilisateurApp.backends.IdentifiantBackend"
IMAGES_MAX = 10
# Même réponse que le compte n'existe pas, n'ait pas activé son visage ou soit bloqué
INDISPONIBLE = "La connexion par visage n'est pas disponible pour ce compte. Utilise ton mot de passe."


def visage_autorise(user):
    return user.is_active and not user.is_staff and not est_admin(user)


def _echec(message, code=400):
    return JsonResponse({"etat": "echec", "message": message}, status=code)


@login_required
@require_GET
def reglages(request):
    if not visage_autorise(request.user):
        messages.error(request, "Les administrateurs se connectent uniquement avec leur mot de passe.")
        return redirect(accueil_du_role(request.user))
    return render(request, "utilisateurApp/visage.html", {
        "empreinte": EmpreinteVisage.objects.filter(utilisateur=request.user).first(),
        "disponible": visage.disponible(),
    })


@login_required
@require_POST
def activer(request):
    if not visage_autorise(request.user) or not visage.disponible():
        return _echec("La connexion par visage n'est pas disponible.", 403)
    if request.POST.get("accord") != "oui":
        return _echec("Coche la case pour donner ton accord.")
    if not request.user.check_password(request.POST.get("password", "")):
        return _echec("Mot de passe incorrect.")
    try:
        empreinte = visage.creer_empreinte(request.FILES.getlist("images")[:IMAGES_MAX])
    except visage.ErreurVisage as erreur:
        return _echec(str(erreur))
    EmpreinteVisage.objects.update_or_create(utilisateur=request.user, defaults={
        "donnees": visage.chiffrer(empreinte), "accord_le": timezone.now(), "echecs": 0})
    messages.success(request, "Connexion par visage activée.")
    return JsonResponse({"etat": "ok"})


@login_required
@require_POST
def desactiver(request):
    EmpreinteVisage.objects.filter(utilisateur=request.user).delete()
    messages.success(request, "Ton empreinte de visage est effacée.")
    return redirect("comptes:visage")


@require_POST
def debut(request):
    """Ouvre une épreuve. L'essai est compté dès maintenant : abandonner ne redonne pas d'essai."""
    request.session.pop(CLE_SESSION, None)
    if not visage.disponible():
        return _echec(INDISPONIBLE)
    email = email_depuis_identifiant(request.POST.get("identifiant"))
    empreinte = EmpreinteVisage.objects.select_related("utilisateur").filter(utilisateur__email=email).first()
    if empreinte is None or not visage_autorise(empreinte.utilisateur) or visage.dechiffrer(empreinte.donnees) is None:
        return _echec(INDISPONIBLE)
    if not EmpreinteVisage.objects.filter(pk=empreinte.pk, echecs__lt=EmpreinteVisage.ECHECS_MAX).update(echecs=F("echecs") + 1):
        return _echec(INDISPONIBLE)
    suivant = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(suivant, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        suivant = ""
    epreuve = visage.nouvelle_epreuve()
    request.session[CLE_SESSION] = {**epreuve, "empreinte": empreinte.pk, "suivant": suivant}
    return JsonResponse({"etat": "encours", "consigne": visage.CONSIGNES["face"], "etape": 0, "total": len(epreuve["etapes"])})


@require_POST
def image(request):
    """Reçoit une image de l'épreuve en cours et dit quoi faire ensuite."""
    epreuve = request.session.get(CLE_SESSION)
    if not epreuve or "image" not in request.FILES:
        return _echec("Recommence la connexion par visage.")
    if visage.expiree(epreuve):
        del request.session[CLE_SESSION]
        return _echec("Temps écoulé. Réessaie ou utilise ton mot de passe.")
    ligne = EmpreinteVisage.objects.select_related("utilisateur").filter(pk=epreuve["empreinte"]).first()
    reference = visage.dechiffrer(ligne.donnees) if ligne and visage_autorise(ligne.utilisateur) else None
    if reference is None:
        del request.session[CLE_SESSION]
        return _echec(INDISPONIBLE)

    consigne = ""
    try:
        analyse = visage.analyser(request.FILES["image"])
        _noter_score(epreuve, analyse, reference)
        etat = visage.avancer(epreuve, analyse, reference)
    except visage.ErreurVisage as erreur:
        etat = "encours"
        # Pendant un geste, la consigne reste affichée : un visage tourné est parfois mal détecté
        if epreuve["etapes"][epreuve["n"]] == "face":
            consigne = str(erreur)
    if etat == "encours":
        request.session[CLE_SESSION] = epreuve
        etape = epreuve["etapes"][epreuve["n"]]
        return JsonResponse({"etat": etat, "etape": epreuve["n"], "total": len(epreuve["etapes"]), "geste": etape,
                             "consigne": consigne or visage.CONSIGNES[etape]})
    del request.session[CLE_SESSION]
    if etat == "geste":
        # Le visage est le bon, seul le geste est faux : pas d'alerte à l'administrateur
        return _echec("Tu as tourné la tête du mauvais côté. Réessaie en suivant la flèche.")
    if etat == "echec":
        request.FILES["image"].seek(0)
        alertes.signaler(ligne.utilisateur, request.FILES["image"].read(), request)
        return _echec("Visage non reconnu. Réessaie ou utilise ton mot de passe.")
    user = ligne.utilisateur
    login(request, user, backend=BACKEND)
    remettre_essais(user)
    messages.success(request, f"Bienvenue {user.prenom or user.email} !")
    return JsonResponse({"etat": "ok", "url": epreuve["suivant"] or accueil_du_role(user)})


def _noter_score(epreuve, analyse, reference):
    """En développement seulement : garde les scores (aucune image) pour régler la sévérité."""
    if settings.DEBUG:
        alertes.DOSSIER.mkdir(exist_ok=True)
        with open(alertes.DOSSIER / "scores.log", "a", encoding="utf-8") as journal:
            journal.write(f"{timezone.localtime():%d/%m %H:%M:%S} etape={epreuve['n']}:{epreuve['etapes'][epreuve['n']]} "
                          f"score={float(analyse.vecteur @ reference):.2f} tete={analyse.yaw:+.2f}\n")


def remettre_essais(user):
    """Après une connexion réussie, la personne retrouve ses trois essais."""
    EmpreinteVisage.objects.filter(utilisateur=user).update(echecs=0)
