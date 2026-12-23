"""
Tests du comparateur de 2 entraîneurs (API Gemini simulée).

Lancer : python manage.py test entraineurApp.tests_comparateur
"""
import json
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from utilisateurApp.models import Utilisateur
from . import comparateur
from .ia_bilan import ErreurIA
from .models import ComparaisonIA, Entraineur

REPONSE_IA = {
    "resume": "Le Coach A gagne plus, le Coach B travaille plus aux séances.",
    "atouts_a": ["Meilleur taux de victoire."],
    "atouts_b": ["Plus de séances au planning."],
    "recommandation": "Choisir le Coach A pour les résultats, le Coach B pour former.",
}


def _stats(taux=0.0, matchs=0, buts_contre=0, seances=0, score=0, ext=None):
    perf = {
        "matchs_joues": matchs, "taux_victoire": taux, "points_par_match": 0.0, "buts_contre": buts_contre,
        "seances_coach_planifiees": seances, "seances_coach_terminees": 0, "effectif_total": 0,
        "taux_disponibilite": 0.0,
    }
    evolution = {"exterieur": ext or {"matchs": 0}, "a_des_donnees": False, "tendance": 0}
    return perf, {"score": score}, evolution


class TableauTests(TestCase):
    def test_gagnant_par_critere(self):
        a = _stats(taux=60.0, matchs=10, buts_contre=8, seances=2, score=70)
        b = _stats(taux=40.0, matchs=10, buts_contre=15, seances=9, score=50)
        t = comparateur.tableau_comparatif(a, b)
        lignes = {l["code"]: l for l in t["lignes"]}
        self.assertEqual(lignes["victoires"]["gagnant"], "a")
        self.assertEqual(lignes["defense"]["gagnant"], "a")       # moins de buts encaissés = mieux
        self.assertEqual(lignes["seances"]["gagnant"], "b")
        self.assertEqual(lignes["exterieur"]["gagnant"], "")      # pas de données : non comparable
        self.assertEqual(lignes["exterieur"]["aff_a"], "—")

    def test_secours_cite_les_criteres_gagnes(self):
        a = _stats(taux=60.0, matchs=10, score=70)
        b = _stats(taux=40.0, matchs=10, score=50)
        analyse = comparateur.analyse_de_secours(comparateur.tableau_comparatif(a, b))
        self.assertIn("Coach A", analyse["resume"])
        self.assertTrue(any("Taux de victoire" in x for x in analyse["atouts_a"]))

    def test_noms_remis_a_l_affichage(self):
        analyse = comparateur.remettre_les_noms(REPONSE_IA, "Sami T", "Ali G")
        self.assertIn("Sami T", analyse["resume"])
        self.assertNotIn("Coach B", analyse["recommandation"])


class ComparerVueTests(TestCase):
    def setUp(self):
        self.admin = Utilisateur.objects.create_superuser(
            email="admin@shootapp.tn", password="AdminPassword123!", nom="Admin", prenom="Super",
        )
        self.coach1 = self._coach("c1@shootapp.tn", "Trabelsi", "Sami")
        self.coach2 = self._coach("c2@shootapp.tn", "Gharbi", "Ali")
        self.joueur = Utilisateur.objects.create_user(
            email="joueur@shootapp.tn", password="PlayerPassword123!", nom="Joueur", prenom="Simple",
            role=Utilisateur.Role.JOUEUR,
        )
        self.url = reverse("entraineur:comparer")

    @staticmethod
    def _coach(email, nom, prenom):
        coach = Entraineur.objects.create(
            email=email, nom=nom, prenom=prenom, role=Utilisateur.Role.ENTRAINEUR,
            type=Entraineur.TypeEntraineur.PRINCIPAL,
        )
        coach.set_password("CoachPassword123!")
        coach.save()
        return coach

    def test_page_vide(self):
        self.client.force_login(self.admin)
        page = self.client.get(self.url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Duel")

    def test_tableau_affiche(self):
        self.client.force_login(self.admin)
        page = self.client.get(self.url, {"a": self.coach1.pk, "b": self.coach2.pk})
        self.assertContains(page, "Critères gagnés")
        self.assertContains(page, "Taux de victoire")
        self.assertContains(page, "Demander l'avis de l")

    def test_meme_coach_refuse(self):
        self.client.force_login(self.admin)
        page = self.client.get(self.url, {"a": self.coach1.pk, "b": self.coach1.pk})
        self.assertNotContains(page, "Critères gagnés")

    @mock.patch("entraineurApp.comparateur.appeler_gemini", return_value=json.dumps(REPONSE_IA))
    def test_analyse_ia_enregistree_sans_noms(self, appel):
        self.client.force_login(self.admin)
        # Ordre inversé : la paire est rangée par identifiant croissant
        self.client.post(self.url, {"a": self.coach2.pk, "b": self.coach1.pk})
        comp = ComparaisonIA.objects.get()
        self.assertEqual((comp.coach_a, comp.coach_b), (self.coach1, self.coach2))
        self.assertEqual(comp.source, "gemini")
        prompt = appel.call_args.args[0]
        self.assertNotIn("Trabelsi", prompt)          # aucun nom envoyé à l'IA
        self.assertNotIn(self.coach1.email, prompt)
        page = self.client.get(self.url, {"a": self.coach1.pk, "b": self.coach2.pk})
        self.assertContains(page, "Sami Trabelsi gagne plus")   # noms remis à l'affichage

    @mock.patch("entraineurApp.comparateur.appeler_gemini", side_effect=ErreurIA("API injoignable"))
    def test_secours_si_api_en_panne(self, _appel):
        self.client.force_login(self.admin)
        self.client.post(self.url, {"a": self.coach1.pk, "b": self.coach2.pk})
        self.assertEqual(ComparaisonIA.objects.get().source, "secours")

    @mock.patch("entraineurApp.comparateur.appeler_gemini", return_value=json.dumps(REPONSE_IA))
    def test_double_clic(self, appel):
        self.client.force_login(self.admin)
        self.client.post(self.url, {"a": self.coach1.pk, "b": self.coach2.pk})
        self.client.post(self.url, {"a": self.coach1.pk, "b": self.coach2.pk})
        self.assertEqual(appel.call_count, 1)

    @mock.patch("entraineurApp.comparateur.appeler_gemini", return_value=json.dumps(REPONSE_IA))
    def test_coach_ne_compare_pas_des_coachs_invisibles(self, appel):
        # coach1 ne voit pas coach2 (principal d'un autre club)
        self.client.force_login(self.coach1)
        self.client.post(self.url, {"a": self.coach1.pk, "b": self.coach2.pk})
        self.assertFalse(ComparaisonIA.objects.exists())
        appel.assert_not_called()

    def test_joueur_refuse(self):
        self.client.force_login(self.joueur)
        page = self.client.get(self.url)
        self.assertEqual(page.status_code, 302)
