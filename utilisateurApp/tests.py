from datetime import date, time, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from competitionApp.models import Competition, Match
from entraineurApp.models import Entrainement, Entraineur
from entraineurApp.stats import calculer_performance_entraineur
from equipeApp.models import Equipe
from .models import Utilisateur


class DashboardPerformanceTests(TestCase):
    def setUp(self):
        self.equipe = Equipe.objects.create(nom="OCK Test", ville="Kerkennah")
        self.adversaire = Equipe.objects.create(nom="Club Sfax", ville="Sfax")

        self.admin = Utilisateur.objects.create_superuser(
            email="admin-dash@yalla.tn",
            password="Password123!",
            nom="Admin",
            prenom="Yalla",
        )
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

    def test_permissions_dashboard(self):
        url = reverse("comptes:dashboard")

        # Anonyme -> redirection login
        self.assertEqual(self.client.get(url).status_code, 302)

        # Joueur -> refusé / redirigé
        self.client.force_login(self.joueur)
        self.assertEqual(self.client.get(url).status_code, 302)

        # Entraîneur -> accès 200 OK avec ses stats
        self.client.force_login(self.coach)
        r_coach = self.client.get(url)
        self.assertEqual(r_coach.status_code, 200)
        self.assertContains(r_coach, "Taux de victoire")
        self.assertContains(r_coach, "Mounir Farhat")

        # Président -> accès 200 OK avec comparateur
        self.client.force_login(self.president)
        r_pres = self.client.get(url)
        self.assertEqual(r_pres.status_code, 200)
        self.assertContains(r_pres, "Comparateur de performance")

    def test_calcul_taux_victoire_et_seances_planifiees(self):
        # Sans match : 0% sans division par zéro
        perf_vide = calculer_performance_entraineur(self.coach)
        self.assertEqual(perf_vide["matchs_joues"], 0)
        self.assertEqual(perf_vide["taux_victoire"], 0.0)
        self.assertEqual(perf_vide["seances_coach_planifiees"], 0)

        comp = Competition.objects.create(
            nom="Ligue 2",
            type="championnat",
            date_debut=date.today() - timedelta(days=30),
            date_fin=date.today() + timedelta(days=90),
        )
        now = timezone.now()

        # 2 victoires, 1 nul, 1 défaite => 50.0% de victoires, 7 pts / 4 matchs = 1.75 PPM
        Match.objects.create(
            competition=comp,
            equipe_domicile=self.equipe,
            equipe_exterieur=self.adversaire,
            date_heure=now - timedelta(days=14),
            score_domicile=2,
            score_exterieur=0,
            statut=Match.Statut.TERMINE,
        )
        Match.objects.create(
            competition=comp,
            equipe_domicile=self.adversaire,
            equipe_exterieur=self.equipe,
            date_heure=now - timedelta(days=10),
            score_domicile=1,
            score_exterieur=3,
            statut=Match.Statut.TERMINE,
        )
        Match.objects.create(
            competition=comp,
            equipe_domicile=self.equipe,
            equipe_exterieur=self.adversaire,
            date_heure=now - timedelta(days=7),
            score_domicile=1,
            score_exterieur=1,
            statut=Match.Statut.TERMINE,
        )
        Match.objects.create(
            competition=comp,
            equipe_domicile=self.adversaire,
            equipe_exterieur=self.equipe,
            date_heure=now - timedelta(days=3),
            score_domicile=2,
            score_exterieur=0,
            statut=Match.Statut.TERMINE,
        )
        # 1 match programmé à venir (ne doit pas compter dans matchs_joues)
        Match.objects.create(
            competition=comp,
            equipe_domicile=self.equipe,
            equipe_exterieur=self.adversaire,
            date_heure=now + timedelta(days=5),
            statut=Match.Statut.PROGRAMME,
        )

        # 2 séances planifiées + 1 terminée
        Entrainement.objects.create(
            entraineur=self.coach,
            titre="Tactique 4-3-3",
            date=date.today() + timedelta(days=1),
            heure_debut=time(10, 0),
            heure_fin=time(11, 30),
            type=Entrainement.Type.ATTAQUE,
            statut=Entrainement.Statut.PLANIFIE,
        )
        Entrainement.objects.create(
            entraineur=self.coach,
            titre="Bloc défensif",
            date=date.today() + timedelta(days=2),
            heure_debut=time(10, 0),
            heure_fin=time(11, 30),
            type=Entrainement.Type.DEFENSE,
            statut=Entrainement.Statut.PLANIFIE,
        )
        Entrainement.objects.create(
            entraineur=self.coach,
            titre="Récupération",
            date=date.today() - timedelta(days=2),
            heure_debut=time(9, 0),
            heure_fin=time(10, 0),
            type=Entrainement.Type.PHYSIQUE,
            statut=Entrainement.Statut.TERMINE,
        )

        perf = calculer_performance_entraineur(self.coach)
        self.assertEqual(perf["matchs_joues"], 4)
        self.assertEqual(perf["victoires"], 2)
        self.assertEqual(perf["nuls"], 1)
        self.assertEqual(perf["defaites"], 1)
        self.assertEqual(perf["taux_victoire"], 50.0)
        self.assertEqual(perf["points_par_match"], 1.75)
        self.assertEqual(perf["buts_pour"], 6)
        self.assertEqual(perf["buts_contre"], 4)
        self.assertEqual(perf["diff_buts_str"], "+2")
        self.assertEqual(perf["seances_coach_planifiees"], 2)
        self.assertEqual(perf["seances_coach_terminees"], 1)
        self.assertEqual(len(perf["matchs_a_venir"]), 1)

        # Vérifier affichage sur le dashboard
        self.client.force_login(self.coach)
        resp = self.client.get(reverse("comptes:dashboard"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "50,0%")
        self.assertContains(resp, "2 V · 1 N · 1 D")
        self.assertContains(resp, "Tactique 4-3-3")
