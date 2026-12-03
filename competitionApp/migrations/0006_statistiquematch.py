import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('competitionApp', '0005_match_date_validation'),
        ('equipeApp', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='StatistiqueMatch',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('possession', models.PositiveSmallIntegerField(help_text='En pourcentage (0 à 100)', validators=[django.core.validators.MaxValueValidator(100)])),
                ('tirs', models.PositiveSmallIntegerField(validators=[django.core.validators.MaxValueValidator(99)])),
                ('tirs_cadres', models.PositiveSmallIntegerField(validators=[django.core.validators.MaxValueValidator(99)], verbose_name='tirs cadrés')),
                ('passes', models.PositiveSmallIntegerField(validators=[django.core.validators.MaxValueValidator(2000)])),
                ('passes_reussies', models.PositiveSmallIntegerField(validators=[django.core.validators.MaxValueValidator(2000)], verbose_name='passes réussies')),
                ('corners', models.PositiveSmallIntegerField(validators=[django.core.validators.MaxValueValidator(50)])),
                ('fautes', models.PositiveSmallIntegerField(validators=[django.core.validators.MaxValueValidator(99)])),
                ('equipe', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='statistiques_matchs', to='equipeApp.equipe')),
                ('match', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='statistiques', to='competitionApp.match')),
            ],
            options={
                'verbose_name': 'statistique de match',
                'verbose_name_plural': 'statistiques de match',
                'ordering': ['match', 'equipe'],
                'constraints': [models.UniqueConstraint(fields=('match', 'equipe'), name='statistique_unique_match_equipe')],
            },
        ),
    ]
