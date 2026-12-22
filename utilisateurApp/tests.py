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
            staff_de=self.coach,  # adjoint rattaché au staff du coach principal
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
        # Entraîneur connecté : la liste complète lui est fermée, il arrive sur sa fiche (avec son adjoint)
        self.client.force_login(self.coach)
        r_liste = self.client.get(reverse("entraineur:liste"), follow=True)
        self.assertRedirects(r_liste, reverse("entraineur:detail", args=[self.coach.pk]))
        self.assertContains(r_liste, "Mounir")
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
        # La session doit rester valable à la page suivante
        self.assertEqual(self.client.get(reverse("accueil")).wsgi_request.user.pk, user.pk)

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


class DashboardEvolutionSuggestionsTests(TestCase):
    """US 4.5 / 4.6 sur le dashboard : évolution, Domicile / Extérieur, export PDF et recommandations."""

    def setUp(self):
        # Même jeu de données que DashboardCoachEtVisibiliteTests (sans relancer ses tests)
        DashboardCoachEtVisibiliteTests.setUp(self)
        # Vivier de démonstration (migration 0006) retiré pour des suggestions déterministes
        Entraineur.objects.filter(email__endswith="@staff.yalla.tn").delete()

    def _matchs(self):
        from datetime import datetime

        comp = Competition.objects.create(
            nom="Ligue Dash", type="championnat",
            date_debut=date(2026, 8, 1), date_fin=date(2027, 6, 30),
        )
        dt = lambda m, j: timezone.make_aware(datetime(2026, m, j, 17, 0))
        # Domicile : 1 victoire (3-0) ; Extérieur : 2 défaites (0-1, 1-2)
        Match.objects.create(competition=comp, equipe_domicile=self.equipe, equipe_exterieur=self.autre_equipe,
                             date_heure=dt(9, 14), score_domicile=3, score_exterieur=0, statut=Match.Statut.TERMINE)
        Match.objects.create(competition=comp, equipe_domicile=self.autre_equipe, equipe_exterieur=self.equipe,
                             date_heure=dt(10, 12), score_domicile=1, score_exterieur=0, statut=Match.Statut.TERMINE)
        Match.objects.create(competition=comp, equipe_domicile=self.autre_equipe, equipe_exterieur=self.equipe,
                             date_heure=dt(11, 9), score_domicile=2, score_exterieur=1, statut=Match.Statut.TERMINE)

    def test_calculer_evolution_domicile_exterieur_et_mois(self):
        from entraineurApp.stats import calculer_evolution_entraineur

        self._matchs()
        evo = calculer_evolution_entraineur(self.coach)
        self.assertEqual(evo["domicile"]["victoires"], 1)
        self.assertEqual(evo["domicile"]["buts_pour"], 3)
        self.assertEqual(evo["exterieur"]["defaites"], 2)
        self.assertEqual(evo["exterieur"]["buts_contre"], 3)
        self.assertEqual([m["mois"] for m in evo["mois"]], ["Sep", "Oct", "Nov"])
        self.assertEqual([m["taux_victoire"] for m in evo["mois"]], [100.0, 0.0, 0.0])

    def test_dashboard_evolution_export_et_suggestions(self):
        self._matchs()
        self.client.force_login(self.coach)
        resp = self.client.get(reverse("comptes:dashboard"))
        self.assertEqual(resp.status_code, 200)

        evo = resp.context["evolution"]
        self.assertEqual(evo["domicile"]["matchs"], 1)
        self.assertEqual(evo["exterieur"]["matchs"], 2)
        self.assertContains(resp, "Exporter le bilan PDF")
        self.assertContains(resp, "html2canvas/1.4.1")
        self.assertContains(resp, "jspdf/2.5.1")
        self.assertContains(resp, 'id="sugg-titre"')

        titres = [s["titre"] for s in resp.context["suggestions"]]
        # 2 défaites récentes → renforcer le staff ; postes clés manquants (Bilel couvre le poste d'adjoint)
        self.assertIn("Forme en baisse : renforcer le staff", titres)
        self.assertIn("Poste à pourvoir : Entraîneur des Gardiens", titres)
        self.assertNotIn("Poste à pourvoir : Entraîneur Adjoint", titres)
        self.assertNotIn("Aucune séance planifiée", titres)
        self.assertNotIn("Dynamique Tacticien Élite", titres)

    def test_generer_suggestions_dynamique_elite(self):
        from entraineurApp.stats import (
            calculer_performance_entraineur, calculer_score_et_rang, generer_suggestions_coach,
        )

        comp = Competition.objects.create(
            nom="Coupe Dash", type="coupe",
            date_debut=date.today() - timedelta(days=30), date_fin=date.today() + timedelta(days=30),
        )
        for d in (8, 3):
            Match.objects.create(competition=comp, equipe_domicile=self.equipe, equipe_exterieur=self.autre_equipe,
                                 date_heure=timezone.now() - timedelta(days=d), score_domicile=2,
                                 score_exterieur=0, statut=Match.Statut.TERMINE)
        for i in range(5):
            Entrainement.objects.create(
                entraineur=self.coach, titre=f"Tactique {i}", date=date.today() + timedelta(days=i + 1),
                heure_debut=time(9, 0), heure_fin=time(10, 30),
                type=Entrainement.Type.DEFENSE, statut=Entrainement.Statut.PLANIFIE,
            )
        perf = calculer_performance_entraineur(self.coach)
        self.assertGreaterEqual(calculer_score_et_rang(perf)["score"], 75)
        sugg = generer_suggestions_coach(self.coach, perf)
        positif = [s for s in sugg if s["niveau"] == "positif"]
        self.assertEqual(positif[0]["titre"], "Dynamique Tacticien Élite")
        self.assertFalse(any(s["titre"].startswith("Forme en baisse") for s in sugg))

    def test_direction_sans_suggestions_sur_le_dashboard(self):
        self._matchs()
        self.client.force_login(self.president)
        resp = self.client.get(reverse("comptes:dashboard") + f"?coach_id={self.coach.pk}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["suggestions"], [])
        self.assertNotContains(resp, 'id="sugg-titre"')
        # L'évolution reste visible pour la direction
        self.assertContains(resp, "Exporter le bilan PDF")


class DroitsAccesTests(TestCase):
    """Droits d'accès centralisés (utilisateurApp/roles.py) appliqués aux modules Joueurs, Séances,
    Scouting et Entraîneurs."""

    def setUp(self):
        from joueurApp.models import Joueur
        from scoutApp.models import Scout
        from staffApp.models import Staff
        from training.models import Seance

        self.ca = Equipe.objects.create(nom="Club Africain Acces", ville="Tunis")
        self.est = Equipe.objects.create(nom="Esperance Acces", ville="Tunis")
        self.admin = Utilisateur.objects.create_superuser(
            email="admin-acces@yalla.tn", password="Password123!", nom="Admin", prenom="Acces")
        self.president = Utilisateur.objects.create_user(
            email="pres-acces@yalla.tn", password="Password123!", nom="Pres", prenom="Acces",
            role=Utilisateur.Role.PRESIDENT)
        self.coach_ca = Entraineur.objects.create(
            email="coach-ca@yalla.tn", nom="Gharbi", prenom="Mehdi",
            type=Entraineur.TypeEntraineur.PRINCIPAL, equipe=self.ca)
        self.adjoint_ca = Entraineur.objects.create(
            email="adjoint-ca@yalla.tn", nom="Kammoun", prenom="Bilel",
            type=Entraineur.TypeEntraineur.ADJOINT, staff_de=self.coach_ca)
        self.coach_est = Entraineur.objects.create(
            email="coach-est@yalla.tn", nom="Chaabani", prenom="Nabil",
            type=Entraineur.TypeEntraineur.PRINCIPAL, equipe=self.est)
        self.joueur_ca = Joueur.objects.create(
            email="joueur-ca@yalla.tn", nom="Ben Khaled", prenom="Mokhtar", poste="MIL",
            numero_maillot=8, equipe=self.ca)
        self.joueur_est = Joueur.objects.create(
            email="joueur-est@yalla.tn", nom="Ben Romdhane", prenom="Elyes", poste="ATT",
            numero_maillot=9, equipe=self.est)
        self.staff_ca = Staff.objects.create(email="staff-ca@yalla.tn", nom="Khelifi", prenom="Ines")
        self.ca.staff.add(self.staff_ca)
        self.scout = Scout.objects.create(email="scout-acces@yalla.tn", nom="Amri", prenom="Youssef",
                                          specialite_scout="Milieux")
        demain = date.today() + timedelta(days=1)
        self.seance_ca = Seance.objects.create(date=demain, titre="Seance CA", equipe=self.ca)
        self.seance_est = Seance.objects.create(date=demain, titre="Seance EST", equipe=self.est)
        self.seance_commune = Seance.objects.create(date=demain, titre="Seance commune")

    def _noms_joueurs(self, user):
        self.client.force_login(user)
        r = self.client.get(reverse("joueurs:liste"))
        self.assertEqual(r.status_code, 200)
        return {j.prenom for j in r.context["joueurs"]}

    # ---------- Joueurs ----------
    def test_entraineur_ne_voit_que_les_joueurs_de_son_equipe(self):
        self.assertIn("Mokhtar", self._noms_joueurs(self.coach_ca))
        self.assertNotIn("Elyes", self._noms_joueurs(self.coach_ca))
        # l'adjoint du coach du Club Africain voit aussi l'effectif du Club Africain
        self.assertEqual(self._noms_joueurs(self.adjoint_ca) & {"Mokhtar", "Elyes"}, {"Mokhtar"})
        self.assertEqual(self._noms_joueurs(self.coach_est) & {"Mokhtar", "Elyes"}, {"Elyes"})
        # la direction voit tout
        self.assertTrue({"Mokhtar", "Elyes"} <= self._noms_joueurs(self.admin))

    def test_entraineur_ne_modifie_pas_un_joueur_d_une_autre_equipe(self):
        self.client.force_login(self.coach_ca)
        r = self.client.get(reverse("joueurs:modifier", args=[self.joueur_est.pk]))
        self.assertEqual(r.status_code, 404)
        r = self.client.post(reverse("joueurs:supprimer", args=[self.joueur_est.pk]))
        self.assertEqual(r.status_code, 404)
        self.assertTrue(type(self.joueur_est).objects.filter(pk=self.joueur_est.pk).exists())
        # formulaire : seule son équipe est proposée
        r = self.client.get(reverse("joueurs:liste"))
        self.assertEqual(list(r.context["form"].fields["equipe"].queryset), [self.ca])

    # ---------- Séances ----------
    def _detail_seance(self, user, seance):
        self.client.force_login(user)
        return self.client.get(reverse("seances:seance_detail", args=[seance.pk])).status_code

    def test_seances_visibles_par_le_club_seulement(self):
        for user in (self.coach_ca, self.adjoint_ca, self.joueur_ca, self.staff_ca):
            self.assertEqual(self._detail_seance(user, self.seance_ca), 200)
            self.assertEqual(self._detail_seance(user, self.seance_commune), 200)
            self.assertEqual(self._detail_seance(user, self.seance_est), 404)
        self.assertEqual(self._detail_seance(self.admin, self.seance_est), 200)
        # le scout n'a pas accès au planning
        self.client.force_login(self.scout)
        self.assertEqual(self.client.get(reverse("seances:planning")).status_code, 302)

    def test_seules_les_entraineurs_et_l_admin_modifient(self):
        from training.models import Seance

        # joueur et staff : lecture seule
        for user in (self.joueur_ca, self.staff_ca):
            self.client.force_login(user)
            r = self.client.post(reverse("seances:seance_supprimer", args=[self.seance_ca.pk]))
            self.assertEqual(r.status_code, 403)
            r = self.client.post(reverse("seances:planifier"), {})
            self.assertEqual(r.status_code, 403)
        # coach de l'autre club : la séance lui est invisible
        self.client.force_login(self.coach_est)
        self.assertEqual(self.client.post(reverse("seances:seance_supprimer", args=[self.seance_ca.pk])).status_code, 404)
        # coach du club : peut supprimer
        self.client.force_login(self.coach_ca)
        self.assertEqual(self.client.post(reverse("seances:seance_supprimer", args=[self.seance_ca.pk])).status_code, 200)
        self.assertFalse(Seance.objects.filter(pk=self.seance_ca.pk).exists())
        # admin : peut tout supprimer
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(reverse("seances:seance_supprimer", args=[self.seance_est.pk])).status_code, 200)

    def test_planning_masque_les_actions_et_la_convocation_hors_equipe(self):
        self.client.force_login(self.joueur_ca)
        r = self.client.get(reverse("seances:planning"))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.context["peut_planifier"])
        self.assertNotContains(r, "data-planifier")          # aucun bouton Planifier / Ajouter
        self.assertNotContains(r, "data-modifier")
        self.assertEqual(r.context["joueurs_data"], [])      # pas de liste de convocation

        self.client.force_login(self.coach_ca)
        r = self.client.get(reverse("seances:planning"))
        self.assertTrue(r.context["peut_planifier"])
        ids = {j["id"] for j in r.context["joueurs_data"]}
        self.assertIn(self.joueur_ca.pk, ids)
        self.assertNotIn(self.joueur_est.pk, ids)

    def test_equipe_de_la_seance_vient_du_coach(self):
        from utilisateurApp.roles import equipe_de_l_entraineur

        self.assertEqual(equipe_de_l_entraineur(self.coach_ca), self.ca)
        self.assertEqual(equipe_de_l_entraineur(self.adjoint_ca), self.ca)   # via son coach principal
        self.assertIsNone(equipe_de_l_entraineur(self.joueur_ca))

    # ---------- Scouting ----------
    def test_scouting_protege(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("scoutApp:scout-list")).status_code, 302)
        self.client.force_login(self.joueur_ca)
        self.assertRedirects(self.client.get(reverse("scoutApp:scout-list")), reverse("accueil"),
                             fetch_redirect_response=False)
        self.client.force_login(self.scout)
        self.assertEqual(self.client.get(reverse("scoutApp:scout-list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("scoutApp:rapport-create")).status_code, 200)
        self.client.force_login(self.coach_ca)
        self.assertEqual(self.client.get(reverse("scoutApp:scout-list")).status_code, 200)   # lecture
        self.assertEqual(self.client.get(reverse("scoutApp:rapport-create")).status_code, 302)  # pas de saisie

    # ---------- Entraîneurs + menu ----------
    def test_liste_entraineurs_admin_et_president(self):
        for user in (self.admin, self.president):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("entraineur:liste")).status_code, 200)
        self.client.force_login(self.coach_ca)
        self.assertRedirects(self.client.get(reverse("entraineur:liste")),
                             reverse("entraineur:detail", args=[self.coach_ca.pk]))
        self.client.force_login(self.joueur_ca)
        self.assertEqual(self.client.get(reverse("entraineur:liste")).status_code, 302)

    def test_menu_selon_le_role(self):
        self.client.force_login(self.joueur_ca)
        html = self.client.get(reverse("joueurs:liste")).content.decode()
        self.assertIn(f'href="{reverse("seances:planning")}"', html)
        self.assertNotIn(f'href="{reverse("scoutApp:scout-list")}"', html)
        self.assertNotIn(f'href="{reverse("entraineur:liste")}"', html)

        self.client.force_login(self.scout)
        html = self.client.get(reverse("joueurs:liste")).content.decode()
        self.assertIn(f'href="{reverse("scoutApp:scout-list")}"', html)
        self.assertNotIn(f'href="{reverse("seances:planning")}"', html)
