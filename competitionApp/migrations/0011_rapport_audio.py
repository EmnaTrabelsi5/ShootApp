from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("competitionApp", "0010_conversation_tactique"),
    ]

    operations = [
        migrations.AddField(
            model_name="rapportanalyseia",
            name="audio",
            field=models.FileField(
                blank=True,
                help_text="Lecture du rapport en MP3 (voix Edge-TTS), créée une fois avec le rapport",
                upload_to="rapports_ia/",
            ),
        ),
    ]
