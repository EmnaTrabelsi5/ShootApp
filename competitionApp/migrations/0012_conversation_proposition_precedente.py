from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("competitionApp", "0011_rapport_audio"),
    ]

    operations = [
        migrations.AddField(
            model_name="conversationtactique",
            name="proposition_precedente",
            field=models.JSONField(
                blank=True, null=True,
                help_text="Équipe avant la dernière réponse de l'IA, pour surligner les changements",
            ),
        ),
        migrations.AlterField(
            model_name="conversationtactique",
            name="proposition",
            field=models.JSONField(help_text="dispositif, titulaires, banc, plan_de_jeu, points_attention, raisons"),
        ),
    ]
