"""Messagerie interne YALLA : conversations privées et de groupe entre les comptes du club."""
import os
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

EMOJIS_REACTION = ["❤️", "😂", "😮", "😢", "👍", "🔥"]
EXTENSIONS_IMAGE = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
EN_LIGNE_SECONDES = 120  # actif il y a moins de 2 min = « en ligne »
ECRIT_SECONDES = 6  # « en train d'écrire… » affiché pendant 6 s après la dernière frappe


def chemin_piece_jointe(instance, nom_fichier):
    """Dossier aléatoire : le fichier n'est servi que par la vue protégée messagerie:fichier."""
    return f"messages/{timezone.now():%Y/%m}/{uuid.uuid4().hex}/{os.path.basename(nom_fichier)}"


class Conversation(models.Model):
    est_groupe = models.BooleanField(default=False)
    nom = models.CharField(max_length=80, blank=True)
    cree_par = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="conversations_creees",
    )
    cree_le = models.DateTimeField(default=timezone.now)
    # Date du dernier message : sert à trier la liste des conversations
    dernier_message_le = models.DateTimeField(default=timezone.now, db_index=True)
    membres = models.ManyToManyField(
        settings.AUTH_USER_MODEL, through="ParticipantConversation", related_name="conversations"
    )

    class Meta:
        verbose_name = "conversation"
        ordering = ["-dernier_message_le"]

    def __str__(self):
        if self.est_groupe:
            return self.nom or f"Groupe {self.pk}"
        return " · ".join(str(u) for u in self.membres.all()[:2]) or f"Conversation {self.pk}"


class ParticipantConversation(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="participants")
    utilisateur = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="participations"
    )
    rejoint_le = models.DateTimeField(default=timezone.now)
    derniere_lecture = models.DateTimeField(null=True, blank=True)
    sourdine = models.BooleanField(default=False)
    ecrit_le = models.DateTimeField(null=True, blank=True)  # dernière frappe (indicateur « écrit… »)

    class Meta:
        verbose_name = "participant"
        constraints = [
            models.UniqueConstraint(fields=["conversation", "utilisateur"], name="participant_unique")
        ]

    def __str__(self):
        return f"{self.utilisateur} dans {self.conversation_id}"


class Message(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    auteur = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="messages_ecrits"
    )
    texte = models.TextField(blank=True)
    piece_jointe = models.FileField(upload_to=chemin_piece_jointe, blank=True, max_length=255)
    reponse_a = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="reponses"
    )
    supprime = models.BooleanField(default=False)
    cree_le = models.DateTimeField(default=timezone.now, db_index=True)
    # Changé à chaque suppression ou réaction : le polling récupère ce qui a bougé
    modifie_le = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "message"
        ordering = ["cree_le", "id"]

    def __str__(self):
        return f"{self.auteur} : {self.apercu()}"

    @property
    def nom_fichier(self):
        return os.path.basename(self.piece_jointe.name) if self.piece_jointe else ""

    @property
    def est_image(self):
        return os.path.splitext(self.nom_fichier)[1].lower() in EXTENSIONS_IMAGE

    def apercu(self, longueur=60):
        if self.supprime:
            return "Message supprimé"
        if self.texte:
            texte = " ".join(self.texte.split())
            return texte if len(texte) <= longueur else texte[: longueur - 1] + "…"
        if self.piece_jointe:
            return "📷 Photo" if self.est_image else f"📎 {self.nom_fichier}"
        return ""

    def toucher(self):
        self.modifie_le = timezone.now()
        self.save(update_fields=["modifie_le"])


class Reaction(models.Model):
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="reactions")
    utilisateur = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reactions_messages"
    )
    emoji = models.CharField(max_length=8)
    cree_le = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "réaction"
        constraints = [
            models.UniqueConstraint(fields=["message", "utilisateur"], name="reaction_unique")
        ]

    def __str__(self):
        return f"{self.emoji} de {self.utilisateur}"


class Presence(models.Model):
    """Dernière activité d'un utilisateur (mise à jour par le middleware et le polling)."""

    utilisateur = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="presence"
    )
    derniere_activite = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "présence"

    def __str__(self):
        return f"{self.utilisateur} ({self.derniere_activite:%d/%m %H:%M})"
