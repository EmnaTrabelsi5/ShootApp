"""Tests des joueurs similaires (scoutApp/similarite.py et la page /scout/similaires/)."""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from competitionApp.models import Competition, Match
from equipeApp.models import Equipe
from joueurApp.models import Joueur, Performance
from utilisateurApp.models import Utilisateur

from .similarite import construire_profils, indice_similarite, trouver_similaires


class SimilariteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Utilisateur.objects.create_user(
            email="admin.sim@yalla.tn", password="AdminSim123!", nom="Admin", prenom="Sim",
            role=Utilisateur.Role.ADMIN,
        )
        cls.a = Equipe.objects.create(nom="Club A", ville="Tunis")
        cls.b = Equipe.objects.create(nom="Club B", ville="Sfax")
        aujourd_hui = timezone.localdate()
        competition = Competition.objects.create(
            nom="Ligue test", type="Championnat", date_debut=aujourd_hui - timedelta(days=90), date_fin=aujourd_hui,
        )
        # A gagne toujours 2-0 : A n'encaisse rien, B encaisse 2 buts par match
        cls.matchs = [
            Match.objects.create(
                competition=competition, equipe_domicile=cls.a, equipe_exterieur=cls.b,
                date_heure=timezone.now() - timedelta(days=10 + i), score_domicile=2, score_exterieur=0,
                statut=Match.Statut.TERMINE, valide_par=cls.admin, date_validation=timezone.now(),
            )
            for i in range(6)
        ]
        cls.cible = cls.joueur("Cible", cls.a, buts=1, tirs=4)
        cls.jumeau = cls.joueur("Jumeau", cls.b, buts=1, tirs=4)
        cls.proche = cls.joueur("Proche", cls.b, buts=1, tirs=3)
        cls.different = cls.joueur("Different", cls.b, buts=0, tirs=0, passes_decisives=2, cartons_jaunes=1)

    @classmethod
    def joueur(cls, nom, equipe, poste="ATT", nombre=6, minutes=90, actif=True, **stats):
        joueur = Joueur.objects.create(
            nom=nom, prenom="Test", email=f"{nom.lower()}@sim.tn", poste=poste, equipe=equipe, is_active=actif,
        )
        for match in cls.matchs[:nombre]:
            Performance.objects.create(joueur=joueur, match=match, titulaire=True, minutes_jouees=minutes, **stats)
        return joueur

    def noms(self, analyse):
        return [r["joueur"].nom for r in analyse["resultats"]]

    def test_classe_du_plus_proche_au_plus_different(self):
        analyse = trouver_similaires(self.cible)
        self.assertEqual(self.noms(analyse), ["Jumeau", "Proche", "Different"])
        scores = [r["similarite"] for r in analyse["resultats"]]
        self.assertEqual(scores[0], 100)
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertLess(scores[2], scores[1])

    def test_exclut_coequipiers_autres_postes_inactifs_et_petits_echantillons(self):
        self.joueur("Coequipier", self.a, buts=1, tirs=4)
        self.joueur("Milieu", self.b, poste="MIL", buts=1, tirs=4)
        self.joueur("Inactif", self.b, actif=False, buts=1, tirs=4)
        self.joueur("Peudematchs", self.b, nombre=4, buts=1, tirs=4)
        self.joueur("Peudeminutes", self.b, minutes=30, buts=1, tirs=4)
        self.assertEqual(self.noms(trouver_similaires(self.cible)), ["Jumeau", "Proche", "Different"])

    def test_matchs_non_valides_ignores(self):
        Match.objects.update(valide_par=None)
        analyse = trouver_similaires(self.cible)
        self.assertEqual(analyse["resultats"], [])
        self.assertIn("0 apparition(s)", analyse["raison"])

    def test_calculs_par_90_minutes_et_buts_encaisses(self):
        demi = self.joueur("Demi", self.b, poste="DEF", minutes=80, buts=1)
        solide = self.joueur("Solide", self.a, poste="DEF")
        profils = construire_profils("DEF")
        self.assertAlmostEqual(profils[demi.pk]["buts"], 90 / 80)
        self.assertEqual((profils[demi.pk]["encaisses"], profils[demi.pk]["sans_but"]), (2, 0))
        self.assertEqual((profils[solide.pk]["encaisses"], profils[solide.pk]["sans_but"]), (0, 100))

    def test_gardiens_compares_sans_les_buts_marques(self):
        gardien = self.joueur("Gardien", self.a, poste="GB")
        self.joueur("Rival", self.b, poste="GB", buts=1)
        libelles = [l["libelle"] for l in trouver_similaires(gardien)["resultats"][0]["comparaison"]]
        self.assertNotIn("Buts / 90 min", libelles)
        self.assertIn("Matchs sans but encaissé (%)", libelles)

    def test_seul_a_son_poste(self):
        seul = self.joueur("Seul", self.a, poste="GB")
        analyse = trouver_similaires(seul)
        self.assertEqual(analyse["resultats"], [])
        self.assertIn("Aucun autre joueur", analyse["raison"])

    def test_indice(self):
        self.assertEqual(indice_similarite(0, 6), 100)
        self.assertEqual(indice_similarite(2, 4), 61)

    def test_page(self):
        self.client.force_login(self.admin)
        url = reverse("scoutApp:similaires")
        self.assertEqual(self.client.get(url).status_code, 200)
        reponse = self.client.get(url, {"joueur": self.cible.pk})
        self.assertContains(reponse, "Test Jumeau")
        self.assertContains(reponse, "100 %")
        self.assertEqual(self.client.get(url, {"joueur": "abc"}).status_code, 404)
        self.assertEqual(self.client.get(url, {"joueur": 999999}).status_code, 404)
        self.assertContains(self.client.get(reverse("scoutApp:recrutement")), url)

    def test_droits_d_acces(self):
        url = reverse("scoutApp:similaires")
        self.assertEqual(self.client.get(url).status_code, 302)
        for role, statut in (("SCOUT", 200), ("ENTRAINEUR", 200), ("PRESIDENT", 200), ("JOUEUR", 302), ("STAFF", 302)):
            user = Utilisateur.objects.create_user(
                email=f"{role.lower()}@droits.tn", password="Droits123!", nom="R", prenom=role, role=role,
            )
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, statut, role)

    def test_creer_un_rapport_reserve_aux_scouts(self):
        url = reverse("scoutApp:similaires") + f"?joueur={self.cible.pk}"
        for role, visible in (("SCOUT", True), ("ENTRAINEUR", False)):
            user = Utilisateur.objects.create_user(
                email=f"{role.lower()}@rapport.tn", password="Droits123!", nom="R", prenom=role, role=role,
            )
            self.client.force_login(user)
            self.assertEqual("Créer un rapport" in self.client.get(url).content.decode(), visible, role)

    def test_seuls_les_joueurs_comparables_sont_proposes(self):
        peu = self.joueur("Peudematchs", self.b, nombre=1, buts=1)
        self.client.force_login(self.admin)
        url = reverse("scoutApp:similaires")
        reponse = self.client.get(url)
        self.assertContains(reponse, "Test Cible")
        self.assertNotContains(reponse, "Test Peudematchs")
        self.assertContains(reponse, "2 autres masqués")   # lui et joueur1, le compte de démonstration
        self.assertContains(self.client.get(url, {"joueur": peu.pk}), "Comparaison impossible")   # lien direct
        recrutement = self.client.get(reverse("scoutApp:recrutement"), {"equipe_id": self.a.pk, "poste": "ATT"})
        self.assertContains(recrutement, f"{url}?joueur={self.jumeau.pk}")
        self.assertNotContains(recrutement, f"{url}?joueur={peu.pk}")
