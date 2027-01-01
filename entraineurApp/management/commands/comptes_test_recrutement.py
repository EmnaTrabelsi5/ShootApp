"""
Crée (ou remet à zéro) 2 entraîneurs libres pour tester les demandes de recrutement.

    python manage.py comptes_test_recrutement

Comme les autres comptes de démo, le mot de passe est égal à l'identifiant :
    assistant1  (assistant1@yalla.tn)  adjoint, spécialité tactique
    assistant2  (assistant2@yalla.tn)  préparateur physique, spécialité réathlétisation

La commande est réservée au mode DEBUG. Relancée, elle libère ces 2 profils et supprime leurs demandes.
"""
import datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from entraineurApp.models import DemandeRecrutement, Entraineur

COMPTES = [
    ("assistant1", "Seif", "Ferchichi", "ADJOINT", "ADJOINT", "TACTIQUE", datetime.date(1989, 4, 11)),
    ("assistant2", "Ines", "Baccar", "PREPARATEUR_PHYSIQUE", "PREPARATEUR", "REATHLETISATION", datetime.date(1992, 9, 23)),
]


class Command(BaseCommand):
    help = "Crée ou remet à zéro 2 entraîneurs libres pour tester le recrutement."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Comptes de démo : commande réservée au mode DEBUG.")
        for ident, prenom, nom, type_, fonction, specialite, naissance in COMPTES:
            coach, _ = Entraineur.objects.get_or_create(email=f"{ident}@yalla.tn", defaults={
                "prenom": prenom, "nom": nom, "type": type_, "fonction": fonction,
                "specialite": specialite, "date_naissance": naissance})
            coach.staff_de = coach.equipe = None
            coach.is_active = True
            coach.set_password(ident)
            coach.save()
            DemandeRecrutement.objects.filter(Q(candidat=coach) | Q(demandeur=coach)).delete()
            self.stdout.write(f"{ident} : {prenom} {nom}, libre")
