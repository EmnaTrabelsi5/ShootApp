from datetime import timedelta
from types import SimpleNamespace

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from competitionApp.models import Competition, Match
from equipeApp.models import Equipe
from joueurApp.models import Joueur, Performance

from .forms import RapportScoutingForm, RecommandationForm, ScoutForm
from .models import RapportScouting, Recommandation, Scout
from .services import (
    collecter_candidats,
    evaluer_performances_par_joueur,
    evaluer_rapports_par_joueur,
    recommander_joueurs,
)
from utilisateurApp.models import Utilisateur



class AdminConnecteTestCase(TestCase):
    """Le scouting exige une connexion (droits d'accès) : les tests s'exécutent en administrateur."""

    def setUp(self):
        super().setUp()
        self.admin_acces = Utilisateur.objects.create_user(
            email="admin.acces.scout@yalla.tn", password="AdminAcces123!", nom="Admin", prenom="Acces",
            role=Utilisateur.Role.ADMIN,
        )
        self.client.force_login(self.admin_acces)

class ScoutCrudTests(AdminConnecteTestCase):
    def test_scout_create_and_detail(self):
        self.assertEqual(
            self.client.get(reverse("scoutApp:scout-create")).status_code,
            200,
        )
        response = self.client.post(
            reverse("scoutApp:scout-create"),
            {
                "nom": "Dupont",
                "prenom": "Alex",
                "email": "alex.dupont@example.com",
                "telephone": "",
                "password": "secure-password",
                "password_confirmation": "secure-password",
                "type": "Professionnel",
                "specialite_scout": "Attaquants",
                "is_active": True,
            },
        )

        self.assertEqual(response.status_code, 302)
        scout = Scout.objects.get(email="alex.dupont@example.com")
        self.assertEqual(scout.role, Utilisateur.Role.SCOUT)
        self.assertTrue(scout.check_password("secure-password"))

        response = self.client.get(reverse("scoutApp:scout-detail", args=[scout.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.client.get(reverse("scoutApp:scout-delete", args=[scout.pk])).status_code,
            200,
        )

        response = self.client.post(
            reverse("scoutApp:scout-update", args=[scout.pk]),
            {
                "nom": "Dupont",
                "prenom": "Alexis",
                "email": "alex.dupont@example.com",
                "telephone": "",
                "password": "",
                "password_confirmation": "",
                "type": "Professionnel",
                "specialite_scout": "Détection régionale",
                "is_active": False,
            },
        )
        self.assertEqual(response.status_code, 302)
        scout.refresh_from_db()
        self.assertEqual(scout.prenom, "Alexis")
        self.assertFalse(scout.is_active)
        self.assertTrue(scout.check_password("secure-password"))

        response = self.client.post(reverse("scoutApp:scout-delete", args=[scout.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Scout.objects.filter(pk=scout.pk).exists())


class ScoutFormValidationTests(TestCase):
    def setUp(self):
        self.data = {
            "nom": "Ben Salah",
            "prenom": "Amina",
            "date_naissance": "1987-06-15",
            "email": "AMINA@example.com",
            "telephone": "20 123 456",
            "type": "Professionnel",
            "specialite_scout": "Détection des jeunes talents",
            "password": "ScoutSecurePass2026!",
            "password_confirmation": "ScoutSecurePass2026!",
            "is_active": "on",
        }

    def test_scout_form_normalizes_valid_contact_details(self):
        form = ScoutForm(data=self.data)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["email"], "amina@example.com")
        self.assertTrue(form.cleaned_data["telephone"].startswith("+216"))

    def test_scout_form_rejects_invalid_fields_and_password_mismatch(self):
        data = {
            **self.data,
            "nom": "A",
            "email": "not-an-email",
            "telephone": "abc123",
            "date_naissance": (timezone.localdate() + timedelta(days=1)).isoformat(),
            "password_confirmation": "DifferentPassword2026!",
        }
        form = ScoutForm(data=data)
        self.assertFalse(form.is_valid())
        for field in ("nom", "email", "telephone", "date_naissance", "password_confirmation"):
            self.assertIn(field, form.errors)

        weak_password_data = {
            **self.data,
            "password": "short",
            "password_confirmation": "short",
        }
        form = ScoutForm(data=weak_password_data)
        self.assertFalse(form.is_valid())
        self.assertIn("password", form.errors)

    def test_scout_form_rejects_duplicate_email_and_invalid_photo(self):
        Utilisateur.objects.create_user(
            email="existing@example.com",
            password="ExistingSecurePass2026!",
            nom="Existing",
            prenom="User",
            role=Utilisateur.Role.ADMIN,
        )
        data = {**self.data, "email": "EXISTING@example.com"}
        form = ScoutForm(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn("email", form.errors)

        invalid_image = SimpleUploadedFile(
            "not-an-image.jpg",
            b"not an image",
            content_type="image/jpeg",
        )
        form = ScoutForm(data=self.data, files={"photo": invalid_image})
        self.assertFalse(form.is_valid())
        self.assertIn("photo", form.errors)


class RapportCrudTests(AdminConnecteTestCase):
    def setUp(self):
        super().setUp()
        self.scout = Scout.objects.create(
            nom="Scout",
            prenom="Sam",
            email="sam@example.com",
            password="unused",
            specialite_scout="Milieux",
        )
        self.scout.set_password("unused")
        self.scout.save()
        self.joueur = Joueur.objects.create(
            nom="Player",
            prenom="Pat",
            email="pat@example.com",
            password="unused",
            poste=Joueur.Poste.MILIEU,
        )
        self.joueur.set_password("unused")
        self.joueur.save()

    def test_rapport_create_and_list(self):
        invalid_form = RapportScoutingForm(
            data={
                "scout": self.scout.pk,
                "joueur": self.joueur.pk,
                "evaluation_technique": 10.1,
                "evaluation_physique": -0.1,
                "evaluation_tactique": 5,
                "evaluation_mentale": 5,
                "observations": "",
            }
        )
        self.assertFalse(invalid_form.is_valid())
        self.assertIn("evaluation_technique", invalid_form.errors)
        self.assertIn("evaluation_physique", invalid_form.errors)

        response = self.client.post(
            reverse("scoutApp:rapport-create"),
            {
                "scout": self.scout.pk,
                "joueur": self.joueur.pk,
                "evaluation_technique": 8,
                "evaluation_physique": 7,
                "evaluation_tactique": 9,
                "evaluation_mentale": 8,
                "observations": "Bon potentiel",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(RapportScouting.objects.filter(joueur=self.joueur).exists())
        rapport = RapportScouting.objects.get(joueur=self.joueur)
        self.assertEqual(
            self.client.get(reverse("scoutApp:rapport-list")).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse("scoutApp:rapport-detail", args=[rapport.pk])).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse("scoutApp:rapport-update", args=[rapport.pk])).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse("scoutApp:rapport-delete", args=[rapport.pk])).status_code,
            200,
        )
        response = self.client.post(
            reverse("scoutApp:rapport-update", args=[rapport.pk]),
            {
                "scout": self.scout.pk,
                "joueur": self.joueur.pk,
                "evaluation_technique": 9,
                "evaluation_physique": 8,
                "evaluation_tactique": 9,
                "evaluation_mentale": 9,
                "observations": "Évaluation mise à jour",
            },
        )
        self.assertEqual(response.status_code, 302)
        rapport.refresh_from_db()
        self.assertEqual(rapport.evaluation_technique, 9)

        response = self.client.post(reverse("scoutApp:rapport-delete", args=[rapport.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(RapportScouting.objects.filter(pk=rapport.pk).exists())


class RecommandationCrudTests(AdminConnecteTestCase):
    def setUp(self):
        super().setUp()
        self.joueur = Joueur.objects.create(
            nom="Player",
            prenom="Jo",
            email="jo@example.com",
            password="unused",
            poste=Joueur.Poste.ATTAQUANT,
        )

    def test_recommandation_create_update_delete(self):
        invalid_form = RecommandationForm(
            data={
                "joueur": self.joueur.pk,
                "score_compatibilite": 100.1,
                "justification": "",
                "statut": "INCONNU",
            }
        )
        self.assertFalse(invalid_form.is_valid())
        self.assertIn("score_compatibilite", invalid_form.errors)
        self.assertIn("statut", invalid_form.errors)

        create_response = self.client.post(
            reverse("scoutApp:recommandation-create"),
            {
                "joueur": self.joueur.pk,
                "score_compatibilite": 85,
                "justification": "Profil adapté",
                "statut": Recommandation.Statut.EN_ATTENTE,
            },
        )
        self.assertEqual(create_response.status_code, 302)
        recommandation = Recommandation.objects.get(joueur=self.joueur)
        self.assertEqual(
            self.client.get(reverse("scoutApp:recommandation-list")).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                reverse("scoutApp:recommandation-detail", args=[recommandation.pk])
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                reverse("scoutApp:recommandation-update", args=[recommandation.pk])
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                reverse("scoutApp:recommandation-delete", args=[recommandation.pk])
            ).status_code,
            200,
        )

        update_response = self.client.post(
            reverse("scoutApp:recommandation-update", args=[recommandation.pk]),
            {
                "joueur": self.joueur.pk,
                "score_compatibilite": 90,
                "justification": "Profil validé",
                "statut": Recommandation.Statut.ACCEPTEE,
            },
        )
        self.assertEqual(update_response.status_code, 302)
        recommandation.refresh_from_db()
        self.assertEqual(recommandation.score_compatibilite, 90)

        delete_response = self.client.post(
            reverse("scoutApp:recommandation-delete", args=[recommandation.pk])
        )
        self.assertEqual(delete_response.status_code, 302)
        self.assertFalse(Recommandation.objects.filter(pk=recommandation.pk).exists())


class RecrutementViewTests(AdminConnecteTestCase):
    def setUp(self):
        super().setUp()
        self.equipe = Equipe.objects.create(nom="Équipe cible", ville="Tunis")
        self.autre_equipe = Equipe.objects.create(nom="Club voisin", ville="Sfax")
        Joueur.objects.create(
            nom="Maison",
            prenom="Sami",
            email="sami.maison@example.com",
            password="unused",
            poste=Joueur.Poste.MILIEU,
            equipe=self.equipe,
        )
        self.candidat_club = Joueur.objects.create(
            nom="Gardien",
            prenom="Nour",
            email="nour.gardien@example.com",
            password="unused",
            poste=Joueur.Poste.GARDIEN,
            equipe=self.autre_equipe,
        )
        self.candidat_sans_equipe = Joueur.objects.create(
            nom="Libre",
            prenom="Yassine",
            email="yassine.libre@example.com",
            password="unused",
            poste=Joueur.Poste.DEFENSEUR,
        )

    def test_recruitment_page_presents_candidates_and_transfer_caveats(self):
        response = self.client.get(
            reverse("scoutApp:recrutement"),
            {"equipe_id": self.equipe.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Plan de recrutement")
        self.assertContains(response, "Nour Gardien")
        self.assertContains(response, "Yassine Libre")
        self.assertContains(response, "Disponibilité de transfert inconnue")
        self.assertContains(response, "Statut contractuel à confirmer")
        self.assertNotContains(response, "Sami Maison")

    def test_shortlist_is_grouped_by_post_and_limited_per_group(self):
        for index in range(4):
            Joueur.objects.create(
                nom=f"Test {index}",
                prenom="Gardien",
                email=f"gardien.test{index}@example.com",
                password="unused",
                poste=Joueur.Poste.GARDIEN,
            )

        response = self.client.get(
            reverse("scoutApp:recrutement"),
            {"equipe_id": self.equipe.pk},
        )
        groupes = response.context["groupes_candidats"]
        groupe_gardiens = next(
            groupe for groupe in groupes if groupe["code"] == Joueur.Poste.GARDIEN
        )

        self.assertEqual(len(groupe_gardiens["candidats"]), 3)
        self.assertEqual(groupe_gardiens["nombre_candidats"], 5)
        self.assertTrue(
            all(
                candidat["poste"] == groupe["label"]
                for groupe in groupes
                for candidat in groupe["candidats"]
            )
        )

    def test_multiple_scout_reports_rank_before_single_report_and_show_change(self):
        scout = Scout.objects.create(
            nom="Test",
            prenom="Scout",
            email="scout.report@example.com",
            password="unused",
        )
        candidat_un_rapport = Joueur.objects.create(
            nom="Unique",
            prenom="Rapport",
            email="unique.report@example.com",
            password="unused",
            poste=Joueur.Poste.GARDIEN,
        )
        for note in (4, 6):
            RapportScouting.objects.create(
                scout=scout,
                joueur=self.candidat_club,
                evaluation_technique=note,
                evaluation_physique=note,
                evaluation_tactique=note,
                evaluation_mentale=note,
            )
        RapportScouting.objects.create(
            scout=scout,
            joueur=candidat_un_rapport,
            evaluation_technique=10,
            evaluation_physique=10,
            evaluation_tactique=10,
            evaluation_mentale=10,
        )

        response = self.client.get(
            reverse("scoutApp:recrutement"),
            {"equipe_id": self.equipe.pk, "poste": Joueur.Poste.GARDIEN},
        )
        group = response.context["groupes_candidats"][0]
        candidates = group["candidats"]

        self.assertEqual(candidates[0]["id"], self.candidat_club.pk)
        self.assertEqual(candidates[0]["rapport"]["nombre"], 2)
        self.assertEqual(candidates[0]["rapport"]["moyenne_recente"], 5.0)
        self.assertEqual(candidates[0]["rapport"]["variation"], 2.0)
        self.assertEqual(candidates[1]["id"], candidat_un_rapport.pk)
        self.assertEqual(candidates[1]["rapport"]["nombre"], 1)

    def test_scout_dashboard_promotes_recruitment_plan(self):
        response = self.client.get(reverse("scoutApp:scout-list"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Plan de recrutement")
        self.assertContains(response, reverse("scoutApp:recrutement"))

    def test_candidate_report_link_prefills_player(self):
        response = self.client.get(
            reverse("scoutApp:rapport-create"),
            {"joueur": self.candidat_club.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["form"]["joueur"].value(),
            self.candidat_club.pk,
        )

    def test_recruitment_position_filter_limits_shortlist(self):
        response = self.client.get(
            reverse("scoutApp:recrutement"),
            {"equipe_id": self.equipe.pk, "poste": Joueur.Poste.GARDIEN},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Nour Gardien")
        self.assertNotContains(response, "Yassine Libre")

    def test_only_validated_match_performances_count_toward_sample(self):
        attaquant = Joueur.objects.create(
            nom="Buteur",
            prenom="Sami",
            email="sami.buteur@example.com",
            password="unused",
            poste=Joueur.Poste.ATTAQUANT,
            equipe=self.autre_equipe,
        )
        staff = Utilisateur.objects.create_user(
            email="performance.staff@example.com",
            password="secure-password",
            nom="Staff",
            prenom="Match",
            role=Utilisateur.Role.STAFF,
        )
        competition = Competition.objects.create(
            nom="Compétition tests",
            type="Championnat",
            date_debut=timezone.localdate(),
            date_fin=timezone.localdate() + timedelta(days=30),
        )
        for index in range(5):
            match = Match.objects.create(
                competition=competition,
                equipe_domicile=self.autre_equipe,
                equipe_exterieur=self.equipe,
                date_heure=timezone.now() - timedelta(days=index),
                statut=Match.Statut.TERMINE,
                valide_par=staff,
            )
            Performance.objects.create(
                joueur=attaquant,
                match=match,
                minutes_jouees=90,
                buts=1,
            )
        non_valide = Match.objects.create(
            competition=competition,
            equipe_domicile=self.autre_equipe,
            equipe_exterieur=self.equipe,
            date_heure=timezone.now(),
            statut=Match.Statut.TERMINE,
        )
        Performance.objects.create(
            joueur=attaquant,
            match=non_valide,
            minutes_jouees=90,
            buts=20,
        )

        response = self.client.get(
            reverse("scoutApp:recrutement"),
            {"equipe_id": self.equipe.pk, "poste": Joueur.Poste.ATTAQUANT},
        )
        candidat = response.context["groupes_candidats"][0]["candidats"][0]

        self.assertEqual(candidat["performance"]["matchs"], 5)
        self.assertEqual(candidat["performance"]["apparitions"], 5)
        self.assertEqual(candidat["performance"]["buts"], 5)
        self.assertTrue(candidat["performance"]["suffisant"])
        self.assertEqual(candidat["performance"]["contributions_par_90"], 1.0)
        self.assertContains(response, "seuil d'échantillon atteint")


class RecommandationServiceTests(TestCase):
    def setUp(self):
        self.equipe = Equipe.objects.create(nom="Club test", ville="Tunis")
        self.joueur_maison = Joueur.objects.create(
            nom="Maison",
            prenom="Milieu",
            email="maison@example.com",
            password="unused",
            poste=Joueur.Poste.MILIEU,
            equipe=self.equipe,
        )
        self.gardien = Joueur.objects.create(
            nom="Libre",
            prenom="Gardien",
            email="gardien@example.com",
            password="unused",
            poste=Joueur.Poste.GARDIEN,
        )
        self.defenseur = Joueur.objects.create(
            nom="Autre",
            prenom="Défenseur",
            email="defenseur@example.com",
            password="unused",
            poste=Joueur.Poste.DEFENSEUR,
        )
        self.attaquant = Joueur.objects.create(
            nom="Autre",
            prenom="Attaquant",
            email="attaquant@example.com",
            password="unused",
            poste=Joueur.Poste.ATTAQUANT,
        )
        self.joueur_autre_equipe = Joueur.objects.create(
            nom="Club",
            prenom="Gardien",
            email="club@example.com",
            password="unused",
            poste=Joueur.Poste.GARDIEN,
            equipe=Equipe.objects.create(nom="Autre club", ville="Sfax"),
        )
        self.milieu_candidat = Joueur.objects.create(
            nom="Candidat",
            prenom="Milieu",
            email="milieu@example.com",
            password="unused",
            poste=Joueur.Poste.MILIEU,
        )

    def test_ranked_candidates_follow_team_depth_and_exclude_own_squad(self):
        candidats = collecter_candidats()

        resultats = recommander_joueurs(
            self.equipe,
            None,
            candidats,
            [],
            limite=10,
        )
        titres = [item["titre"] for item in resultats]

        self.assertTrue(all("(Gardien)" in titre for titre in titres[:2]))
        self.assertIn("Besoin d'effectif : 0", resultats[0]["detail"])
        self.assertIn("Gardien Club (Gardien)", titres)
        self.assertGreater(
            titres.index("Milieu Candidat (Milieu)"),
            titres.index("Gardien Club (Gardien)"),
        )
        self.assertNotIn("Milieu Maison (Milieu)", titres)

    def test_known_other_team_and_unassigned_contract_status_is_not_assumed(self):
        resultats = recommander_joueurs(
            self.equipe,
            "GB",
            collecter_candidats(),
            [],
        )
        autre_club = next(item for item in resultats if item["titre"] == "Gardien Club (Gardien)")
        sans_equipe = next(item for item in resultats if item["titre"] == "Gardien Libre (Gardien)")

        self.assertIn("Autre club", autre_club["detail"])
        self.assertIn("disponibilité de transfert inconnue", autre_club["detail"])
        self.assertIn("statut contractuel à confirmer", sans_equipe["detail"])

    def test_empty_report_history_does_not_fall_back_to_generic_recommendation_score(self):
        Recommandation.objects.create(
            joueur=self.gardien,
            score_compatibilite=99,
        )

        resultats = recommander_joueurs(
            self.equipe,
            Joueur.Poste.GARDIEN,
            collecter_candidats(),
            list(Recommandation.objects.all()),
            evaluations_par_joueur={},
        )

        self.assertEqual(resultats[0]["nom"], "Gardien Club")

    def test_sufficient_attacking_performance_breaks_ties_without_a_report_score(self):
        autre_attaquant = Joueur.objects.create(
            nom="Autre",
            prenom="Attaquant",
            email="autre.attaquant@example.com",
            password="unused",
            poste=Joueur.Poste.ATTAQUANT,
        )
        resultats = recommander_joueurs(
            self.equipe,
            Joueur.Poste.ATTAQUANT,
            [self.attaquant, autre_attaquant],
            [],
            evaluations_par_joueur={},
            performances_par_joueur={
                self.attaquant.pk: {
                    "suffisant": True,
                    "contributions_par_90": 0.8,
                },
            },
        )

        self.assertEqual(resultats[0]["id"], self.attaquant.pk)
        self.assertTrue(resultats[0]["performance"]["suffisant"])

    def test_performance_sample_threshold_is_role_specific(self):
        performances = [
            SimpleNamespace(
                joueur_id=joueur_id,
                minutes_jouees=90,
                buts=1,
                passes_decisives=0,
                tirs=2,
                cartons_jaunes=0,
                cartons_rouges=0,
            )
            for joueur_id in (1, 2, 3)
            for _ in range(5)
        ]
        for performance in performances:
            if performance.joueur_id == 3:
                performance.minutes_jouees = 89

        resumes = evaluer_performances_par_joueur(
            performances,
            {
                1: Joueur.Poste.ATTAQUANT,
                2: Joueur.Poste.GARDIEN,
                3: Joueur.Poste.MILIEU,
            },
        )

        self.assertTrue(resumes[1]["suffisant"])
        self.assertFalse(resumes[2]["suffisant"])
        self.assertFalse(resumes[2]["influence_classement"])
        self.assertEqual(resumes[3]["minutes"], 445)
        self.assertFalse(resumes[3]["suffisant"])

    def test_report_evaluation_uses_latest_three_and_compares_last_two(self):
        scout = Scout.objects.create(
            nom="Test",
            prenom="Scout",
            email="scout.evaluation@example.com",
            password="unused",
        )
        for note in (5, 6, 8, 10):
            RapportScouting.objects.create(
                scout=scout,
                joueur=self.gardien,
                evaluation_technique=note,
                evaluation_physique=note,
                evaluation_tactique=note,
                evaluation_mentale=note,
            )

        evaluations = evaluer_rapports_par_joueur(
            RapportScouting.objects.filter(joueur=self.gardien).order_by("-pk")
        )

        self.assertEqual(evaluations[self.gardien.pk]["nombre"], 4)
        self.assertEqual(evaluations[self.gardien.pk]["moyenne_recente"], 8.0)
        self.assertEqual(evaluations[self.gardien.pk]["variation"], 2.0)
