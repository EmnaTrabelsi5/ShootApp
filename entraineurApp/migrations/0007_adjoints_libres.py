"""Ajoute des entraîneurs adjoints libres (sans club) au vivier de profils suggérés (@staff.yalla.tn)."""
import datetime

from django.contrib.auth.hashers import make_password
from django.db import migrations

DOMAINE = "staff.yalla.tn"
ADJOINTS_LIBRES = [
    ("Lotfi", "Hajji", "TACTIQUE", datetime.date(1979, 2, 11), "+216 23 517 640"),
    ("Imed", "Ksouri", "COUPS_DE_PIED_ARRETES", datetime.date(1983, 7, 26), "+216 97 402 315"),
    ("Sami", "Derbali", "DEVELOPPEMENT_TECHNIQUE", datetime.date(1987, 12, 3), "+216 52 660 284"),
]


def creer(apps, schema_editor):
    Entraineur = apps.get_model("entraineurApp", "Entraineur")
    Utilisateur = apps.get_model("utilisateurApp", "Utilisateur")
    mdp = make_password("Staff2026!")
    for prenom, nom, specialite, naissance, tel in ADJOINTS_LIBRES:
        email = f"{prenom}.{nom}".lower() + f"@{DOMAINE}"
        if Utilisateur.objects.filter(email=email).exists():
            continue
        Entraineur.objects.create(
            email=email, password=mdp, role="ENTRAINEUR", prenom=prenom, nom=nom,
            date_naissance=naissance, telephone=tel,
            type="ADJOINT", fonction="ADJOINT", specialite=specialite,
        )


def supprimer(apps, schema_editor):
    Utilisateur = apps.get_model("utilisateurApp", "Utilisateur")
    emails = [f"{p}.{n}".lower() + f"@{DOMAINE}" for p, n, *_ in ADJOINTS_LIBRES]
    Utilisateur.objects.filter(email__in=emails).delete()


class Migration(migrations.Migration):
    dependencies = [("entraineurApp", "0006_entraineur_staff_de_profils_staff")]
    operations = [migrations.RunPython(creer, supprimer)]
