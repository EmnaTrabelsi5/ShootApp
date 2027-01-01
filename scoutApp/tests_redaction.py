"""Tests de la rédaction assistée des rapports (scoutApp/redaction_ia.py). Aucun appel réel à Gemini."""
import json
from datetime import timedelta
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from competitionApp.models import Competition, Match
from entraineurApp.ia_bilan import ErreurIA
from equipeApp.models import Equipe
from joueurApp.models import Joueur, Performance
from utilisateurApp.models import Utilisateur

from . import redaction_ia
from .models import RapportScouting

REPONSE = {
    "resume": "Milieu complet, noté 8,5/10 en technique.",
    "points_forts": ["Très bonne technique."],
    "points_a_surveiller": ["Le mental (4/10) reste à confirmer."],
    "avis": "revoir",
    "prochaine_observation": "Observer 2 matchs sous pression.",
}


class RedactionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.scout = Utilisateur.objects.create_user(
            email="scout.ia@yalla.tn", password="ScoutIa123!", nom="Scout", prenom="Test", role="SCOUT",
        )
        cls.club = Equipe.objects.create(nom="Club Secret", ville="Tunis")
        cls.joueur = Joueur.objects.create(
            nom="Dupont", prenom="Karim", email="karim@ia.tn", poste="MIL", equipe=cls.club,
        )
        cls.url = reverse("scoutApp:rapport-brouillon-ia")
        cls.notes = {
            "evaluation_technique": 8.5, "evaluation_physique": 6, "evaluation_tactique": 7, "evaluation_mentale": 4,
        }

    def setUp(self):
        self.client.force_login(self.scout)

    def envoyer(self, **modifs):
        return self.client.post(self.url, {"joueur": self.joueur.pk, "remarques": "", **self.notes, **modifs})

    def gemini(self, **modifs):
        return mock.patch.object(redaction_ia, "appeler_gemini", return_value=json.dumps({**REPONSE, **modifs}))

    def test_brouillon_gemini_sans_rien_enregistrer(self):
        with self.gemini():
            reponse = self.envoyer()
        donnees = reponse.json()
        self.assertEqual((reponse.status_code, donnees["source"], donnees["erreur"]), (200, "gemini", ""))
        self.assertIn("Points forts :\n- Très bonne technique.", donnees["texte"])
        self.assertIn("Avis : À revoir avant de décider.", donnees["texte"])
        self.assertEqual(RapportScouting.objects.count(), 0)

    def test_aucun_nom_envoye(self):
        with self.gemini() as appel:
            self.envoyer(remarques="Karim Dupont est rapide. DUPONT domine au Club Secret, karim aussi.")
        prompt = appel.call_args.args[0]
        for nom in ("karim", "dupont", "club secret"):
            self.assertNotIn(nom, prompt.lower())
        self.assertIn("est rapide", prompt)

    def test_chiffre_invente_refuse(self):
        with self.gemini(points_forts=["Il a marqué 17 buts."]):
            donnees = self.envoyer(remarques="Bon pressing").json()
        self.assertEqual(donnees["source"], "secours")
        self.assertIn("17", donnees["erreur"])
        self.assertNotIn("17 buts", donnees["texte"])
        self.assertIn("Bon pressing", donnees["texte"])

    def test_reponses_incompletes_refusees(self):
        for modifs in ({"resume": ""}, {"avis": "acheter"}, {"points_forts": [], "points_a_surveiller": []}, {"resume": None}):
            with self.subTest(modifs), self.gemini(**modifs):
                self.assertEqual(self.envoyer().json()["source"], "secours")

    def test_secours_sans_cle(self):
        with mock.patch.object(redaction_ia, "appeler_gemini", side_effect=ErreurIA("Pas de clé.")):
            donnees = self.envoyer(remarques="Karim Dupont presse haut").json()
        self.assertEqual(donnees["erreur"], "Pas de clé.")
        self.assertIn("6,4/10", donnees["texte"])
        self.assertIn("- Technique : 8,5/10.", donnees["texte"])
        self.assertIn("Trop peu de matchs validés", donnees["texte"])
        self.assertIn("Karim Dupont presse haut", donnees["texte"])      # ses remarques sont gardées telles quelles

    def test_statistiques_comparees_a_la_mediane_du_poste(self):
        rival = Equipe.objects.create(nom="Rival", ville="Sfax")
        autre = Joueur.objects.create(nom="Autre", prenom="A", email="autre@ia.tn", poste="MIL", equipe=rival)
        jour = timezone.localdate()
        competition = Competition.objects.create(nom="L", type="Championnat", date_debut=jour, date_fin=jour)
        for i in range(5):
            match = Match.objects.create(
                competition=competition, equipe_domicile=self.club, equipe_exterieur=rival,
                date_heure=timezone.now() - timedelta(days=i + 1), score_domicile=1, score_exterieur=0,
                statut=Match.Statut.TERMINE, valide_par=self.scout,
            )
            Performance.objects.create(joueur=self.joueur, match=match, minutes_jouees=90, titulaire=True, buts=1, cartons_jaunes=1)
            Performance.objects.create(joueur=autre, match=match, minutes_jouees=90, titulaire=True)
        donnees = redaction_ia.preparer_donnees(self.joueur, self.notes, "")
        buts = donnees["statistiques"][0]
        self.assertEqual((buts["joueur"], buts["mediane_du_poste"]), (1, 0.5))
        secours = redaction_ia.brouillon_de_secours(donnees)
        self.assertTrue(any("Buts" in p for p in secours["points_forts"]))
        self.assertTrue(any("Cartons" in p for p in secours["points_a_surveiller"]))   # plus de cartons = moins bien

    def test_donnees_invalides(self):
        for modifs in ({"joueur": ""}, {"joueur": 999999}, {"evaluation_mentale": 11}, {"evaluation_physique": "nan"}, {"remarques": "x" * 3001}):
            with self.subTest(modifs), self.gemini() as appel:
                reponse = self.envoyer(**modifs)
                self.assertEqual(reponse.status_code, 400)
                self.assertTrue(reponse.json()["erreur"])
                appel.assert_not_called()

    def test_droits(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        for role in ("ENTRAINEUR", "PRESIDENT", "JOUEUR", "STAFF"):
            user = Utilisateur.objects.create_user(
                email=f"{role.lower()}@ia.tn", password="Droits123!", nom="R", prenom=role, role=role,
            )
            self.client.force_login(user)
            with self.gemini() as appel:
                self.assertEqual(self.envoyer().status_code, 302, role)
                appel.assert_not_called()

    def test_bouton_sur_le_formulaire(self):
        self.assertContains(self.client.get(reverse("scoutApp:rapport-create")), self.url)
