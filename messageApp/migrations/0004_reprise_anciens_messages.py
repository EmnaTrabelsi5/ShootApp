"""Reprise des anciens messages (envoyeur -> recepteur) dans des conversations privées.

Chaque paire envoyeur/récepteur devient une conversation à deux. Un ancien message au statut
« LU » fait avancer la date de dernière lecture du récepteur.
"""
from django.db import migrations


def reprendre(apps, schema_editor):
    Message = apps.get_model("messageApp", "Message")
    Conversation = apps.get_model("messageApp", "Conversation")
    Participant = apps.get_model("messageApp", "ParticipantConversation")

    conversations = {}
    for m in Message.objects.filter(conversation__isnull=True).order_by("date_envoi", "id"):
        paire = tuple(sorted((m.envoyeur_id, m.recepteur_id)))
        conv = conversations.get(paire)
        if conv is None:
            conv = Conversation.objects.create(est_groupe=False, cree_par_id=m.envoyeur_id, cree_le=m.date_envoi)
            for uid in set(paire):
                Participant.objects.create(conversation=conv, utilisateur_id=uid, rejoint_le=m.date_envoi)
            conversations[paire] = conv
        m.conversation = conv
        m.auteur_id = m.envoyeur_id
        m.texte = m.contenu
        m.cree_le = m.modifie_le = m.date_envoi
        m.save()
        conv.dernier_message_le = m.date_envoi
        conv.save(update_fields=["dernier_message_le"])
        # L'envoyeur a forcément lu son propre message ; le récepteur seulement si statut LU
        Participant.objects.filter(conversation=conv, utilisateur_id=m.envoyeur_id).update(derniere_lecture=m.date_envoi)
        if m.statut == "LU":
            Participant.objects.filter(conversation=conv, utilisateur_id=m.recepteur_id).update(derniere_lecture=m.date_envoi)


class Migration(migrations.Migration):

    dependencies = [("messageApp", "0003_messagerie_modeles")]

    operations = [migrations.RunPython(reprendre, migrations.RunPython.noop)]
