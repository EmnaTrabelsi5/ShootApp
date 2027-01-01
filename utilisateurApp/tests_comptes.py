"""Tests de la gestion des comptes par l'administrateur."""
from django.test import TestCase
from django.urls import reverse

from entraineurApp.models import BilanIA, Entraineur

from .models import Utilisateur


class GestionComptesTests(TestCase):
    def setUp(self):
        self.admin = self.compte("chef", "ADMIN")
        self.superadmin = Utilisateur.objects.create_superuser("super@gc.tn", "Test2026!", nom="Super", prenom="Admin")
        self.coach = Entraineur.objects.create_user(email="coach@gc.tn", password="Test2026!", prenom="Karim", nom="Zitouni")
        BilanIA.objects.create(entraineur=self.coach, contenu={"resume": "x"})
        self.client.force_login(self.admin)

    def compte(self, nom, role):
        return Utilisateur.objects.create_user(f"{nom}@gc.tn", "Test2026!", prenom=nom, nom="Test", role=role)

    def url(self, nom, compte):
        return reverse(f"comptes:{nom}", args=[compte.pk])

    def test_liste_recherche_et_aucun_mot_de_passe(self):
        for q in ("zitouni karim", "coach@gc", f"#{self.coach.pk}"):
            page = self.client.get(reverse("comptes:gestion"), {"q": q})
            self.assertContains(page, "coach@gc.tn")
            self.assertContains(page, f"#{self.coach.pk}")
            self.assertNotContains(page, self.coach.password)
            self.assertNotContains(page, "pbkdf2")
        page = self.client.get(reverse("comptes:gestion"), {"role": "ENTRAINEUR", "etat": "suspendu"})
        self.assertEqual(page.context["page"].paginator.count, 0)

    def test_acces_reserve_a_l_admin(self):
        for role in ("PRESIDENT", "ENTRAINEUR", "STAFF", "SCOUT", "JOUEUR"):
            self.client.force_login(self.compte(role.lower(), role))
            self.assertEqual(self.client.get(reverse("comptes:gestion")).status_code, 302)
            self.client.post(self.url("supprimer", self.coach), {"confirmation": "oui"})
            self.client.post(self.url("changer_etat", self.coach), {"etat": "suspendu"})
        self.coach.refresh_from_db()
        self.assertTrue(self.coach.is_active)

    def test_suspendre_deconnecte_et_reactiver(self):
        coach = self.client_class()
        self.assertTrue(coach.login(username="coach@gc.tn", password="Test2026!"))
        self.client.post(self.url("changer_etat", self.coach), {"etat": "suspendu"})
        self.assertFalse(coach.get(reverse("accueil")).wsgi_request.user.is_authenticated)
        self.assertFalse(coach.login(username="coach@gc.tn", password="Test2026!"))
        self.client.post(self.url("changer_etat", self.coach), {"etat": "actif"})
        self.assertTrue(coach.login(username="coach@gc.tn", password="Test2026!"))

    def test_suppression_avec_confirmation(self):
        url = self.url("supprimer", self.coach)
        self.assertContains(self.client.get(url), "1 bilan IA")
        self.client.post(url)                                   # case non cochée
        self.assertTrue(Entraineur.objects.filter(pk=self.coach.pk).exists())
        self.client.post(url, {"confirmation": "oui"})
        self.assertFalse(Utilisateur.objects.filter(pk=self.coach.pk).exists())
        self.assertFalse(Entraineur.objects.filter(pk=self.coach.pk).exists())

    def test_comptes_proteges(self):
        for cible in (self.admin, self.superadmin):
            self.client.post(self.url("changer_etat", cible), {"etat": "suspendu"})
            self.client.post(self.url("supprimer", cible), {"confirmation": "oui"})
            cible.refresh_from_db()
            self.assertTrue(cible.is_active)

    def test_retour_externe_refuse(self):
        r = self.client.post(self.url("changer_etat", self.coach), {"etat": "actif", "next": "https://pirate.tn/"})
        self.assertRedirects(r, reverse("comptes:gestion"))
