import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("competitionApp", "0006_statistiquematch"),
        ("entraineurApp", "0003_alter_entraineur_fonction_and_more"),
        ("equipeApp", "0004_remove_equipe_site_web"),
        ("joueurApp", "0003_numero_unique_sans_equipe"),
    ]

    operations = [
        migrations.CreateModel(
            name='Composition',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nom', models.CharField(default='Feuille de match', max_length=120)),
                ('dispositif', models.CharField(choices=[('4-3-3', '4-3-3 Attaque'), ('4-4-2', '4-4-2 Équilibré'), ('4-2-3-1', '4-2-3-1 Contrôle'), ('3-5-2', '3-5-2 Pistons'), ('5-3-2', '5-3-2 Bloc bas'), ('3-4-3', '3-4-3 Offensif')], default='4-3-3', max_length=10)),
                ('notes_tactiques', models.TextField(blank=True)),
                ('date_creation', models.DateTimeField(auto_now_add=True)),
                ('date_mise_a_jour', models.DateTimeField(auto_now=True)),
                ('capitaine', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='joueurApp.joueur')),
                ('equipe', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='compositions', to='equipeApp.equipe')),
                ('match', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='compositions', to='competitionApp.match')),
                ('tireur_coup_franc', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='joueurApp.joueur')),
                ('tireur_penalty', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='joueurApp.joueur')),
                ('entraineur', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='compositions', to='entraineurApp.entraineur')),
            ],
            options={
                'verbose_name': 'composition',
                'ordering': ['-date_mise_a_jour'],
            },
        ),
        migrations.CreateModel(
            name='JoueurComposition',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('est_titulaire', models.BooleanField(default=True)),
                ('slot_index', models.PositiveSmallIntegerField()),
                ('poste_tactique', models.CharField(blank=True, max_length=10)),
                ('position_x', models.FloatField(default=50)),
                ('position_y', models.FloatField(default=50)),
                ('composition', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='joueurs_compo', to='entraineurApp.composition')),
                ('joueur', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='compositions_jouees', to='joueurApp.joueur')),
            ],
            options={
                'verbose_name': 'joueur de composition',
                'verbose_name_plural': 'joueurs de composition',
                'ordering': ['-est_titulaire', 'slot_index'],
                'constraints': [models.UniqueConstraint(fields=('composition', 'joueur'), name='composition_joueur_unique'), models.UniqueConstraint(fields=('composition', 'est_titulaire', 'slot_index'), name='composition_slot_unique')],
            },
        ),
    ]
