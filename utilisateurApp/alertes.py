"""
Alerte l'administrateur quand un visage ne correspond pas au compte demandé.

Sur le serveur, la photo est chiffrée, gardée 7 jours et visible seulement par l'administrateur.
Elle est aussi envoyée dans le mail : cette copie reste dans la boîte jusqu'à ce que l'administrateur la supprime.

Réglages, dans le fichier .env (jamais sur Git) :
  ALERTE_MAIL_EXPEDITEUR     adresse Gmail qui envoie
  ALERTE_MAIL_MOT_DE_PASSE   « mot de passe d'application » Google (16 lettres), pas le mot de passe Gmail
  ALERTE_MAIL_DESTINATAIRE   adresse de l'administrateur (par défaut : l'expéditeur)
"""
import logging
import threading
import time
import uuid
from email.mime.image import MIMEImage

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.db import connection
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from entraineurApp.ia_bilan import config   # lit aussi le fichier .env

from . import visage
from .models import AlerteVisage

logger = logging.getLogger(__name__)
DOSSIER = settings.BASE_DIR / "alertes_visage"
JOURS_PHOTO = 7
ID_PHOTO = "photo-alerte"
EXEMPLE = "Exemple"        # navigateur des alertes créées par alerte_visage_exemple


def reglages_mail():
    expediteur = config("ALERTE_MAIL_EXPEDITEUR")
    return expediteur, config("ALERTE_MAIL_MOT_DE_PASSE").replace(" ", ""), config("ALERTE_MAIL_DESTINATAIRE") or expediteur


def mail_configure():
    expediteur, mot_de_passe, _ = reglages_mail()
    return bool(expediteur and mot_de_passe)


def envoyer_mail(sujet, texte, html="", photo=None):
    expediteur, mot_de_passe, destinataire = reglages_mail()
    connexion = get_connection(host="smtp.gmail.com", port=587, username=expediteur, password=mot_de_passe,
                               use_tls=True, timeout=15)
    message = EmailMultiAlternatives(sujet, texte, f"YALLA Sécurité <{expediteur}>", [destinataire], connection=connexion)
    if html:
        message.attach_alternative(html, "text/html")
    if photo:
        # Image affichée dans le mail (cid:), pas en pièce jointe séparée
        message.mixed_subtype = "related"
        image = MIMEImage(photo, "jpeg")
        image.add_header("Content-ID", f"<{ID_PHOTO}>")
        image.add_header("Content-Disposition", "inline", filename="photo.jpg")
        message.attach(image)
    message.send()


def supprimer_vieilles_photos():
    limite = time.time() - JOURS_PHOTO * 86400
    if DOSSIER.exists():
        for fichier in DOSSIER.glob("*.bin"):
            if fichier.stat().st_mtime < limite:
                fichier.unlink(missing_ok=True)


def lire_photo(alerte):
    """Photo JPEG déchiffrée, ou None si elle a été effacée ou si la clé a changé."""
    try:
        return visage._coffre().decrypt((DOSSIER / alerte.photo).read_bytes()) if alerte.photo else None
    except Exception:
        return None


def effacer(alerte):
    if alerte.photo:
        (DOSSIER / alerte.photo).unlink(missing_ok=True)
    alerte.delete()


def enregistrer_photo(photo):
    """Chiffre la photo sur le disque ; renvoie le nom du fichier, ou "" si l'écriture échoue."""
    nom = f"{uuid.uuid4().hex}.bin"
    try:
        DOSSIER.mkdir(exist_ok=True)
        (DOSSIER / nom).write_bytes(visage._coffre().encrypt(photo))
    except OSError:
        logger.exception("Photo de l'alerte non enregistrée")
        return ""
    return nom


def signaler(compte, photo, request):
    """Enregistre l'alerte, puis envoie le mail en arrière-plan pour ne pas ralentir la page."""
    supprimer_vieilles_photos()
    alerte = AlerteVisage.objects.create(
        utilisateur=compte, photo=enregistrer_photo(photo), adresse_ip=request.META.get("REMOTE_ADDR") or None,
        navigateur=request.META.get("HTTP_USER_AGENT", "")[:200],
        mail=AlerteVisage.Mail.ATTENTE if mail_configure() else AlerteVisage.Mail.NON_CONFIGURE,
    )
    if alerte.mail == AlerteVisage.Mail.ATTENTE:
        en_arriere_plan(_envoyer_alerte, alerte, photo, request.build_absolute_uri(reverse("comptes:alertes")))
    return alerte


def en_arriere_plan(fonction, *args):
    def executer():
        try:
            fonction(*args)
        finally:
            connection.close()
    threading.Thread(target=executer, daemon=True).start()


def _envoyer_alerte(alerte, photo, lien):
    compte = alerte.utilisateur
    texte = (
        "Bonjour,\n\n"
        f"Un visage non reconnu a essayé d'entrer sur le compte de {compte} ({compte.email}).\n"
        "La connexion a été refusée.\n\n"
        f"Date : {timezone.localtime(alerte.date):%d/%m/%Y à %H:%M}\n"
        f"Adresse IP : {alerte.adresse_ip or 'inconnue'}\n\n"
        f"Voir la photo (connexion administrateur requise) : {lien}\n\n"
        "Ce peut aussi être la bonne personne, mal éclairée : vérifiez la photo avant d'agir.\n"
    )
    try:
        html = render_to_string("utilisateurApp/mail_alerte.html", {
            "alerte": alerte, "compte": compte, "lien": lien, "photo": ID_PHOTO if photo else ""})
        envoyer_mail(f"YALLA : visage non reconnu sur le compte de {compte}", texte, html, photo)
        etat = AlerteVisage.Mail.ENVOYE
    except Exception:
        logger.exception("Mail d'alerte non envoyé")
        etat = AlerteVisage.Mail.ECHEC
    AlerteVisage.objects.filter(pk=alerte.pk).update(mail=etat)
