from django.contrib import admin

from .models import Conversation, Message, ParticipantConversation, Presence, Reaction


class ParticipantInline(admin.TabularInline):
    model = ParticipantConversation
    extra = 0
    raw_id_fields = ["utilisateur"]


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("__str__", "est_groupe", "dernier_message_le")
    list_filter = ("est_groupe",)
    inlines = [ParticipantInline]


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("auteur", "conversation", "apercu", "supprime", "cree_le")
    list_filter = ("supprime",)
    search_fields = ("texte", "auteur__nom", "auteur__prenom")
    raw_id_fields = ("conversation", "reponse_a")


admin.site.register(Reaction)
admin.site.register(Presence)
