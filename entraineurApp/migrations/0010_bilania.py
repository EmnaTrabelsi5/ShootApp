import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("entraineurApp", "0009_rappels_seances_planning"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="BilanIA",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("contenu", models.JSONField(help_text="resume, points_forts, points_faibles, conseils, objectif")),
                ("source", models.CharField(choices=[("gemini", "IA Gemini"), ("secours", "Analyse automatique (sans IA)")], default="gemini", max_length=10)),
                ("score_au_moment", models.PositiveSmallIntegerField(default=0)),
                ("cree_le", models.DateTimeField(default=django.utils.timezone.now)),
                ("cree_par", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("entraineur", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="bilans_ia", to="entraineurApp.entraineur")),
            ],
            options={
                "verbose_name": "bilan IA",
                "verbose_name_plural": "bilans IA",
                "ordering": ["-cree_le"],
            },
        ),
    ]
