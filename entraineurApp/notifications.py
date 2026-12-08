"""
Rappels e-mail des séances du planning (training.Seance) via l'API Brevo, sans dépendance externe.

Une séance du planning (/seances/) dont le début arrive dans l'heure déclenche un e-mail HTML
personnalisé à chaque joueur CONVOQUÉ (Seance.joueurs_ids). Le module training n'est jamais
modifié : le journal entraineurApp.RappelSeance évite les doublons et permet un nouvel envoi
si l'heure de la séance change après le premier rappel.

Configuration par variables d'environnement (aucune modification de config/settings.py) :
  BREVO_API_KEY        clé API Brevo (obligatoire pour un envoi réel)
  BREVO_SENDER_EMAIL   adresse d'expéditeur validée dans Brevo
  BREVO_SENDER_NAME    nom affiché (défaut : « YALLA · Staff technique »)
  YALLA_SITE_URL       URL publique du site pour les liens (défaut : http://127.0.0.1:8000)
Chaque valeur peut aussi être définie dans settings.py sous le même nom.
"""
import json
import logging
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from django.conf import settings
from django.template.loader import render_to_string
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

logger = logging.getLogger(__name__)

BREVO_URL = "https://api.brevo.com/v3/smtp/email"
DELAI_RAPPEL = timedelta(hours=1)


def config(nom, defaut=""):
    return getattr(settings, nom, None) or os.environ.get(nom, defaut)


class ErreurEnvoi(Exception):
    pass


@dataclass
class ResultatRappel:
    seance: object
    destinataires: int = 0
    envoyes: int = 0
    erreurs: list = field(default_factory=list)


def debut_seance(seance):
    """Date et heure de début (aware, fuseau du projet) d'une séance du planning."""
    if not seance.heure_debut:
        return None
    debut = datetime.combine(seance.date, seance.heure_debut)
    return timezone.make_aware(debut) if settings.USE_TZ else debut


def _rappel_de(seance):
    from .models import RappelSeance

    try:
        return seance.rappel_email
    except RappelSeance.DoesNotExist:
        return None


def seances_a_notifier(maintenant=None, delai=DELAI_RAPPEL):
    """Séances du planning qui commencent entre maintenant et maintenant + délai, sans rappel envoyé pour cet horaire."""
    from training.models import Seance

    maintenant = maintenant or timezone.now()
    limite = maintenant + delai
    candidates = (
        Seance.objects.select_related("rappel_email")
        .filter(
            heure_debut__isnull=False,
            date__gte=timezone.localtime(maintenant).date(),
            date__lte=timezone.localtime(limite).date(),
        )
        .order_by("date", "heure_debut")
    )
    resultat = []
    for s in candidates:
        debut = debut_seance(s)
        if not (maintenant < debut <= limite):
            continue
        rappel = _rappel_de(s)
        if rappel is not None and rappel.debut_prevu == debut:
            continue
        resultat.append(s)
    return resultat


def ids_convoques(seance):
    ids = []
    for valeur in seance.joueurs_ids or []:
        try:
            ids.append(int(valeur))
        except (TypeError, ValueError):
            continue
    return ids


def joueurs_de_la_seance(seance):
    """Joueurs convoqués (Seance.joueurs_ids), actifs et avec une adresse e-mail."""
    from joueurApp.models import Joueur

    return (
        Joueur.objects.select_related("equipe")
        .filter(pk__in=ids_convoques(seance), is_active=True)
        .exclude(email="")
        .order_by("nom", "prenom")
    )


def _url_site(chemin=""):
    base = config("YALLA_SITE_URL", "http://127.0.0.1:8000").rstrip("/")
    return f"{base}{chemin}"


def _url_nom(nom, *args):
    try:
        return _url_site(reverse(nom, args=args))
    except NoReverseMatch:
        return _url_site("/")


