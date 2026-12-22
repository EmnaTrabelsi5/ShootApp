import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("entraineurApp", "0010_bilania"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ComparaisonIA",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("contenu", models.JSONField(help_text="resume, atouts_a, atouts_b, recommandation")),
                ("source", models.CharField(choices=[("gemini", "IA Gemini"), ("secours", "Analyse automatique (sans IA)")], default="gemini", max_length=10)),
                ("cree_le", models.DateTimeField(default=django.utils.timezone.now)),
                ("coach_a", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="+", to="entraineurApp.entraineur")),
                ("coach_b", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="+", to="entraineurApp.entraineur")),
                ("cree_par", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "verbose_name": "comparaison IA",
                "verbose_name_plural": "comparaisons IA",
                "ordering": ["-cree_le"],
            },
        ),
    ]
