"""Fin de la reprise : suppression des anciens champs, conversation et auteur deviennent obligatoires."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("messageApp", "0004_reprise_anciens_messages"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveField(model_name="message", name="envoyeur"),
        migrations.RemoveField(model_name="message", name="recepteur"),
        migrations.RemoveField(model_name="message", name="contenu"),
        migrations.RemoveField(model_name="message", name="date_envoi"),
        migrations.RemoveField(model_name="message", name="statut"),
        migrations.AlterField(
            model_name="message",
            name="conversation",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="messages", to="messageApp.conversation"),
        ),
        migrations.AlterField(
            model_name="message",
            name="auteur",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="messages_ecrits", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AlterModelOptions(
            name="message",
            options={"ordering": ["cree_le", "id"], "verbose_name": "message"},
        ),
    ]
