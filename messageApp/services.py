"""Règles et sérialisation JSON de la messagerie (utilisées par les vues, le polling et les tests)."""
from datetime import datetime, timedelta, timezone as dt_timezone

from django.contrib.auth import get_user_model
from django.db.models import DateTimeField, Exists, OuterRef, Value
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone

from .models import (
    ECRIT_SECONDES,
    EN_LIGNE_SECONDES,
    Conversation,
    Message,
    ParticipantConversation,
    Presence,
)

JAMAIS = datetime(2000, 1, 1, tzinfo=dt_timezone.utc)
LIBELLES_ROLES = {
    "ADMIN": "Administrateur",
    "PRESIDENT": "Président",
    "ENTRAINEUR": "Entraîneur",
    "STAFF": "Staff technique",
    "SCOUT": "Scout",
    "JOUEUR": "Joueur",
}


def iso(dt):
    return dt.isoformat() if dt else None


def nom_complet(u):
    return f"{u.prenom} {u.nom}".strip() or u.email


def initiales(u):
    return (f"{(u.prenom or ' ')[0]}{(u.nom or ' ')[0]}".strip() or u.email[:2]).upper()


def libelle_role(u):
    if u.is_superuser:
        return LIBELLES_ROLES["ADMIN"]
    return LIBELLES_ROLES.get(u.role, u.get_role_display() if u.role else "")


# ---------------------------------------------------------------- Présence

def marquer_actif(utilisateur):
    Presence.objects.update_or_create(utilisateur=utilisateur, defaults={"derniere_activite": timezone.now()})


def activites(ids):
    """{id utilisateur: dernière activité} pour une liste d'utilisateurs."""
    return dict(Presence.objects.filter(utilisateur_id__in=ids).values_list("utilisateur_id", "derniere_activite"))


def est_en_ligne(derniere_activite, maintenant=None):
    if not derniere_activite:
        return False
    return ((maintenant or timezone.now()) - derniere_activite).total_seconds() < EN_LIGNE_SECONDES


def utilisateur_json(u, activite=None):
    return {
        "id": u.pk,
        "nom": nom_complet(u),
        "prenom": u.prenom or nom_complet(u),
        "initiales": initiales(u),
        "role": libelle_role(u),
        "photo": u.photo.url if getattr(u, "photo", None) else "",
        "en_ligne": est_en_ligne(activite),
        "actif_le": iso(activite),
    }


# ---------------------------------------------------------------- Accès

def participation(utilisateur, conversation_id):
    """Participation de l'utilisateur, ou None s'il n'est pas membre de la conversation."""
    return (
        ParticipantConversation.objects.select_related("conversation")
        .filter(conversation_id=conversation_id, utilisateur=utilisateur)
        .first()
    )


def messages_non_lus(participant):
    return (
        Message.objects.filter(
            conversation_id=participant.conversation_id,
            supprime=False,
            cree_le__gt=participant.derniere_lecture or JAMAIS,
        )
        .exclude(auteur_id=participant.utilisateur_id)
    )


def nb_conversations_non_lues(utilisateur):
    """Badge du menu : conversations (hors sourdine) avec au moins un message non lu."""
    non_lu = Message.objects.filter(
        conversation_id=OuterRef("conversation_id"),
        supprime=False,
        cree_le__gt=Coalesce(OuterRef("derniere_lecture"), Value(JAMAIS, output_field=DateTimeField())),
    ).exclude(auteur_id=utilisateur.pk)
    return (
        ParticipantConversation.objects.filter(utilisateur=utilisateur, sourdine=False)
        .filter(Exists(non_lu))
        .count()
    )


# ---------------------------------------------------------------- Conversations

def titre_conversation(conv, autres):
    if conv.est_groupe:
        if conv.nom:
            return conv.nom
        prenoms = [u.prenom or nom_complet(u) for u in autres]
        return ", ".join(prenoms[:3]) + (f" et {len(prenoms) - 3} autres" if len(prenoms) > 3 else "")
    return nom_complet(autres[0]) if autres else "Moi"


