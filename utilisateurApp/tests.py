from datetime import date, time, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from competitionApp.models import Competition, Match
from entraineurApp.models import Entrainement, Entraineur
from entraineurApp.stats import calculer_performance_entraineur
from equipeApp.models import Equipe
from .models import Utilisateur


class DashboardCoachEtVisibiliteTests(TestCase):
    def setUp(self):
        self.equipe = Equipe.objects.create(nom="OCK Test", ville="Kerkennah")
        self.autre_equipe = Equipe.objects.create(nom="Club Rival", ville="Tunis")

        self.president = Utilisateur.objects.create_user(
            email="pres-dash@yalla.tn",
            password="Password123!",
            nom="President",
            prenom="Hedi",
            role=Utilisateur.Role.PRESIDENT,
        )
        self.joueur = Utilisateur.objects.create_user(
            email="joueur-dash@yalla.tn",
            password="Password123!",
            nom="Joueur",
            prenom="Sami",
            role=Utilisateur.Role.JOUEUR,
        )
        self.coach = Entraineur.objects.create(
            email="coach-dash@yalla.tn",
            nom="Farhat",
            prenom="Mounir",
            type=Entraineur.TypeEntraineur.PRINCIPAL,
            fonction=Entraineur.Fonction.PRINCIPAL,
            equipe=self.equipe,
        )
        self.coach.set_password("Password123!")
        self.coach.save()

        self.adjoint = Entraineur.objects.create(
            email="adjoint-dash@yalla.tn",
            nom="Adjoint",
            prenom="Bilel",
            type=Entraineur.TypeEntraineur.ADJOINT,
            fonction=Entraineur.Fonction.ADJOINT,
            equipe=None,
        )
        self.coach_rival = Entraineur.objects.create(
            email="rival-dash@yalla.tn",
            nom="Rival",
            prenom="Kamel",
            type=Entraineur.TypeEntraineur.PRINCIPAL,
            fonction=Entraineur.Fonction.PRINCIPAL,
            equipe=self.autre_equipe,
        )

    def test_permissions_dashboard(self):
        url = reverse("comptes:dashboard")
        self.assertEqual(self.client.get(url).status_code, 302)

        self.client.force_login(self.joueur)
        self.assertEqual(self.client.get(url).status_code, 302)

        self.client.force_login(self.coach)
        r_coach = self.client.get(url)
        self.assertEqual(r_coach.status_code, 200)
        self.assertContains(r_coach, "Victoires &amp; Défaites")
        self.assertContains(r_coach, "Bilel Adjoint")
        self.assertNotContains(r_coach, "Kamel Rival")

        self.client.force_login(self.president)
        r_pres = self.client.get(url)
        self.assertEqual(r_pres.status_code, 200)
        self.assertContains(r_pres, "Comparateur de performance")

    def test_visibilite_adjoints_et_equipe_dans_liste_et_detail(self):
        # Entraîneur connecté : voit lui-même + adjoint, mais pas le coach principal rival
        self.client.force_login(self.coach)
        r_liste = self.client.get(reverse("entraineur:liste"))
        self.assertEqual(r_liste.status_code, 200)
        self.assertContains(r_liste, "Mounir Farhat")
        self.assertContains(r_liste, "Bilel Adjoint")
        self.assertNotContains(r_liste, "Kamel Rival")

        # Accès direct à la fiche de l'adjoint -> 200 OK
        r_adj = self.client.get(reverse("entraineur:detail", args=[self.adjoint.pk]))
        self.assertEqual(r_adj.status_code, 200)

        # Accès direct à la fiche du coach rival -> bloqué / redirigé
        r_riv = self.client.get(reverse("entraineur:detail", args=[self.coach_rival.pk]))
        self.assertEqual(r_riv.status_code, 302)

        # Président : voit tout le monde
        self.client.force_login(self.president)
        r_pres_liste = self.client.get(reverse("entraineur:liste"))
        self.assertContains(r_pres_liste, "Kamel Rival")

    def test_dashboard_victoires_defaites_et_progression(self):
        comp = Competition.objects.create(
            nom="Ligue 2",
            type="championnat",
            date_debut=date.today() - timedelta(days=30),
            date_fin=date.today() + timedelta(days=60),
        )
        now = timezone.now()
        # 2 victoires, 1 défaite => 66.7%
        Match.objects.create(
            competition=comp,
            equipe_domicile=self.equipe,
            equipe_exterieur=self.autre_equipe,
            date_heure=now - timedelta(days=10),
            score_domicile=2,
            score_exterieur=1,
            statut=Match.Statut.TERMINE,
        )
        Match.objects.create(
            competition=comp,
            equipe_domicile=self.autre_equipe,
            equipe_exterieur=self.equipe,
            date_heure=now - timedelta(days=6),
            score_domicile=0,
            score_exterieur=3,
            statut=Match.Statut.TERMINE,
        )
        Match.objects.create(
            competition=comp,
            equipe_domicile=self.equipe,
            equipe_exterieur=self.autre_equipe,
            date_heure=now - timedelta(days=2),
            score_domicile=0,
            score_exterieur=2,
            statut=Match.Statut.TERMINE,
        )

        # Séances pour l'adjoint (4 => score 50/100 Confirmé)
        for i in range(4):
            Entrainement.objects.create(
                entraineur=self.adjoint,
                titre=f"Atelier {i}",
                date=date.today() + timedelta(days=i + 1),
                heure_debut=time(10, 0),
                heure_fin=time(11, 30),
                type=Entrainement.Type.PHYSIQUE,
                statut=Entrainement.Statut.PLANIFIE,
            )

        perf = calculer_performance_entraineur(self.coach)
        self.assertEqual(perf["victoires"], 2)
        self.assertEqual(perf["defaites"], 1)
        self.assertEqual(perf["taux_victoire"], 66.7)

        self.client.force_login(self.coach)
        resp = self.client.get(reverse("comptes:dashboard"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "2V · 1D")
        self.assertContains(resp, "66,7%")
        self.assertContains(resp, "Bilel Adjoint")
        self.assertContains(resp, "Confirmé")



class InscriptionTests(TestCase):
    def test_inscription_valide_connecte_et_redirige(self):
        resp = self.client.post(
            reverse("comptes:inscription"),
            data={
                "prenom": "Youssef",
                "nom": "Msakni",
                "email": "youssef.msakni@gmail.com",
                "telephone": "+216 22 333 444",
                "role": Utilisateur.Role.JOUEUR,
                "password1": "Yalla2026!",
                "password2": "Yalla2026!",
            },
        )
        self.assertEqual(resp.status_code, 302)
        user = Utilisateur.objects.get(email="youssef.msakni@gmail.com")
        self.assertEqual(user.prenom, "Youssef")
        self.assertEqual(user.role, Utilisateur.Role.JOUEUR)

    def test_inscription_refuse_email_invalide_ou_jetable(self):
        for bad_email in ["pas_un_email", "abc@test.com", "a@gmail.com", "user@yopmail.com"]:
            resp = self.client.post(
                reverse("comptes:inscription"),
                data={
                    "prenom": "Ali",
                    "nom": "Ben",
                    "email": bad_email,
                    "role": Utilisateur.Role.JOUEUR,
                    "password1": "Yalla2026!",
                    "password2": "Yalla2026!",
                },
            )
            self.assertEqual(resp.status_code, 400)
            self.assertFalse(Utilisateur.objects.filter(email=bad_email).exists())

    def test_inscription_refuse_nom_chiffres_tel_invalide_et_mdp_faible(self):
        resp = self.client.post(
            reverse("comptes:inscription"),
            data={
                "prenom": "Ali123",
                "nom": "B",
                "email": "ali.ben@yahoo.com",
                "telephone": "123",
                "role": Utilisateur.Role.ADMIN,
                "password1": "abcdefg",
                "password2": "autre123",
            },
        )
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(Utilisateur.objects.filter(email="ali.ben@yahoo.com").exists())
