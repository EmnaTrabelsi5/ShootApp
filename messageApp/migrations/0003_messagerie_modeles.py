"""Messagerie : nouveaux modèles et nouveaux champs de Message (encore facultatifs)."""
import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

import messageApp.models


class Migration(migrations.Migration):

    dependencies = [
        ("messageApp", "0002_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Conversation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("est_groupe", models.BooleanField(default=False)),
                ("nom", models.CharField(blank=True, max_length=80)),
                ("cree_le", models.DateTimeField(default=django.utils.timezone.now)),
                ("dernier_message_le", models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ("cree_par", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="conversations_creees", to=settings.AUTH_USER_MODEL)),
            ],
            options={"verbose_name": "conversation", "ordering": ["-dernier_message_le"]},
        ),
        migrations.CreateModel(
            name="ParticipantConversation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("rejoint_le", models.DateTimeField(default=django.utils.timezone.now)),
                ("derniere_lecture", models.DateTimeField(blank=True, null=True)),
                ("sourdine", models.BooleanField(default=False)),
                ("ecrit_le", models.DateTimeField(blank=True, null=True)),
                ("conversation", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="participants", to="messageApp.conversation")),
                ("utilisateur", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="participations", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "verbose_name": "participant",
                "constraints": [models.UniqueConstraint(fields=("conversation", "utilisateur"), name="participant_unique")],
            },
        ),
        migrations.AddField(
            model_name="conversation",
            name="membres",
            field=models.ManyToManyField(related_name="conversations", through="messageApp.ParticipantConversation", to=settings.AUTH_USER_MODEL),
        ),
        migrations.CreateModel(
            name="Presence",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("derniere_activite", models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ("utilisateur", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="presence", to=settings.AUTH_USER_MODEL)),
            ],
            options={"verbose_name": "présence"},
        ),
        # Nouveaux champs de Message (conversation et auteur restent facultatifs le temps de la reprise)
        migrations.AddField(
            model_name="message",
            name="conversation",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name="messages", to="messageApp.conversation"),
        ),
        migrations.AddField(
            model_name="message",
            name="auteur",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name="messages_ecrits", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(model_name="message", name="texte", field=models.TextField(blank=True)),
        migrations.AddField(
            model_name="message",
            name="piece_jointe",
            field=models.FileField(blank=True, max_length=255, upload_to=messageApp.models.chemin_piece_jointe),
        ),
        migrations.AddField(
            model_name="message",
            name="reponse_a",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="reponses", to="messageApp.message"),
        ),
        migrations.AddField(model_name="message", name="supprime", field=models.BooleanField(default=False)),
        migrations.AddField(
            model_name="message",
            name="cree_le",
            field=models.DateTimeField(db_index=True, default=django.utils.timezone.now),
        ),
        migrations.AddField(
            model_name="message",
            name="modifie_le",
            field=models.DateTimeField(db_index=True, default=django.utils.timezone.now),
        ),
        migrations.CreateModel(
            name="Reaction",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("emoji", models.CharField(max_length=8)),
                ("cree_le", models.DateTimeField(default=django.utils.timezone.now)),
                ("message", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="reactions", to="messageApp.message")),
                ("utilisateur", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="reactions_messages", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "verbose_name": "réaction",
                "constraints": [models.UniqueConstraint(fields=("message", "utilisateur"), name="reaction_unique")],
            },
        ),
    ]
