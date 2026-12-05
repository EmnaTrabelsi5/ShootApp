"""Messagerie interne : page /messages/ et API JSON appelée par static/js/messagerie.js (polling)."""
import json
from datetime import timedelta
from functools import wraps

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_GET, require_POST

from . import services
from .models import EMOJIS_REACTION, Message, Reaction

TAILLE_MAX_FICHIER = 10 * 1024 * 1024  # 10 Mo
TEXTE_MAX = 4000
PAR_PAGE = 40
EMOJIS_SAISIE = (
    "😀 😁 😂 🤣 😊 😍 😘 😎 🤩 🥳 😅 😉 🤔 😮 😢 😭 😡 🙏 👏 👍 👎 👌 ✌️ 💪 🙌 🤝 "
    "❤️ 💚 💛 🔥 ⚽ 🥅 🏆 🥇 🏃 ⏱️ 📅 📋 ✅ ❌ ⚠️ 🎯 🚀 💯 👀"
).split()


def api(vue):
    """Connexion obligatoire pour l'API : 401 en JSON au lieu d'une redirection."""

    @wraps(vue)
    def enveloppe(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({"erreur": "Connexion requise."}, status=401)
        return vue(request, *args, **kwargs)

    return enveloppe


def membre_ou_404(request, conversation_id):
    participant = services.participation(request.user, conversation_id)
    if participant is None:
        raise Http404("Conversation introuvable.")
    return participant


def erreur(texte, statut=400):
    return JsonResponse({"erreur": texte}, status=statut)


# ---------------------------------------------------------------- Page

@login_required
def boite(request, conversation_id=None):
    if conversation_id is not None:
        membre_ou_404(request, conversation_id)
    config = {
        "moi": services.utilisateur_json(request.user),
        "conversation": conversation_id,
        "emojis_reaction": EMOJIS_REACTION,
        "emojis": EMOJIS_SAISIE,
        "taille_max": TAILLE_MAX_FICHIER,
        "urls": {
            "boite": reverse("messagerie:boite"),
            "conversations": reverse("messagerie:api_conversations"),
            "etat": reverse("messagerie:api_etat"),
            "utilisateurs": reverse("messagerie:api_utilisateurs"),
            "nouvelle": reverse("messagerie:api_nouvelle"),
            # Gabarits complétés côté JS (0 remplacé par l'identifiant)
            "conversation": reverse("messagerie:conversation", args=[0]),
            "detail": reverse("messagerie:api_detail", args=[0]),
            "envoyer": reverse("messagerie:api_envoyer", args=[0]),
            "ecrit": reverse("messagerie:api_ecrit", args=[0]),
            "sourdine": reverse("messagerie:api_sourdine", args=[0]),
            "reagir": reverse("messagerie:api_reagir", args=[0]),
            "supprimer": reverse("messagerie:api_supprimer", args=[0]),
        },
    }
    return render(request, "messageApp/boite.html", {"config_messagerie": config})


@login_required
def fichier(request, message_id):
    """Pièce jointe servie seulement aux membres de la conversation."""
    m = get_object_or_404(Message, pk=message_id, supprime=False)
    membre_ou_404(request, m.conversation_id)
    if not m.piece_jointe:
        raise Http404
    try:
        f = m.piece_jointe.open("rb")
    except FileNotFoundError:
        raise Http404
    return FileResponse(f, as_attachment=not m.est_image, filename=m.nom_fichier)


# ---------------------------------------------------------------- API lecture

@api
@require_GET
def api_etat(request):
    """Badge des non-lus + rangée « en ligne » (aussi appelé depuis toutes les pages)."""
    return JsonResponse({
        "non_lus": services.nb_conversations_non_lues(request.user),
        "en_ligne": services.utilisateurs_en_ligne(request.user) if request.GET.get("en_ligne") else [],
    })


@api
@require_GET
def api_conversations(request):
    return JsonResponse({
        "conversations": services.conversations_de(request.user),
        "non_lus": services.nb_conversations_non_lues(request.user),
        "en_ligne": services.utilisateurs_en_ligne(request.user),
        "maintenant": services.iso(timezone.now()),
    })


@api
@require_GET
def api_detail(request, conversation_id):
    """Messages d'une conversation.

    - sans paramètre : les 40 derniers ;
    - ?avant=<id> : les 40 précédents (chargement de l'historique) ;
    - ?depuis=<iso> : ce qui a été créé ou modifié depuis (polling).
    ?actif=1 marque la conversation comme lue.
    """
    participant = membre_ou_404(request, conversation_id)
    maintenant = timezone.now()
    qs = services.messages_qs(conversation_id)
    avant = request.GET.get("avant")
    depuis = parse_datetime(request.GET.get("depuis") or "")
    plus_anciens = False
    if avant and avant.isdigit():
        lot = list(qs.filter(id__lt=int(avant)).order_by("-cree_le", "-id")[: PAR_PAGE + 1])
        plus_anciens = len(lot) > PAR_PAGE
        messages = list(reversed(lot[:PAR_PAGE]))
    elif depuis:
        messages = list(qs.filter(modifie_le__gt=depuis).order_by("cree_le", "id")[:200])
    else:
        lot = list(qs.order_by("-cree_le", "-id")[: PAR_PAGE + 1])
        plus_anciens = len(lot) > PAR_PAGE
        messages = list(reversed(lot[:PAR_PAGE]))

    if request.GET.get("actif") == "1":
        participant.derniere_lecture = maintenant
        participant.save(update_fields=["derniere_lecture"])

    return JsonResponse({
        "conversation": services.etat_conversation(participant, maintenant),
        "messages": [services.message_json(m, request.user.pk) for m in messages],
        "plus_anciens": plus_anciens,
        # Léger recouvrement : un message enregistré pendant la requête n'est jamais perdu
        "maintenant": services.iso(maintenant - timedelta(seconds=2)),
    })


@api
@require_GET
def api_utilisateurs(request):
    return JsonResponse({"utilisateurs": services.chercher_utilisateurs(request.user, request.GET.get("q", ""))})


# ---------------------------------------------------------------- API écriture

@api
@require_POST
def api_nouvelle(request):
    try:
        donnees = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        donnees = request.POST
    ids = donnees.get("membres") or []
    if not isinstance(ids, list):
        ids = [ids]
    ids = [int(i) for i in ids if str(i).isdigit()]
    membres = list(get_user_model().objects.filter(pk__in=ids, is_active=True))
    if not membres or len(membres) != len(set(ids) - {request.user.pk}):
        return erreur("Choisis au moins une personne valide.")
    try:
        conv, cree = services.creer_conversation(request.user, membres, donnees.get("nom", ""))
    except ValueError as e:
        return erreur(str(e))
    return JsonResponse({"id": conv.pk, "url": reverse("messagerie:conversation", args=[conv.pk]), "cree": cree})


@api
@require_POST
def api_envoyer(request, conversation_id):
    participant = membre_ou_404(request, conversation_id)
    texte = (request.POST.get("texte") or "").strip()
    fichier_envoye = request.FILES.get("fichier")
    if not texte and not fichier_envoye:
        return erreur("Le message est vide.")
    if len(texte) > TEXTE_MAX:
        return erreur(f"Message trop long ({TEXTE_MAX} caractères maximum).")
    if fichier_envoye and fichier_envoye.size > TAILLE_MAX_FICHIER:
        return erreur("Fichier trop lourd (10 Mo maximum).")
    reponse_a = None
    rid = request.POST.get("reponse_a")
    if rid:
        if not rid.isdigit():
            return erreur("Message cité invalide.")
        reponse_a = Message.objects.filter(pk=int(rid), conversation_id=conversation_id).first()
        if reponse_a is None:
            return erreur("Le message cité n'appartient pas à cette conversation.")

    maintenant = timezone.now()
    with transaction.atomic():
        m = Message(
            conversation_id=conversation_id, auteur=request.user, texte=texte,
            reponse_a=reponse_a, cree_le=maintenant, modifie_le=maintenant,
        )
        if fichier_envoye:
            m.piece_jointe = fichier_envoye
        m.save()
        conv = participant.conversation
        conv.dernier_message_le = maintenant
        conv.save(update_fields=["dernier_message_le"])
        participant.derniere_lecture = maintenant
        participant.ecrit_le = None
        participant.save(update_fields=["derniere_lecture", "ecrit_le"])
    m = services.messages_qs(conversation_id).get(pk=m.pk)
    return JsonResponse({"message": services.message_json(m, request.user.pk)}, status=201)


@api
@require_POST
def api_ecrit(request, conversation_id):
    participant = membre_ou_404(request, conversation_id)
    participant.ecrit_le = timezone.now()
    participant.save(update_fields=["ecrit_le"])
    return JsonResponse({"ok": True})


@api
@require_POST
def api_sourdine(request, conversation_id):
    participant = membre_ou_404(request, conversation_id)
    participant.sourdine = not participant.sourdine
    participant.save(update_fields=["sourdine"])
    return JsonResponse({"sourdine": participant.sourdine})


@api
@require_POST
def api_reagir(request, message_id):
    m = get_object_or_404(Message, pk=message_id)
    membre_ou_404(request, m.conversation_id)
    if m.supprime:
        return erreur("Impossible de réagir à un message supprimé.")
    emoji = (request.POST.get("emoji") or "").strip()
    if emoji not in EMOJIS_REACTION:
        return erreur("Réaction inconnue.")
    existante = Reaction.objects.filter(message=m, utilisateur=request.user).first()
    if existante and existante.emoji == emoji:
        existante.delete()  # même emoji : on retire la réaction
    elif existante:
        existante.emoji = emoji
        existante.cree_le = timezone.now()
        existante.save(update_fields=["emoji", "cree_le"])
    else:
        Reaction.objects.create(message=m, utilisateur=request.user, emoji=emoji)
    m.toucher()
    m = services.messages_qs(m.conversation_id).get(pk=m.pk)
    return JsonResponse({"message": services.message_json(m, request.user.pk)})


@api
@require_POST
def api_supprimer(request, message_id):
    m = get_object_or_404(Message, pk=message_id)
    membre_ou_404(request, m.conversation_id)
    if m.auteur_id != request.user.pk:
        return erreur("Tu ne peux supprimer que tes propres messages.", 403)
    if m.piece_jointe:
        m.piece_jointe.delete(save=False)
    m.supprime = True
    m.texte = ""
    m.modifie_le = timezone.now()
    m.save(update_fields=["supprime", "texte", "piece_jointe", "modifie_le"])
    m.reactions.all().delete()
    m = services.messages_qs(m.conversation_id).get(pk=m.pk)
    return JsonResponse({"message": services.message_json(m, request.user.pk)})