def resume_conversation(participant, maintenant=None):
    """Ligne de la liste des conversations (colonne de gauche)."""
    maintenant = maintenant or timezone.now()
    conv = participant.conversation
    moi = participant.utilisateur_id
    membres = [p.utilisateur for p in conv.participants.all()]
    autres = [u for u in membres if u.pk != moi]
    acts = activites([u.pk for u in autres])
    dernier = conv.messages.select_related("auteur").order_by("-cree_le", "-id").first()
    autres_json = [utilisateur_json(u, acts.get(u.pk)) for u in autres]
    ecrit = [
        p.utilisateur.prenom for p in conv.participants.all()
        if p.utilisateur_id != moi and p.ecrit_le and (maintenant - p.ecrit_le).total_seconds() < ECRIT_SECONDES
    ]
    return {
        "id": conv.pk,
        "url": reverse("messagerie:conversation", args=[conv.pk]),
        "est_groupe": conv.est_groupe,
        "titre": titre_conversation(conv, autres),
        "membres": autres_json,
        "nb_membres": len(membres),
        "en_ligne": any(a["en_ligne"] for a in autres_json),
        "sourdine": participant.sourdine,
        "non_lus": messages_non_lus(participant).count(),
        "dernier_le": iso(dernier.cree_le if dernier else conv.dernier_message_le),
        "apercu": dernier.apercu() if dernier else "Nouvelle conversation",
        "apercu_moi": bool(dernier and dernier.auteur_id == moi),
        "apercu_auteur": (dernier.auteur.prenom if dernier and conv.est_groupe and dernier.auteur_id != moi else ""),
        "ecrit": ecrit,
    }


def conversations_de(utilisateur):
    participations = (
        ParticipantConversation.objects.filter(utilisateur=utilisateur)
        .select_related("conversation")
        .prefetch_related("conversation__participants__utilisateur")
        .order_by("-conversation__dernier_message_le")
    )
    maintenant = timezone.now()
    return [resume_conversation(p, maintenant) for p in participations]


def conversation_privee_entre(a, b):
    """Conversation à deux déjà existante entre a et b (ou None)."""
    candidates = Conversation.objects.filter(est_groupe=False, participants__utilisateur=a).filter(
        participants__utilisateur=b
    )
    for conv in candidates:
        if conv.participants.count() == 2:
            return conv
    return None


def creer_conversation(createur, membres, nom=""):
    """Conversation privée (1 membre, réutilisée si elle existe) ou groupe (2 membres ou plus)."""
    membres = [m for m in dict.fromkeys(membres) if m.pk != createur.pk]
    if not membres:
        raise ValueError("Choisis au moins une personne.")
    if len(membres) == 1:
        existante = conversation_privee_entre(createur, membres[0])
        if existante:
            return existante, False
    maintenant = timezone.now()
    conv = Conversation.objects.create(
        est_groupe=len(membres) > 1, nom=(nom or "").strip()[:80] if len(membres) > 1 else "",
        cree_par=createur, cree_le=maintenant, dernier_message_le=maintenant,
    )
    ParticipantConversation.objects.create(conversation=conv, utilisateur=createur, derniere_lecture=maintenant)
    for m in membres:
        ParticipantConversation.objects.create(conversation=conv, utilisateur=m)
    return conv, True


# ---------------------------------------------------------------- Messages