def contexte_email(seance, joueur, maintenant=None):
    maintenant = maintenant or timezone.now()
    debut = debut_seance(seance)
    minutes = max(0, int((debut - maintenant).total_seconds() // 60))
    duree = seance.duree_minutes() if hasattr(seance, "duree_minutes") else None
    return {
        "joueur": joueur,
        "seance": seance,
        "equipe": getattr(joueur, "equipe", None),
        "debut": debut,
        "minutes_avant": minutes,
        "delai_txt": "dans 1 h" if minutes >= 55 else f"dans {minutes} min",
        "duree": duree,
        "nb_convoques": len(ids_convoques(seance)),
        "lieu": f"Terrain {seance.terrain}" if seance.terrain else "Terrain d'entraînement du club",
        "lien_seance": _url_nom("seances:seance_detail", seance.pk),
        "lien_site": _url_site("/"),
        "type_css": {"ENTRAINEMENT": "entrainement", "MATCH": "match", "DECRASSAGE": "recup", "REPOS": "recup"}.get(
            seance.type_seance, "entrainement"
        ),
        "statut_joueur": joueur.get_statut_display() if hasattr(joueur, "get_statut_display") else "",
        "est_indisponible": getattr(joueur, "statut", "DISPONIBLE") != "DISPONIBLE",
    }


def construire_email(seance, joueur, maintenant=None):
    """Retourne (sujet, html, texte) personnalisés pour un joueur."""
    ctx = contexte_email(seance, joueur, maintenant)
    html = render_to_string("entraineurApp/emails/rappel_seance.html", ctx)
    texte = render_to_string("entraineurApp/emails/rappel_seance.txt", ctx)
    sujet = f"⚽ {seance.titre} {ctx['delai_txt']} — {timezone.localtime(ctx['debut']).strftime('%H:%M')}"
    return sujet, html, texte


def envoyer_via_brevo(destinataire_email, destinataire_nom, sujet, html, texte):
    """Appel HTTP à l'API transactionnelle Brevo. Lève ErreurEnvoi en cas d'échec."""
    cle = config("BREVO_API_KEY")
    expediteur = config("BREVO_SENDER_EMAIL")
    if not cle or not expediteur:
        raise ErreurEnvoi("BREVO_API_KEY et BREVO_SENDER_EMAIL doivent être définis.")
    corps = {
        "sender": {"name": config("BREVO_SENDER_NAME", "YALLA · Staff technique"), "email": expediteur},
        "to": [{"email": destinataire_email, "name": destinataire_nom}],
        "subject": sujet,
        "htmlContent": html,
        "textContent": texte,
        "tags": ["rappel-seance"],
    }
    requete = urllib.request.Request(
        BREVO_URL,
        data=json.dumps(corps).encode("utf-8"),
        headers={"api-key": cle, "content-type": "application/json", "accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(requete, timeout=15) as reponse:
            return json.loads(reponse.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")[:300]
        raise ErreurEnvoi(f"Brevo HTTP {err.code} : {detail}") from err
    except urllib.error.URLError as err:
        raise ErreurEnvoi(f"Brevo injoignable : {err.reason}") from err


def envoyer_rappel_seance(seance, maintenant=None, dry_run=False, envoyeur=None):
    """Envoie le rappel d'une séance à ses joueurs convoqués et l'inscrit dans le journal RappelSeance."""
    from .models import RappelSeance

    envoyeur = envoyeur or envoyer_via_brevo
    resultat = ResultatRappel(seance=seance)
    joueurs = list(joueurs_de_la_seance(seance))
    resultat.destinataires = len(joueurs)

    for joueur in joueurs:
        sujet, html, texte = construire_email(seance, joueur, maintenant)
        if dry_run:
            resultat.envoyes += 1
            continue
        try:
            envoyeur(joueur.email, f"{joueur.prenom} {joueur.nom}", sujet, html, texte)
            resultat.envoyes += 1
        except ErreurEnvoi as err:
            logger.warning("Rappel séance %s → %s : %s", seance.pk, joueur.email, err)
            resultat.erreurs.append(f"{joueur.email} : {err}")

    # Journalisé si au moins un joueur a reçu le mail (ou s'il n'y a personne à prévenir)
    if not dry_run and (resultat.envoyes > 0 or resultat.destinataires == 0):
        RappelSeance.objects.update_or_create(
            seance=seance,
            defaults={
                "envoye_le": timezone.now(),
                "destinataires": resultat.envoyes,
                "debut_prevu": debut_seance(seance),
            },
        )
    return resultat


def envoyer_rappels(maintenant=None, dry_run=False, delai=DELAI_RAPPEL, envoyeur=None):
    """Point d'entrée de la commande planifiée : traite les séances du planning qui commencent dans l'heure."""
    return [
        envoyer_rappel_seance(s, maintenant=maintenant, dry_run=dry_run, envoyeur=envoyeur)
        for s in seances_a_notifier(maintenant, delai)
    ]


def etat_rappels(limite=6, maintenant=None, user=None):
    """Prochaines séances du planning (visibles par l'utilisateur) avec l'état de leur rappel e-mail."""
    from training.models import Seance

    maintenant = maintenant or timezone.now()
    lignes = []
    base = Seance.objects.all()
    if user is not None:
        from utilisateurApp.roles import seances_visibles

        base = seances_visibles(user, base)
    seances = (
        base.select_related("rappel_email")
        .filter(heure_debut__isnull=False, date__gte=timezone.localtime(maintenant).date())
        .order_by("date", "heure_debut")
    )
    for s in seances:
        debut = debut_seance(s)
        if debut <= maintenant:
            continue
        rappel = _rappel_de(s)
        nb = len(ids_convoques(s))
        if rappel is not None and rappel.debut_prevu == debut:
            etat, libelle = "envoye", f"Envoyé à {rappel.destinataires} joueur{'s' if rappel.destinataires > 1 else ''}"
        elif nb == 0:
            etat, libelle = "vide", "Aucun joueur convoqué"
        else:
            envoi = timezone.localtime(debut - DELAI_RAPPEL)
            etat, libelle = "programme", f"Envoi à {envoi:%H:%M}" if envoi.date() == timezone.localtime(maintenant).date() else f"Envoi le {envoi:%d/%m à %H:%M}"
        lignes.append({"seance": s, "debut": debut, "convoques": nb, "etat": etat, "libelle": libelle})
        if len(lignes) >= limite:
            break
    return lignes
