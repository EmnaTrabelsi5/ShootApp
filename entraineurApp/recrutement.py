"""
Règles du recrutement d'un membre du staff.

    coach principal --demande--> président du club --accord--> candidat --accord--> rattachement

Chaque étape vérifie qui répond et l'état actuel de la demande. L'administrateur peut répondre
à la place du président (utile si l'équipe n'en a pas).
"""
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from utilisateurApp.roles import est_admin, est_president

from .models import DemandeRecrutement, Entraineur
from .stats import dirige_un_staff

S = DemandeRecrutement.Statut


class ErreurRecrutement(Exception):
    """Action impossible ; le message est affiché à l'utilisateur."""


def coach_connecte(user):
    return Entraineur.objects.select_related("equipe").filter(pk=user.pk).first()


def candidats_libres():
    return (
        Entraineur.objects.filter(equipe__isnull=True, staff_de__isnull=True, is_active=True)
        .exclude(type=Entraineur.TypeEntraineur.PRINCIPAL)
        .exclude(fonction__iexact="PRINCIPAL")
        .order_by("nom", "prenom")
    )


def creer_demande(user, candidat, message=""):
    coach = coach_connecte(user)
    if coach is None or not dirige_un_staff(coach):
        raise ErreurRecrutement("Seul un entraîneur principal peut demander un recrutement.")
    if coach.equipe_id is None:
        raise ErreurRecrutement("Il vous faut une équipe : c'est le président de votre club qui valide la demande.")
    if not candidats_libres().filter(pk=candidat.pk).exclude(pk=coach.pk).exists():
        raise ErreurRecrutement(f"{candidat.prenom} {candidat.nom} n'est plus disponible.")
    try:
        with transaction.atomic():
            return DemandeRecrutement.objects.create(
                demandeur=coach, candidat=candidat, equipe=coach.equipe, message=message.strip()[:500])
    except IntegrityError as err:
        raise ErreurRecrutement(f"Une demande est déjà en cours pour {candidat.prenom} {candidat.nom}.") from err


def peut_decider(user, demande):
    """Premier avis : le président de l'équipe concernée, ou l'administrateur."""
    return est_admin(user) or (est_president(user) and demande.equipe.president_id == user.pk)


def _changer(demande, ancien, nouveau, **champs):
    """Passe d'un état à l'autre seulement si personne n'a répondu entre-temps."""
    if not DemandeRecrutement.objects.filter(pk=demande.pk, statut=ancien).update(statut=nouveau, **champs):
        raise ErreurRecrutement("Cette demande a déjà été traitée.")
    demande.refresh_from_db()


def _verifier_toujours_possible(demande):
    if not candidats_libres().filter(pk=demande.candidat_id).exists():
        raise ErreurRecrutement("Ce profil a rejoint un autre staff : la demande ne peut plus aboutir.")
    if not Entraineur.objects.filter(pk=demande.demandeur_id, equipe_id=demande.equipe_id).exists():
        raise ErreurRecrutement("Le coach ne dirige plus cette équipe : la demande ne peut plus aboutir.")


def repondre(user, demande, accepte, motif=""):
    """Réponse du président ou du candidat, selon l'étape. Renvoie la demande à jour."""
    motif, maintenant = motif.strip()[:250], timezone.now()

    if demande.statut == S.ATTENTE_PRESIDENT:
        if not peut_decider(user, demande):
            raise ErreurRecrutement("Seul le président de ce club peut répondre à cette demande.")
        if accepte:
            _verifier_toujours_possible(demande)
        _changer(demande, S.ATTENTE_PRESIDENT, S.ATTENTE_CANDIDAT if accepte else S.REFUSEE_PRESIDENT,
                 decide_par=user, decision_president_le=maintenant, motif_refus="" if accepte else motif)
        return demande

    if demande.statut == S.ATTENTE_CANDIDAT:
        if demande.candidat_id != user.pk:
            raise ErreurRecrutement("Seul le candidat peut répondre à cette proposition.")
        if not accepte:
            _changer(demande, S.ATTENTE_CANDIDAT, S.REFUSEE_CANDIDAT,
                     decision_candidat_le=maintenant, motif_refus=motif)
            return demande
        with transaction.atomic():
            _verifier_toujours_possible(demande)
            _changer(demande, S.ATTENTE_CANDIDAT, S.ACCEPTEE, decision_candidat_le=maintenant)
            Entraineur.objects.filter(pk=demande.candidat_id).update(staff_de=demande.demandeur_id)
            # Le candidat n'est plus libre : ses autres demandes en cours s'arrêtent
            DemandeRecrutement.objects.filter(
                candidat_id=demande.candidat_id, statut__in=DemandeRecrutement.OUVERTES,
            ).update(statut=S.ANNULEE, motif_refus="Le candidat a rejoint un autre staff.")
        return demande

    raise ErreurRecrutement("Cette demande a déjà été traitée.")


def annuler(user, demande):
    if demande.demandeur_id != user.pk:
        raise ErreurRecrutement("Vous ne pouvez annuler que vos propres demandes.")
    if not demande.est_ouverte:
        raise ErreurRecrutement("Cette demande a déjà été traitée.")
    _changer(demande, demande.statut, S.ANNULEE, resultat_vu=True)


def demandes_visibles(user):
    """Demandes affichées sur la page : envoyées, reçues, ou celles du club à valider."""
    qs = DemandeRecrutement.objects.select_related("demandeur", "candidat", "equipe", "decide_par")
    if est_admin(user):
        return qs
    if est_president(user):
        return qs.filter(equipe__president_id=user.pk)
    # Le candidat ne voit la demande qu'après l'accord du président
    return qs.filter(Q(demandeur_id=user.pk) | Q(candidat_id=user.pk, decision_president_le__isnull=False)
                     & ~Q(statut=S.REFUSEE_PRESIDENT))


def role_pour(user, demande):
    """Ce que l'utilisateur peut faire : « decider », « repondre », « annuler » ou rien."""
    if demande.statut == S.ATTENTE_PRESIDENT and peut_decider(user, demande):
        return "decider"
    if demande.statut == S.ATTENTE_CANDIDAT and demande.candidat_id == user.pk:
        return "repondre"
    if demande.est_ouverte and demande.demandeur_id == user.pk:
        return "annuler"
    return ""


def prochaine_notification(user):
    """(demande, type) à montrer en popup : « decider », « repondre » ou « resultat ». (None, "") sinon."""
    qs = DemandeRecrutement.objects.select_related("demandeur", "candidat", "equipe", "decide_par").order_by("cree_le")
    if est_admin(user):
        # L'administrateur n'est sollicité que si l'équipe n'a pas de président
        demande, genre = qs.filter(statut=S.ATTENTE_PRESIDENT, equipe__president__isnull=True).first(), "decider"
    elif est_president(user):
        demande, genre = qs.filter(statut=S.ATTENTE_PRESIDENT, equipe__president_id=user.pk).first(), "decider"
    else:
        demande, genre = qs.filter(statut=S.ATTENTE_CANDIDAT, candidat_id=user.pk).first(), "repondre"
        if demande is None:
            demande = qs.filter(demandeur_id=user.pk, resultat_vu=False).exclude(
                statut__in=DemandeRecrutement.OUVERTES).first()
            genre = "resultat"
    return (demande, genre) if demande else (None, "")
