"""Tests de l'assistant scouting (scoutApp/recherche_ia.py). Gemini est toujours simulé."""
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

from . import recherche_ia


class RechercheIATests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.scout, cls.joueur_connecte = (
            Utilisateur.objects.create_user(email=f"{role.lower()}@rech.tn", password="Rech12345!", nom=role,
                                            prenom="T", role=role) for role in ("SCOUT", "JOUEUR"))
        # Le compte JOUEUR crée automatiquement une fiche joueur : elle fausserait les totaux
        assert Joueur.objects.count() == 1
        Joueur.objects.update(is_active=False)
        cls.a = Equipe.objects.create(nom="Étoile Test", ville="Sousse", pays="Tunisie")
        cls.b = Equipe.objects.create(nom="London Test", ville="Londres", pays="Angleterre")
        jour = timezone.localdate()
        competition = Competition.objects.create(nom="L", type="Championnat", date_debut=jour - timedelta(days=60), date_fin=jour)
        cls.matchs = [Match.objects.create(
            competition=competition, equipe_domicile=cls.a, equipe_exterieur=cls.b, score_domicile=1, score_exterieur=0,
            date_heure=timezone.now() - timedelta(days=i + 1), statut=Match.Statut.TERMINE, valide_par=cls.scout,
        ) for i in range(6)]
        # Six milieux : M0 ne tire jamais, M5 tire le plus
        for i in range(6):
            cls.creer(f"M{i}", "MIL", cls.a if i % 2 else cls.b, "Tunisienne" if i % 2 else "England", tirs=i)
        cls.creer("Buteur", "ATT", cls.b, "France", buts=1, tirs=2)
        cls.creer("Remplacant", "MIL", cls.a, "Tunisien", nombre=2, tirs=9)

    @classmethod
    def creer(cls, nom, poste, equipe, nationalite, nombre=6, **stats):
        joueur = Joueur.objects.create(nom=nom, prenom="J", email=f"{nom.lower()}@rech.tn", poste=poste,
                                       equipe=equipe, nationalite=nationalite)
        for match in cls.matchs[:nombre]:
            Performance.objects.create(joueur=joueur, match=match, titulaire=True, minutes_jouees=90, **stats)

    def demander(self, message, ia, precedents=None):
        effet = {"side_effect": ia} if isinstance(ia, Exception) else {"return_value": json.dumps(ia)}
        with mock.patch.object(recherche_ia, "appeler_gemini", **effet) as self.gemini:
            return recherche_ia.repondre(message, precedents)

    def noms(self, reponse):
        return [r["joueur"].nom for r in reponse["resultats"]]

    def test_beaucoup_garde_le_tiers_haut_du_poste(self):
        r = self.demander("milieu qui tire", {"postes": ["MIL"], "criteres": [{"nom": "tirs", "sens": "eleve"}]})
        self.assertEqual(self.noms(r), ["M5", "M4", "M3"])   # Remplacant : trop peu de matchs
        r = self.demander("milieu", {"postes": ["MIL"], "criteres": [{"nom": "tirs", "sens": "faible"}]})
        self.assertEqual(self.noms(r)[0], "M0")

    def test_accepte_le_libelle_et_le_seuil_ecrit(self):
        r = self.demander("au moins 4 tirs", {"criteres": [{"nom": "Tirs / 90 min", "sens": "élevé", "seuil": 4}]})
        self.assertEqual(self.noms(r), ["M5", "M4"])
        self.assertEqual(r["ignores"], [])

    def test_ce_qui_est_refuse_est_signale(self):
        r = self.demander("un milieu", {
            "postes": ["MIL"], "clubs": ["Club inventé"], "age_max": 19,
            "criteres": [{"nom": "vitesse", "sens": "eleve"}, {"nom": "tirs", "sens": "eleve", "seuil": 7}],
            "non_pris_en_compte": ["rapide"]})
        self.assertEqual(set(r["ignores"]), {"rapide", "Club inventé", "vitesse", "seuil 7", "âge 19"})
        self.assertIsNone(r["filtres"]["age_max"])
        self.assertIsNone(r["filtres"]["criteres"][0]["seuil"])

    def test_age_strict_accepte(self):
        r = self.demander("moins de 25 ans", {"age_max": 24})
        self.assertEqual((r["filtres"]["age_max"], r["ignores"]), (24, []))
        self.assertIn("inconnu pour 8 joueurs sur 8", r["remarques"][0])

    def test_reponses_mal_formees_sans_erreur(self):
        for ia in ({"postes": "MIL", "criteres": "x", "clubs": 3, "age_min": "a", "non_pris_en_compte": 1},
                   {"criteres": [None, {}, {"nom": [1], "sens": {}}], "pays_club": ["x"], "pied": 4}, {}):
            self.assertEqual(self.demander("test", ia)["resultats"], [])

    def test_nationalites_tunisiennes_regroupees(self):
        r = self.demander("tunisiens", {"nationalites": ["tunisie"]})
        self.assertEqual(set(self.noms(r)), {"M1", "M3", "M5", "Remplacant"})

    def test_suggestion_quand_rien_ne_correspond(self):
        r = self.demander("x", {"postes": ["GB"], "clubs": ["etoile test"]})
        self.assertEqual((r["total"], r["suggestion"]), (0, {"nombre": 4, "libelle": "Gardien"}))

    def test_secours_par_mots_cles_et_enchainement(self):
        premier = self.demander("Un milieu qui tire beaucoup", ErreurIA("panne"))
        self.assertEqual((premier["source"], self.noms(premier)), ("secours", ["M5", "M4", "M3"]))
        suite = self.demander("et seulement les Tunisiens", ErreurIA("panne"), premier["filtres"])
        self.assertEqual(self.noms(suite), ["M5", "M3"])
        exclu = self.demander("un milieu qui tire beaucoup, sauf Étoile Test", ErreurIA("panne"))
        self.assertEqual(self.noms(exclu), ["M4"])

    def test_aucun_nom_de_joueur_envoye_a_gemini(self):
        self.demander("un milieu", {"postes": ["MIL"]})
        self.assertNotIn("Remplacant", self.gemini.call_args[0][0])

    def test_page_et_droits(self):
        page, question = reverse("scoutApp:assistant"), reverse("scoutApp:assistant-question")
        self.assertEqual(self.client.get(page).status_code, 302)
        self.client.force_login(self.joueur_connecte)
        self.assertNotEqual(self.client.get(page).status_code, 200)
        self.assertNotEqual(self.client.post(question, {"message": "x"}).status_code, 200)
        self.client.force_login(self.scout)
        self.assertContains(self.client.get(page), "data-assistant-form")
        self.assertEqual(self.client.get(question).status_code, 405)
        for message in ("", "x" * 301):
            self.assertEqual(self.client.post(question, {"message": message}).status_code, 400)

    def test_question_echappe_le_html_et_ignore_des_filtres_falsifies(self):
        self.client.force_login(self.scout)
        ia = json.dumps({"postes": ["MIL"], "non_pris_en_compte": ["<script>alert(1)</script>"]})
        for filtres in ("pas du json", "[1]", '{"criteres": [{"nom": "mot_de_passe", "sens": "eleve"}]}', "[" * 5000):
            with mock.patch.object(recherche_ia, "appeler_gemini", return_value=ia):
                r = self.client.post(reverse("scoutApp:assistant-question"), {"message": "milieu", "filtres": filtres})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["total"], 7)
            self.assertNotIn("<script>", r.json()["html"])
