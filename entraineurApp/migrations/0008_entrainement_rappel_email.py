from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("entraineurApp", "0007_adjoints_libres"),
    ]

    operations = [
        migrations.AddField(
            model_name="entrainement",
            name="rappel_envoye_le",
            field=models.DateTimeField(blank=True, null=True, verbose_name="rappel e-mail envoyé le"),
        ),
        migrations.AddField(
            model_name="entrainement",
            name="rappel_destinataires",
            field=models.PositiveSmallIntegerField(default=0, verbose_name="joueurs notifiés"),
        ),
    ]
