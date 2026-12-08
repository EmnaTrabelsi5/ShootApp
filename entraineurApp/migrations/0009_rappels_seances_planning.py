"""
Les rappels e-mail portent désormais sur les séances du planning (training.Seance) :
- retire les champs de rappel ajoutés aux entraînements des coachs (0008) ;
- crée le journal RappelSeance (aucune modification de training/) ;
- supprime les entraînements de test « Séance test · rappel e-mail » créés par preparer_test_rappel.
"""
import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models

TITRE_TEST = "Séance test · rappel e-mail"


def supprimer_entrainements_test(apps, schema_editor):
    apps.get_model("entraineurApp", "Entrainement").objects.filter(titre=TITRE_TEST).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("entraineurApp", "0008_entrainement_rappel_email"),
        ("training", "0009_tableau_tactique"),
    ]

    operations = [
        migrations.RunPython(supprimer_entrainements_test, migrations.RunPython.noop),
        migrations.RemoveField(model_name="entrainement", name="rappel_envoye_le"),
        migrations.RemoveField(model_name="entrainement", name="rappel_destinataires"),
        migrations.CreateModel(
            name="RappelSeance",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("envoye_le", models.DateTimeField(default=django.utils.timezone.now)),
                ("destinataires", models.PositiveSmallIntegerField(default=0)),
                ("debut_prevu", models.DateTimeField(help_text="Début de la séance au moment de l'envoi")),
                ("seance", models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="rappel_email",
                    to="training.seance",
                )),
            ],
            options={
                "verbose_name": "rappel e-mail de séance",
                "verbose_name_plural": "rappels e-mail de séance",
            },
        ),
    ]
