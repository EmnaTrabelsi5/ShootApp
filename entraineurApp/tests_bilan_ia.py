"""
Tests du bilan IA du coach.
L'API Gemini est simulée (unittest.mock) : les tests ne consomment pas le quota et marchent sans Internet.

Lancer : python manage.py test entraineurApp.tests_bilan_ia
"""
import json
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from utilisateurApp.models import Utilisateur
from . import ia_bilan
from .models import BilanIA, Entraineur

REPONSE_IA = {
    "resume": "Saison solide avec une équipe régulière.",
    "points_forts": ["Bon taux de victoire.", "Séances régulières."],
    "points_faibles": ["Défense fragile à l'extérieur."],
    "conseils": ["Travailler le bloc défensif.", "Analyser les défaites en vidéo."],
    "objectif": "Atteindre 60/100 le mois prochain.",
}


class AnalyseReponseTests(TestCase):
    def test_json_valide(self):
        bilan = ia_bilan.analyser_reponse(json.dumps(REPONSE_IA))
        self.assertEqual(bilan["resume"], REPONSE_IA["resume"])
        self.assertEqual(len(bilan["conseils"]), 2)

    def test_json_entoure_de_backticks(self):
        texte = "```json\n" + json.dumps(REPONSE_IA) + "\n```"
        self.assertEqual(ia_bilan.analyser_reponse(texte)["objectif"], REPONSE_IA["objectif"])

    def test_listes_limitees_a_4(self):
        trop = dict(REPONSE_IA, conseils=[f"Conseil {i}" for i in range(10)])
        self.assertEqual(len(ia_bilan.analyser_reponse(json.dumps(trop))["conseils"]), 4)

    def test_json_invalide(self):
        with self.assertRaises(ia_bilan.ErreurIA):
            ia_bilan.analyser_reponse("ceci n'est pas du JSON")

    def test_resume_vide_refuse(self):
        with self.assertRaises(ia_bilan.ErreurIA):
            ia_bilan.analyser_reponse(json.dumps(dict(REPONSE_IA, resume="")))


class ModeleTropLentTests(TestCase):
    """Un modèle qui dépasse le délai ne bloque plus : on essaie le suivant."""

    @override_settings(GEMINI_API_KEY="cle-de-test", GEMINI_MODELE=None)
    def test_modele_suivant_puis_erreur(self):
        reponse = mock.MagicMock()
        reponse.__enter__.return_value.read.return_value = json.dumps(
            {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}).encode()
        with mock.patch.object(ia_bilan, "config", side_effect=lambda nom, defaut="": "cle" if nom == "GEMINI_API_KEY" else defaut):
            with mock.patch.object(ia_bilan.urllib.request, "urlopen", side_effect=[TimeoutError(), reponse]) as urlopen:
                self.assertEqual(ia_bilan.appeler_gemini("x"), "ok")
                self.assertIn(ia_bilan.MODELES_PAR_DEFAUT[1], urlopen.call_args[0][0].full_url)
            with mock.patch.object(ia_bilan.urllib.request, "urlopen", side_effect=TimeoutError()):
                with self.assertRaisesMessage(ia_bilan.ErreurIA, "trop de temps"):
                    ia_bilan.appeler_gemini("x")


class BilanIAVueTests(TestCase):
    def setUp(self):
        self.admin = Utilisateur.objects.create_superuser(
            email="admin@shootapp.tn", password="AdminPassword123!", nom="Admin", prenom="Super",
        )
        self.coach = self._coach("coach@shootapp.tn", "Trabelsi", "Sami")
        self.autre_coach = self._coach("autre@shootapp.tn", "Gharbi", "Ali")
        self.joueur = Utilisateur.objects.create_user(
            email="joueur@shootapp.tn", password="PlayerPassword123!", nom="Joueur", prenom="Simple",
            role=Utilisateur.Role.JOUEUR,
        )
        self.url = reverse("entraineur:generer_bilan_ia", args=[self.coach.pk])

    @staticmethod
    def _coach(email, nom, prenom):
        coach = Entraineur.objects.create(
            email=email, nom=nom, prenom=prenom, role=Utilisateur.Role.ENTRAINEUR,
            type=Entraineur.TypeEntraineur.PRINCIPAL,
        )
        coach.set_password("CoachPassword123!")
        coach.save()
        return coach

    @override_settings(GEMINI_API_KEY="cle-de-test")
    @mock.patch("entraineurApp.ia_bilan.appeler_gemini", return_value=json.dumps(REPONSE_IA))
    def test_admin_genere_un_bilan_gemini(self, appel):
        self.client.force_login(self.admin)
        reponse = self.client.post(self.url)
        self.assertRedirects(reponse, reverse("entraineur:detail", args=[self.coach.pk]) + "#bilan-ia",
                             fetch_redirect_response=False)
        bilan = BilanIA.objects.get(entraineur=self.coach)
        self.assertEqual(bilan.source, BilanIA.Source.GEMINI)
        self.assertEqual(bilan.contenu["resume"], REPONSE_IA["resume"])
        self.assertEqual(bilan.cree_par, self.admin)
        # Aucune donnée personnelle dans ce qui part vers l'API
        prompt = appel.call_args.args[0]
        self.assertNotIn(self.coach.email, prompt)

    @mock.patch("entraineurApp.ia_bilan.appeler_gemini", side_effect=ia_bilan.ErreurIA("API injoignable"))
    def test_bilan_de_secours_si_api_en_panne(self, _appel):
        self.client.force_login(self.admin)
        self.client.post(self.url)
        bilan = BilanIA.objects.get(entraineur=self.coach)
        self.assertEqual(bilan.source, BilanIA.Source.SECOURS)
        self.assertTrue(bilan.contenu["resume"])
        self.assertTrue(bilan.contenu["conseils"])

    @mock.patch("entraineurApp.ia_bilan.appeler_gemini", return_value=json.dumps(REPONSE_IA))
    def test_coach_genere_son_propre_bilan(self, _appel):
        self.client.force_login(self.coach)
        self.client.post(self.url)
        self.assertEqual(BilanIA.objects.filter(entraineur=self.coach).count(), 1)

    @mock.patch("entraineurApp.ia_bilan.appeler_gemini", return_value=json.dumps(REPONSE_IA))
    def test_coach_ne_genere_pas_le_bilan_d_un_autre(self, appel):
        self.client.force_login(self.autre_coach)
        self.client.post(self.url)
        self.assertFalse(BilanIA.objects.exists())
        appel.assert_not_called()

    def test_joueur_refuse(self):
        self.client.force_login(self.joueur)
        self.client.post(self.url)
        self.assertFalse(BilanIA.objects.exists())

    def test_get_interdit(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.url).status_code, 405)

    @mock.patch("entraineurApp.ia_bilan.appeler_gemini", return_value=json.dumps(REPONSE_IA))
    def test_double_clic_ne_rappelle_pas_l_api(self, appel):
        self.client.force_login(self.admin)
        self.client.post(self.url)
        self.client.post(self.url)
        self.assertEqual(appel.call_count, 1)
        self.assertEqual(BilanIA.objects.count(), 1)

    @mock.patch("entraineurApp.ia_bilan.appeler_gemini", return_value=json.dumps(REPONSE_IA))
    def test_bilan_affiche_sur_la_fiche(self, _appel):
        self.client.force_login(self.admin)
        self.client.post(self.url)
        page = self.client.get(reverse("entraineur:detail", args=[self.coach.pk]))
        self.assertContains(page, 'id="bilan-ia"')
        self.assertContains(page, REPONSE_IA["resume"])
        self.assertContains(page, "Regénérer le bilan")
