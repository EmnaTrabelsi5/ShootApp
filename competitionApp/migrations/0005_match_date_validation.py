from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('competitionApp', '0004_competition_photo'),
    ]

    operations = [
        migrations.AddField(
            model_name='match',
            name='date_validation',
            field=models.DateTimeField(blank=True, null=True, verbose_name='date de validation'),
        ),
    ]