def message_json(m, moi_id):
    reactions = {}
    for r in m.reactions.all():
        e = reactions.setdefault(r.emoji, {"emoji": r.emoji, "n": 0, "moi": False, "noms": []})
        e["n"] += 1
        e["noms"].append("Vous" if r.utilisateur_id == moi_id else r.utilisateur.prenom)
        e["moi"] = e["moi"] or r.utilisateur_id == moi_id
    reponse = None
    if m.reponse_a_id and m.reponse_a:
        r = m.reponse_a
        reponse = {
            "id": r.pk,
            "auteur_id": r.auteur_id,
            "auteur": r.auteur.prenom,
            "moi": r.auteur_id == moi_id,
            "apercu": r.apercu(90),
        }
    piece = None
    if m.piece_jointe and not m.supprime:
        try:
            taille = m.piece_jointe.size
        except OSError:
            taille = 0
        piece = {
            "url": reverse("messagerie:fichier", args=[m.pk]),
            "nom": m.nom_fichier,
            "image": m.est_image,
            "taille": taille,
        }
    return {
        "id": m.pk,
        "auteur_id": m.auteur_id,
        "auteur": m.auteur.prenom or nom_complet(m.auteur),
        "moi": m.auteur_id == moi_id,
        "texte": "" if m.supprime else m.texte,
        "supprime": m.supprime,
        "cree_le": iso(m.cree_le),
        "piece_jointe": piece,
        "reponse_a": reponse,
        "reactions": list(reactions.values()),
    }


def messages_qs(conversation_id):
    return Message.objects.filter(conversation_id=conversation_id).select_related(
        "auteur", "reponse_a__auteur"
    ).prefetch_related("reactions__utilisateur")


def etat_conversation(participant, maintenant=None):
    """En-tête, membres, lectures (« Vu ») et « en train d'écrire » d'une conversation."""
    maintenant = maintenant or timezone.now()
    conv = participant.conversation
    parts = list(conv.participants.select_related("utilisateur"))
    acts = activites([p.utilisateur_id for p in parts])
    autres = [p for p in parts if p.utilisateur_id != participant.utilisateur_id]
    return {
        "id": conv.pk,
        "est_groupe": conv.est_groupe,
        "titre": titre_conversation(conv, [p.utilisateur for p in autres]),
        "sourdine": participant.sourdine,
        "membres": [utilisateur_json(p.utilisateur, acts.get(p.utilisateur_id)) for p in parts],
        "lectures": [
            {"utilisateur_id": p.utilisateur_id, "prenom": p.utilisateur.prenom, "lu_le": iso(p.derniere_lecture)}
            for p in autres
        ],
        "ecrit": [
            p.utilisateur.prenom for p in autres
            if p.ecrit_le and (maintenant - p.ecrit_le).total_seconds() < ECRIT_SECONDES
        ],
    }


def utilisateurs_en_ligne(exclure, limite=20):
    seuil = timezone.now() - timedelta(seconds=EN_LIGNE_SECONDES)
    presences = (
        Presence.objects.filter(derniere_activite__gte=seuil, utilisateur__is_active=True)
        .exclude(utilisateur=exclure)
        .select_related("utilisateur")
        .order_by("-derniere_activite")[:limite]
    )
    return [utilisateur_json(p.utilisateur, p.derniere_activite) for p in presences]


def chercher_utilisateurs(moi, q="", limite=40):
    from django.db.models import Q

    U = get_user_model()
    qs = U.objects.filter(is_active=True).exclude(pk=moi.pk)
    q = (q or "").strip()
    if q:
        filtre = Q()
        for mot in q.split():
            roles = [code for code, lib in LIBELLES_ROLES.items() if mot.lower() in lib.lower()]
            filtre_mot = Q(prenom__icontains=mot) | Q(nom__icontains=mot) | Q(email__icontains=mot)
            if roles:
                filtre_mot |= Q(role__in=roles)
            filtre &= filtre_mot
        qs = qs.filter(filtre)
    ordre_roles = ["ADMIN", "PRESIDENT", "ENTRAINEUR", "STAFF", "SCOUT", "JOUEUR"]
    users = sorted(
        qs[:300], key=lambda u: (ordre_roles.index(u.role) if u.role in ordre_roles else 9, u.prenom, u.nom)
    )[:limite]
    acts = activites([u.pk for u in users])
    return [utilisateur_json(u, acts.get(u.pk)) for u in users]
