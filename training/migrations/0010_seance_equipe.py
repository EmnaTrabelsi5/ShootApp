"""Rattache chaque séance à l'équipe de l'entraîneur qui la planifie (droits d'accès par club).

Les séances existantes reçoivent l'équipe de leurs joueurs convoqués quand ils sont tous
dans la même équipe ; sinon elles restent communes (équipe vide).
"""
import django.db.models.deletion
from django.db import migrations, models


def deduire_equipe(apps, schema_editor):
    Seance = apps.get_model("training", "Seance")
    Joueur = apps.get_model("joueurApp", "Joueur")
    for seance in Seance.objects.filter(equipe__isnull=True):
        ids = [i for i in (seance.joueurs_ids or []) if isinstance(i, int) or str(i).isdigit()]
        if not ids:
            continue
        equipes = set(Joueur.objects.filter(pk__in=ids).values_list("equipe_id", flat=True))
        if len(equipes) == 1 and None not in equipes:
            Seance.objects.filter(pk=seance.pk).update(equipe_id=equipes.pop())


class Migration(migrations.Migration):

    dependencies = [
        ("training", "0009_tableau_tactique"),
        ("equipeApp", "0004_remove_equipe_site_web"),
        ("joueurApp", "0004_performance_performance_unique_joueur_match"),
    ]

    operations = [
        migrations.AddField(
            model_name="seance",
            name="equipe",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="seances_planning", to="equipeApp.equipe", verbose_name="Équipe",
            ),
        ),
        migrations.RunPython(deduire_equipe, migrations.RunPython.noop),
    ]
