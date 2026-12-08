"""
US 4.6 — Rattachement du staff technique à un coach principal + profils staff de démonstration.

- Ajoute Entraineur.staff_de (adjoint / spécialiste rattaché à un entraîneur principal).
- Crée un vivier de profils libres (n'appartenant à aucun club) : gardiens, préparateurs
  physiques, analystes vidéo, réathlétisation, préparation mentale.
- Rattache un adjoint tactique à chaque entraîneur principal ayant une équipe, pour que
  chaque club ait un staff et des recommandations pertinentes.
Les comptes créés utilisent le domaine @staff.yalla.tn (mot de passe : Staff2026!).
"""
import datetime

import django.db.models.deletion
from django.contrib.auth.hashers import make_password
from django.db import migrations, models

DOMAINE = "staff.yalla.tn"
MOT_DE_PASSE = "Staff2026!"

# (prénom, nom, type, fonction, spécialité, date de naissance, téléphone)
VIVIER_LIBRE = [
    ("Karim", "Ayari", "GARDIENS", "PREPARATEUR", "GARDIENS", datetime.date(1981, 3, 14), "+216 22 410 118"),
    ("Nizar", "Mbarki", "GARDIENS", "ADJOINT", "GARDIENS", datetime.date(1986, 9, 2), "+216 98 233 607"),
    ("Sofiene", "Ghanmi", "PREPARATEUR_PHYSIQUE", "PREPARATEUR", "PREPARATION_PHYSIQUE", datetime.date(1984, 6, 21), "+216 55 871 302"),
    ("Rania", "Ben Amor", "PREPARATEUR_PHYSIQUE", "PREPARATEUR", "REATHLETISATION", datetime.date(1990, 1, 9), "+216 24 605 991"),
    ("Yassine", "Chaouch", "ANALYSTE", "ASSISTANT_STAGIAIRE", "ANALYSE_VIDEO", datetime.date(1994, 11, 30), "+216 29 114 870"),
    ("Mariem", "Ferjani", "ANALYSTE", "COORDINATEUR", "ANALYSE_VIDEO", datetime.date(1992, 4, 17), "+216 50 337 452"),
    ("Hela", "Sassi", "PERFORMANCE", "COORDINATEUR", "PREPARATION_MENTALE", datetime.date(1988, 8, 5), "+216 21 908 664"),
]

ADJOINTS_CLUBS = [
    ("Bilel", "Kammoun"), ("Fares", "Mejri"), ("Anis", "Bouzid"), ("Slim", "Gharsalli"),
    ("Oussama", "Jebali"), ("Taha", "Rekik"), ("Malek", "Zouari"), ("Hamza", "Belhaj"),
    ("Wassim", "Trifi"), ("Seif", "Hammami"), ("Ali", "Chebbi"), ("Rami", "Kefi"),
]


def _email(prenom, nom):
    base = f"{prenom}.{nom}".lower().replace(" ", "")
    for a, b in (("é", "e"), ("è", "e"), ("ï", "i"), ("â", "a")):
        base = base.replace(a, b)
    return f"{base}@{DOMAINE}"


def creer_profils(apps, schema_editor):
    Entraineur = apps.get_model("entraineurApp", "Entraineur")
    Utilisateur = apps.get_model("utilisateurApp", "Utilisateur")
    mdp = make_password(MOT_DE_PASSE)

    for prenom, nom, type_, fonction, specialite, naissance, tel in VIVIER_LIBRE:
        email = _email(prenom, nom)
        if Utilisateur.objects.filter(email=email).exists():
            continue
        Entraineur.objects.create(
            email=email, password=mdp, role="ENTRAINEUR", prenom=prenom, nom=nom,
            date_naissance=naissance, telephone=tel,
            type=type_, fonction=fonction, specialite=specialite,
        )

    principaux = Entraineur.objects.filter(type="PRINCIPAL", equipe__isnull=False).order_by("pk")
    for i, principal in enumerate(principaux):
        if Entraineur.objects.filter(staff_de=principal).exists():
            continue
        prenom, nom = ADJOINTS_CLUBS[i % len(ADJOINTS_CLUBS)]
        email = _email(prenom, nom) if i < len(ADJOINTS_CLUBS) else f"adjoint.{principal.pk}@{DOMAINE}"
        if Utilisateur.objects.filter(email=email).exists():
            continue
        Entraineur.objects.create(
            email=email, password=mdp, role="ENTRAINEUR", prenom=prenom, nom=nom,
            date_naissance=datetime.date(1985 + i % 10, 1 + i % 12, 10),
            type="ADJOINT", fonction="ADJOINT", specialite="TACTIQUE", staff_de=principal,
        )


def supprimer_profils(apps, schema_editor):
    Utilisateur = apps.get_model("utilisateurApp", "Utilisateur")
    Utilisateur.objects.filter(email__endswith=f"@{DOMAINE}").delete()


class Migration(migrations.Migration):

    dependencies = [
        ("entraineurApp", "0005_alter_composition_options_composition_consignes_and_more"),
        ("utilisateurApp", "0002_comptes_test"),
    ]

    operations = [
        migrations.AddField(
            model_name="entraineur",
            name="staff_de",
            field=models.ForeignKey(
                blank=True,
                limit_choices_to={"type": "PRINCIPAL"},
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="staff_rattache",
                to="entraineurApp.entraineur",
                verbose_name="rattaché au coach principal",
            ),
        ),
        migrations.RunPython(creer_profils, supprimer_profils),
    ]
