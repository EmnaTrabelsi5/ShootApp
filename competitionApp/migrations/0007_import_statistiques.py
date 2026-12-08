import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('competitionApp', '0006_statistiquematch'),
        ('equipeApp', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='CorrespondanceEquipe',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('source', models.CharField(choices=[('CSV', 'Fichier CSV'), ('STATSBOMB', 'StatsBomb (événements JSON)')], max_length=20)),
                ('nom_externe', models.CharField(max_length=150, verbose_name='nom dans la source')),
                ('date_creation', models.DateTimeField(auto_now_add=True)),
                ('equipe', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='correspondances_import', to='equipeApp.equipe')),
            ],
            options={
                'verbose_name': "correspondance d'équipe",
                'verbose_name_plural': "correspondances d'équipes",
                'ordering': ['source', 'nom_externe'],
                'constraints': [models.UniqueConstraint(fields=('source', 'nom_externe'), name='correspondance_unique_source_nom')],
            },
        ),
        migrations.CreateModel(
            name='ImportStatistiques',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('source', models.CharField(choices=[('CSV', 'Fichier CSV'), ('STATSBOMB', 'StatsBomb (événements JSON)')], max_length=20)),
                ('mode', models.CharField(choices=[('FICHIER', 'Fichier envoyé'), ('DIRECT', 'Import direct depuis la source')], max_length=10)),
                ('nom_fichier', models.CharField(max_length=255, verbose_name='fichier')),
                ('reference_externe', models.CharField(blank=True, help_text='Identifiant du match dans la source (ex. match_id StatsBomb)', max_length=50)),
                ('empreinte', models.CharField(db_index=True, max_length=64)),
                ('statut', models.CharField(choices=[('BROUILLON', 'Brouillon'), ('APPLIQUE', 'Appliqué'), ('ANNULE', 'Annulé')], default='BROUILLON', max_length=10)),
                ('donnees', models.JSONField(default=dict)),
                ('avant', models.JSONField(blank=True, null=True)),
                ('avertissements', models.JSONField(blank=True, default=list)),
                ('date_creation', models.DateTimeField(auto_now_add=True)),
                ('date_application', models.DateTimeField(blank=True, null=True)),
                ('date_annulation', models.DateTimeField(blank=True, null=True)),
                ('auteur', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='imports_statistiques', to=settings.AUTH_USER_MODEL)),
                ('match', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='imports', to='competitionApp.match')),
            ],
            options={
                'verbose_name': 'import de statistiques',
                'verbose_name_plural': 'imports de statistiques',
                'ordering': ['-date_creation'],
            },
        ),
    ]
