"""Tests de la commande stats_demo_tunisie : cohérence, étiquette et suppression sans dégât."""
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from competitionApp.models import Competition, EvenementMatch, Match, StatistiqueMatch
from entraineurApp.ia_bilan import ErreurIA
from equipeApp.models import Equipe
from joueurApp.models import Joueur, Performance
from utilisateurApp.models import Utilisateur

from . import redaction_ia
from .management.commands.stats_demo_tunisie import MARQUE_TEST
from .stats_demo import joueurs_demo

T = EvenementMatch.TypeEvenement


class StatsDemoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Utilisateur.objects.create_user(
            email="admin.demo@yalla.tn", password="AdminDemo123!", nom="A", prenom="D", role="ADMIN")
        cls.a = Equipe.objects.create(nom="Demo A", ville="Tunis")
        cls.b = Equipe.objects.create(nom="Demo B", ville="Sfax")
        jour = timezone.localdate()
        cls.description = f"Saison terminée. {MARQUE_TEST}."
        cls.test, cls.vraie = (
            Competition.objects.create(nom=nom, type="Championnat", description=d,
                                       date_debut=jour - timedelta(days=90), date_fin=jour)
            for nom, d in (("Test", cls.description), ("Vraie", "Championnat national."))
        )
        cls.joueurs = {
            e.pk: [Joueur.objects.create(nom=f"{e.nom[-1]}{i}", prenom="J", email=f"{e.nom[-1]}{i}@demo.tn".lower(),
                                         poste=p, equipe=e) for i, p in enumerate(("GB", "DEF", "MIL", "MIL", "ATT", "ATT"))]
            for e in (cls.a, cls.b)
        }
        cls.matchs = [cls.match(cls.test, i) for i in range(12)]
        cls.match_vrai = cls.match(cls.vraie, 20)
        # Un match de la compétition de test a déjà une vraie fiche : il ne doit pas être complété
        cls.reelle = Performance.objects.create(joueur=cls.joueurs[cls.a.pk][4], match=cls.matchs[0], minutes_jouees=77)

    @classmethod
    def match(cls, competition, i):
        match = Match.objects.create(
            competition=competition, equipe_domicile=cls.a, equipe_exterieur=cls.b, score_domicile=2, score_exterieur=0,
            date_heure=timezone.now() - timedelta(days=i + 1), statut=Match.Statut.TERMINE, valide_par=cls.admin)
        gb, de, m1, m2, a1, a2 = cls.joueurs[cls.a.pk]
        for type_, joueur, minute, entrant in (
            (T.BUT, a1, 10, None), (T.PENALTY, a1, 30, None), (T.CARTON_JAUNE, de, 40, None),
            (T.REMPLACEMENT, m1, 60, a2), (T.CARTON_ROUGE, m2, 70, None),
        ):
            EvenementMatch.objects.create(match=match, equipe=cls.a, joueur=joueur, joueur_entrant=entrant,
                                          type_evenement=type_, minute=minute)
        for equipe, tirs in ((cls.a, 11), (cls.b, 5)):
            StatistiqueMatch.objects.create(match=match, equipe=equipe, possession=50, tirs=tirs, tirs_cadres=3,
                                            passes=300, passes_reussies=200, corners=3, fautes=9)
        return match

    def lancer(self, *options):
        sortie = StringIO()
        call_command("stats_demo_tunisie", *options, stdout=sortie)
        return sortie.getvalue()

    def test_suit_les_evenements_du_match(self):
        self.lancer()
        gb, de, m1, m2, a1, a2 = self.joueurs[self.a.pk]
        match = self.matchs[3]
        fiche = {p.joueur_id: p for p in match.performances.all()}
        self.assertEqual((fiche[a1.pk].buts, fiche[a1.pk].minutes_jouees), (2, 90))
        self.assertEqual(fiche[de.pk].cartons_jaunes, 1)
        self.assertEqual((fiche[m1.pk].minutes_jouees, fiche[m1.pk].titulaire), (60, True))
        self.assertEqual((fiche[a2.pk].minutes_jouees, fiche[a2.pk].titulaire), (30, False))
        self.assertEqual((fiche[m2.pk].minutes_jouees, fiche[m2.pk].cartons_rouges), (70, 1))

    def test_totaux_coherents(self):
        self.lancer()
        for match in self.matchs[1:]:
            for equipe, buts, tirs in ((self.a, 2, 11), (self.b, 0, 5)):
                fiches = match.performances.filter(joueur__equipe=equipe)
                self.assertEqual(sum(p.buts for p in fiches), buts)
                self.assertLessEqual(sum(p.tirs for p in fiches), tirs)
                self.assertLessEqual(sum(p.passes_decisives for p in fiches), min(buts, 1))   # pas de passe sur penalty
                self.assertTrue(all(p.tirs >= p.buts and 1 <= p.minutes_jouees <= 90 for p in fiches))

    def test_ne_touche_que_les_matchs_de_test_sans_fiche(self):
        self.lancer()
        self.assertFalse(self.match_vrai.performances.exists())
        self.assertEqual(list(self.matchs[0].performances.all()), [self.reelle])

    def test_simulation_n_enregistre_rien(self):
        self.assertIn("rien n'a été enregistré", self.lancer("--simulation"))
        self.assertEqual(Performance.objects.count(), 1)
        self.test.refresh_from_db()
        self.assertEqual(self.test.description, self.description)

    def test_supprimer_ne_retire_que_la_demo(self):
        self.lancer()
        ajoutee = Performance.objects.create(joueur=self.joueurs[self.a.pk][0], match=self.match_vrai, minutes_jouees=90)
        self.lancer("--supprimer")
        self.assertEqual(set(Performance.objects.all()), {self.reelle, ajoutee})
        self.test.refresh_from_db()
        self.assertEqual(self.test.description, self.description)
        self.assertEqual(joueurs_demo(), set())
        self.lancer()   # on peut recommencer

    def test_deuxieme_lancement_refuse(self):
        self.lancer()
        nombre = Performance.objects.count()
        with self.assertRaises(CommandError):
            self.lancer()
        self.assertEqual(Performance.objects.count(), nombre)

    def test_sans_competition_de_test(self):
        Competition.objects.update(description="")
        with self.assertRaises(CommandError):
            self.lancer()

    def test_etiquette_sur_les_pages_et_dans_les_rapports(self):
        self.client.force_login(self.admin)
        joueur = self.joueurs[self.a.pk][4]
        page = reverse("scoutApp:similaires") + f"?joueur={joueur.pk}"
        etiquette = "Statistiques de démonstration (inventées)"
        self.assertNotContains(self.client.get(page), etiquette)
        self.lancer()
        self.assertContains(self.client.get(page), etiquette)
        recrutement = reverse("scoutApp:recrutement") + f"?equipe_id={self.b.pk}&poste=ATT"
        self.assertContains(self.client.get(recrutement), etiquette)
        with mock.patch.object(redaction_ia, "appeler_gemini", side_effect=ErreurIA("x")):
            texte = redaction_ia.rediger(joueur, dict.fromkeys(redaction_ia.NOTES, 7))[0]
        self.assertIn(redaction_ia.AVERTISSEMENT_DEMO, texte)
