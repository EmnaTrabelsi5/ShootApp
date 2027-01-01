import io
import json
import shutil
import tempfile
import urllib.error
from datetime import date, datetime, timedelta
from urllib.parse import urlencode
from pathlib import Path
from unittest import mock, skipUnless

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction as transaction_test
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from equipeApp.models import Equipe
from joueurApp.models import Joueur, Performance
from utilisateurApp.models import Utilisateur

from entraineurApp.ia_bilan import ErreurIA
from entraineurApp.models import Composition, Entraineur

from . import adversaire, analyse, coach_ia, controles, dessins, importation, rapport_ia, sources, voix
from .calendrier import libelle_saison, lundi_de, saison_de
from .classement import calculer_classement
from .models import (
    Competition,
    ConversationTactique,
    CorrespondanceEquipe,
    EvenementMatch,
    ImportStatistiques,
    Match,
    RapportAnalyseIA,
    SourceDonnees,
    StatistiqueMatch,
)
from .statistiques import comparer_equipes, comparer_un_match


def date_heure(annee, mois, jour, heure=17):
    """Crée une date/heure avec le fuseau horaire du projet (Africa/Tunis)."""
    return timezone.make_aware(datetime(annee, mois, jour, heure, 0))


def isoler_copies_statsbomb(test):
    """Pendant un test, les copies locales StatsBomb vont dans un dossier temporaire vide."""
    dossier = Path(tempfile.mkdtemp(prefix="yalla-statsbomb-test-"))
    test.addCleanup(shutil.rmtree, dossier, ignore_errors=True)
    remplacement = mock.patch.object(sources, "DOSSIER_LOCAL", dossier)
    remplacement.start()
    test.addCleanup(remplacement.stop)
    return dossier


class DonneesDeTest(TestCase):
    """Données communes à tous les tests (créées avant chaque test)."""

    def setUp(self):
        isoler_copies_statsbomb(self)
        # Aucun test ne contacte vraiment StatsBomb : sans faux résultat prévu, « hors ligne »
        hors_ligne = mock.patch.object(sources, "telecharger", side_effect=sources.ErreurSource("hors ligne (test)"))
        hors_ligne.start()
        self.addCleanup(hors_ligne.stop)
        # Ni Edge-TTS (voix du rapport)
        sans_voix = mock.patch.object(voix, "ecrire_mp3", side_effect=OSError("voix coupée (test)"))
        sans_voix.start()
        self.addCleanup(sans_voix.stop)
        # Ni Gemini
        sans_ia = mock.patch.object(rapport_ia, "appeler_gemini", side_effect=ErreurIA("IA coupée (test)"))
        self.gemini = sans_ia.start()
        self.addCleanup(sans_ia.stop)
        sans_coach = mock.patch.object(coach_ia, "appeler_gemini", side_effect=ErreurIA("IA coupée (test)"))
        self.gemini_coach = sans_coach.start()
        self.addCleanup(sans_coach.stop)
        cache.clear()
        self.est = Equipe.objects.create(nom="Espérance ST", ville="Tunis")
        self.ca = Equipe.objects.create(nom="Club Africain", ville="Tunis")
        self.ess = Equipe.objects.create(nom="Étoile du Sahel", ville="Sousse")

        self.ligue = Competition.objects.create(
            nom="Ligue 1", type="Championnat",
            date_debut=date(2026, 8, 1), date_fin=date(2027, 5, 31),
        )
        self.ligue.equipes.add(self.est, self.ca)  # ESS ne participe pas

        self.match = Match.objects.create(
            competition=self.ligue, equipe_domicile=self.est, equipe_exterieur=self.ca,
            date_heure=date_heure(2026, 11, 22), lieu="Radès",
        )

        self.staff = Utilisateur.objects.create_user(
            email="staff@devai.tn", password="motdepasse123", nom="Jouini", prenom="Rayen",
            role=Utilisateur.Role.STAFF,
        )
        self.utilisateur_joueur = Utilisateur.objects.create_user(
            email="joueur@devai.tn", password="motdepasse123", nom="Msakni", prenom="Youssef",
            role=Utilisateur.Role.JOUEUR,
        )


# ---------------------------------------------------------------------------
# Règles métier des modèles
# ---------------------------------------------------------------------------

class CompetitionReglesTest(DonneesDeTest):

    def test_date_fin_avant_date_debut_refusee(self):
        competition = Competition(nom="Coupe", type="Coupe",
                                  date_debut=date(2026, 12, 1), date_fin=date(2026, 11, 1))
        with self.assertRaises(ValidationError):
            competition.full_clean()


class MatchReglesTest(DonneesDeTest):

    def nouveau_match(self, **valeurs):
        donnees = dict(competition=self.ligue, equipe_domicile=self.est,
                       equipe_exterieur=self.ca, date_heure=date_heure(2026, 12, 6))
        donnees.update(valeurs)
        return Match(**donnees)

    def test_match_valide_accepte(self):
        self.nouveau_match().full_clean()  # ne doit pas lever d'erreur

    def test_meme_equipe_refusee(self):
        with self.assertRaises(ValidationError):
            self.nouveau_match(equipe_exterieur=self.est).full_clean()

    def test_equipe_hors_competition_refusee(self):
        with self.assertRaises(ValidationError):
            self.nouveau_match(equipe_exterieur=self.ess).full_clean()

    def test_date_hors_competition_refusee(self):
        with self.assertRaises(ValidationError):
            self.nouveau_match(date_heure=date_heure(2027, 7, 1)).full_clean()

    def test_deux_matchs_le_meme_jour_refuses(self):
        # self.match a déjà lieu le 22/11 avec les mêmes équipes
        with self.assertRaises(ValidationError):
            self.nouveau_match(date_heure=date_heure(2026, 11, 22, heure=20)).full_clean()

    def test_modifier_un_match_ne_cree_pas_de_conflit_avec_lui_meme(self):
        self.match.lieu = "Stade Chedly Zouiten"
        self.match.full_clean()  # ne doit pas lever d'erreur


class EvenementReglesTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        self.joueur_est = Joueur.objects.create(email="j1@devai.tn", nom="A", prenom="Ali",
                                                poste="ATT", equipe=self.est)
        self.joueur_est_2 = Joueur.objects.create(email="j2@devai.tn", nom="B", prenom="Bilel",
                                                  poste="MIL", equipe=self.est)
        self.joueur_ca = Joueur.objects.create(email="j3@devai.tn", nom="C", prenom="Chedi",
                                               poste="DEF", equipe=self.ca)

    def evenement(self, **valeurs):
        donnees = dict(match=self.match, equipe=self.est, joueur=self.joueur_est,
                       type_evenement=EvenementMatch.TypeEvenement.BUT, minute=30)
        donnees.update(valeurs)
        return EvenementMatch(**donnees)

    def test_match_programme_refuse_les_evenements(self):
        with self.assertRaises(ValidationError):
            self.evenement().full_clean()

    def test_but_accepte_pendant_le_match(self):
        self.match.statut = Match.Statut.EN_COURS
        self.match.save()
        self.evenement().full_clean()

    def test_joueur_d_une_autre_equipe_refuse(self):
        self.match.statut = Match.Statut.EN_COURS
        self.match.save()
        with self.assertRaises(ValidationError):
            self.evenement(joueur=self.joueur_ca).full_clean()

    def test_remplacement_sans_joueur_entrant_refuse(self):
        self.match.statut = Match.Statut.EN_COURS
        self.match.save()
        with self.assertRaises(ValidationError):
            self.evenement(type_evenement=EvenementMatch.TypeEvenement.REMPLACEMENT).full_clean()

    def test_remplacement_complet_accepte(self):
        self.match.statut = Match.Statut.EN_COURS
        self.match.save()
        self.evenement(type_evenement=EvenementMatch.TypeEvenement.REMPLACEMENT,
                       joueur_entrant=self.joueur_est_2).full_clean()

    def test_minute_superieure_a_120_refusee(self):
        self.match.statut = Match.Statut.EN_COURS
        self.match.save()
        with self.assertRaises(ValidationError):
            self.evenement(minute=130).full_clean()


# ---------------------------------------------------------------------------
# Vues : droits d'accès et CRUD
# ---------------------------------------------------------------------------

class VuesMatchTest(DonneesDeTest):

    def test_visiteur_non_connecte_redirige_vers_connexion(self):
        reponse = self.client.get(reverse("competitionApp:match_list"))
        self.assertEqual(reponse.status_code, 302)

    def test_joueur_peut_consulter_le_calendrier(self):
        self.client.force_login(self.utilisateur_joueur)
        # Le calendrier affiche une semaine : on demande celle du match (22/11/2026)
        reponse = self.client.get(reverse("competitionApp:match_list"), {"semaine": "2026-11-22"})
        self.assertEqual(reponse.status_code, 200)
        self.assertContains(reponse, "Espérance ST")

    def test_joueur_ne_peut_pas_creer_de_match(self):
        self.client.force_login(self.utilisateur_joueur)
        reponse = self.client.get(reverse("competitionApp:match_create"))
        self.assertEqual(reponse.status_code, 403)

    def test_staff_cree_un_match(self):
        self.client.force_login(self.staff)
        reponse = self.client.post(reverse("competitionApp:match_create"), {
            "competition": self.ligue.pk,
            "equipe_domicile": self.ca.pk,
            "equipe_exterieur": self.est.pk,
            "date_heure": "2026-12-13T16:00",
            "lieu": "Radès",
        })
        self.assertEqual(reponse.status_code, 302)  # redirection vers le détail
        nouveau = Match.objects.get(date_heure__date=date(2026, 12, 13))
        self.assertEqual(nouveau.statut, Match.Statut.PROGRAMME)  # statut automatique

    def test_match_valide_ne_peut_plus_etre_modifie(self):
        self.match.valide_par = self.staff
        self.match.save()
        self.client.force_login(self.staff)
        reponse = self.client.get(reverse("competitionApp:match_update", args=[self.match.pk]))
        self.assertEqual(reponse.status_code, 404)

    def test_staff_supprime_un_match(self):
        self.client.force_login(self.staff)
        self.client.post(reverse("competitionApp:match_delete", args=[self.match.pk]))
        self.assertFalse(Match.objects.filter(pk=self.match.pk).exists())

    def test_staff_ajoute_un_evenement(self):
        self.match.statut = Match.Statut.EN_COURS
        self.match.save()
        joueur = Joueur.objects.create(email="j9@devai.tn", nom="D", prenom="Dali",
                                       poste="ATT", equipe=self.est)
        self.client.force_login(self.staff)
        reponse = self.client.post(
            reverse("competitionApp:evenement_create", args=[self.match.pk]),
            {"type_evenement": "BUT", "equipe": self.est.pk, "joueur": joueur.pk,
             "minute": 12, "minute_additionnelle": 0, "description": ""},
        )
        # Retour sur l'onglet « Événements » du match
        self.assertRedirects(reponse, self.match.get_absolute_url() + "?onglet=evenements")
        self.assertEqual(self.match.evenements.count(), 1)


class VuesCompetitionTest(DonneesDeTest):

    def test_suppression_refusee_si_la_competition_a_des_matchs(self):
        self.client.force_login(self.staff)
        self.client.post(reverse("competitionApp:competition_delete", args=[self.ligue.pk]))
        self.assertTrue(Competition.objects.filter(pk=self.ligue.pk).exists())

    def test_suppression_acceptee_sans_match(self):
        coupe = Competition.objects.create(nom="Coupe", type="Coupe",
                                           date_debut=date(2026, 9, 1), date_fin=date(2027, 6, 1))
        self.client.force_login(self.staff)
        self.client.post(reverse("competitionApp:competition_delete", args=[coupe.pk]))
        self.assertFalse(Competition.objects.filter(pk=coupe.pk).exists())


# ---------------------------------------------------------------------------
# Validation du résultat
# ---------------------------------------------------------------------------

class ValidationResultatTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        self.match.statut = Match.Statut.TERMINE
        self.match.save()
        self.admin = Utilisateur.objects.create_user(
            email="admin@devai.tn", password="motdepasse123", nom="Admin", prenom="Club",
            role=Utilisateur.Role.ADMIN,
        )
        self.url_validation = reverse("competitionApp:match_validation", args=[self.match.pk])
        self.url_annulation = reverse("competitionApp:match_annuler_validation", args=[self.match.pk])

    def valider(self, utilisateur, score_domicile=2, score_exterieur=1):
        self.client.force_login(utilisateur)
        return self.client.post(self.url_validation, {
            "score_domicile": score_domicile, "score_exterieur": score_exterieur,
        })

    def test_staff_valide_le_resultat(self):
        reponse = self.valider(self.staff)
        self.assertRedirects(reponse, self.match.get_absolute_url())
        self.match.refresh_from_db()
        self.assertEqual(self.match.valide_par, self.staff)
        self.assertIsNotNone(self.match.date_validation)
        self.assertEqual((self.match.score_domicile, self.match.score_exterieur), (2, 1))

    def test_score_obligatoire(self):
        reponse = self.valider(self.staff, score_domicile="", score_exterieur="")
        self.assertEqual(reponse.status_code, 200)  # formulaire réaffiché avec les erreurs
        self.match.refresh_from_db()
        self.assertFalse(self.match.est_valide)

    def test_valide_par_ne_peut_pas_etre_force_dans_la_requete(self):
        self.client.force_login(self.staff)
        self.client.post(self.url_validation, {
            "score_domicile": 1, "score_exterieur": 0, "valide_par": self.utilisateur_joueur.pk,
        })
        self.match.refresh_from_db()
        self.assertEqual(self.match.valide_par, self.staff)  # le champ envoyé est ignoré

    def test_joueur_ne_peut_pas_valider(self):
        self.client.force_login(self.utilisateur_joueur)
        self.assertEqual(self.client.get(self.url_validation).status_code, 403)

    def test_match_non_termine_ne_peut_pas_etre_valide(self):
        self.match.statut = Match.Statut.PROGRAMME
        self.match.save()
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url_validation).status_code, 404)

    def test_match_deja_valide_ne_peut_pas_etre_revalide(self):
        self.valider(self.staff)
        self.assertEqual(self.client.get(self.url_validation).status_code, 404)

    def test_score_pre_rempli_depuis_les_evenements(self):
        buteur = Joueur.objects.create(email="b@devai.tn", nom="B", prenom="Buteur",
                                       poste="ATT", equipe=self.est)
        EvenementMatch.objects.create(match=self.match, equipe=self.est, joueur=buteur,
                                      type_evenement=EvenementMatch.TypeEvenement.BUT, minute=10)
        self.client.force_login(self.staff)
        reponse = self.client.get(self.url_validation)
        self.assertEqual(reponse.context["form"].initial["score_domicile"], 1)
        self.assertEqual(reponse.context["form"].initial["score_exterieur"], 0)

    def test_match_valide_ne_peut_plus_etre_supprime(self):
        self.valider(self.staff)
        reponse = self.client.post(reverse("competitionApp:match_delete", args=[self.match.pk]))
        self.assertEqual(reponse.status_code, 404)
        self.assertTrue(Match.objects.filter(pk=self.match.pk).exists())

    def test_staff_ne_peut_pas_annuler_la_validation(self):
        self.valider(self.staff)
        self.assertEqual(self.client.post(self.url_annulation).status_code, 403)

    def test_admin_annule_la_validation(self):
        self.valider(self.staff)
        self.client.force_login(self.admin)
        reponse = self.client.post(self.url_annulation)
        self.assertRedirects(reponse, self.match.get_absolute_url())
        self.match.refresh_from_db()
        self.assertFalse(self.match.est_valide)
        self.assertIsNone(self.match.date_validation)
        self.assertEqual(self.match.score_domicile, 2)  # le score est conservé


# ---------------------------------------------------------------------------
# Classement
# ---------------------------------------------------------------------------

class ClassementTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        self.ligue.equipes.add(self.ess)

    def match_valide(self, domicile, exterieur, jour, score_domicile, score_exterieur, valide=True):
        return Match.objects.create(
            competition=self.ligue, equipe_domicile=domicile, equipe_exterieur=exterieur,
            date_heure=date_heure(2026, 12, jour), statut=Match.Statut.TERMINE,
            score_domicile=score_domicile, score_exterieur=score_exterieur,
            valide_par=self.staff if valide else None,
        )

    def test_points_et_ordre_du_classement(self):
        self.match_valide(self.est, self.ca, 1, 2, 1)    # EST gagne
        self.match_valide(self.ess, self.est, 8, 0, 0)   # nul
        self.match_valide(self.ca, self.ess, 15, 3, 0)   # CA gagne
        classement = calculer_classement(self.ligue)

        self.assertEqual([ligne.equipe for ligne in classement], [self.est, self.ca, self.ess])
        est = classement[0]
        self.assertEqual((est.joues, est.victoires, est.nuls, est.defaites), (2, 1, 1, 0))
        self.assertEqual((est.buts_pour, est.buts_contre, est.difference, est.points), (2, 1, 1, 4))
        self.assertEqual(classement[1].points, 3)
        self.assertEqual(classement[2].points, 1)
        self.assertEqual([ligne.rang for ligne in classement], [1, 2, 3])

    def test_les_matchs_non_valides_ne_comptent_pas(self):
        self.match_valide(self.est, self.ca, 1, 5, 0, valide=False)
        classement = calculer_classement(self.ligue)
        self.assertTrue(all(ligne.joues == 0 and ligne.points == 0 for ligne in classement))

    def test_departage_par_difference_de_buts(self):
        self.match_valide(self.est, self.ess, 1, 1, 0)   # EST +1
        self.match_valide(self.ca, self.ess, 8, 4, 0)    # CA +4 (même nombre de points)
        classement = calculer_classement(self.ligue)
        self.assertEqual(classement[0].equipe, self.ca)
        self.assertEqual(classement[1].equipe, self.est)

    def test_equipe_sans_match_apparait_avec_zero_point(self):
        classement = calculer_classement(self.ligue)
        self.assertEqual(len(classement), 3)

    def test_page_de_la_competition_affiche_le_classement(self):
        self.match_valide(self.est, self.ca, 1, 2, 1)
        self.client.force_login(self.utilisateur_joueur)
        reponse = self.client.get(reverse("competitionApp:competition_detail", args=[self.ligue.pk]),
                                  {"onglet": "classement"})
        self.assertContains(reponse, 'id="classement"')
        self.assertEqual(reponse.context["classement"][0].equipe, self.est)


# ---------------------------------------------------------------------------
# StatistiqueMatch : règles du modèle
# ---------------------------------------------------------------------------

def valeurs_stats(**modifs):
    """Statistiques valides par défaut, modifiables pour chaque test."""
    valeurs = dict(possession=50, tirs=10, tirs_cadres=4, passes=400, passes_reussies=320,
                   corners=5, fautes=12)
    valeurs.update(modifs)
    return valeurs


class StatistiqueMatchReglesTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        self.match.statut = Match.Statut.TERMINE
        self.match.save()

    def stat(self, equipe=None, **modifs):
        return StatistiqueMatch(match=self.match, equipe=equipe or self.est, **valeurs_stats(**modifs))

    def test_statistique_valide_acceptee(self):
        self.stat().full_clean()

    def test_plus_de_tirs_cadres_que_de_tirs_refuse(self):
        with self.assertRaises(ValidationError):
            self.stat(tirs=3, tirs_cadres=5).full_clean()

    def test_plus_de_passes_reussies_que_de_passes_refuse(self):
        with self.assertRaises(ValidationError):
            self.stat(passes=100, passes_reussies=150).full_clean()

    def test_possession_superieure_a_100_refusee(self):
        with self.assertRaises(ValidationError):
            self.stat(possession=120).full_clean()

    def test_equipe_qui_ne_joue_pas_le_match_refusee(self):
        with self.assertRaises(ValidationError):
            self.stat(equipe=self.ess).full_clean()

    def test_match_non_termine_refuse(self):
        self.match.statut = Match.Statut.PROGRAMME
        self.match.save()
        with self.assertRaises(ValidationError):
            self.stat().full_clean()

    def test_une_seule_ligne_par_match_et_equipe(self):
        self.stat().save()
        with self.assertRaises(ValidationError):
            self.stat().full_clean()  # la contrainte d'unicité est vérifiée

    def test_precisions(self):
        stat = self.stat(tirs=10, tirs_cadres=4, passes=400, passes_reussies=320)
        self.assertEqual((stat.precision_tirs, stat.precision_passes), (40, 80))
        self.assertIsNone(self.stat(tirs=0, tirs_cadres=0).precision_tirs)


# ---------------------------------------------------------------------------
# Saisie manuelle des statistiques : supprimée (redirection vers l'import)
# ---------------------------------------------------------------------------

class SaisieStatistiquesTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        self.match.statut = Match.Statut.TERMINE
        self.match.save()
        self.url = reverse("competitionApp:match_statistiques", args=[self.match.pk])

    def donnees(self, possession_domicile=60, possession_exterieur=40):
        donnees = {}
        for prefixe, possession in [("domicile", possession_domicile), ("exterieur", possession_exterieur)]:
            for champ, valeur in valeurs_stats(possession=possession).items():
                donnees[f"{prefixe}-{champ}"] = valeur
        return donnees

    def test_saisie_manuelle_redirige_vers_l_import(self):
        self.client.force_login(self.staff)
        url_import = reverse("competitionApp:import_choix", args=[self.match.pk])
        self.assertRedirects(self.client.get(self.url), url_import)
        reponse = self.client.post(self.url, self.donnees())
        self.assertRedirects(reponse, url_import)
        self.assertEqual(self.match.statistiques.count(), 0)  # rien n'est enregistré à la main

    def test_onglet_statistiques_sans_bouton_de_saisie(self):
        self.client.force_login(self.staff)
        reponse = self.client.get(self.match.get_absolute_url() + "?onglet=statistiques")
        self.assertNotContains(reponse, self.url)
        self.assertNotContains(reponse, "Saisir les statistiques")
        self.assertContains(reponse, reverse("competitionApp:import_choix", args=[self.match.pk]))

    def test_joueur_ne_peut_pas_saisir(self):
        self.client.force_login(self.utilisateur_joueur)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_match_valide_verrouille_les_statistiques(self):
        self.match.valide_par = self.staff
        self.match.save()
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(self.url, self.donnees()).status_code, 404)

    def test_detail_du_match_affiche_la_comparaison(self):
        for equipe, possession in [(self.match.equipe_domicile, 60), (self.match.equipe_exterieur, 40)]:
            StatistiqueMatch.objects.create(match=self.match, equipe=equipe, **valeurs_stats(possession=possession))
        self.client.force_login(self.staff)
        reponse = self.client.get(self.match.get_absolute_url())
        self.assertEqual(reponse.context["comparaison_match"][0]["valeur_a"], 60)  # possession


class SaisiePerformancesTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        self.match.statut = Match.Statut.TERMINE
        self.match.save()
        self.joueur_est = Joueur.objects.create(
            email="performance.est@devai.tn",
            password="motdepasse123",
            nom="Ben Ali",
            prenom="Sami",
            poste=Joueur.Poste.ATTAQUANT,
            equipe=self.est,
        )
        self.joueur_ca = Joueur.objects.create(
            email="performance.ca@devai.tn",
            password="motdepasse123",
            nom="Trabelsi",
            prenom="Amine",
            poste=Joueur.Poste.MILIEU,
            equipe=self.ca,
        )
        self.url = reverse("competitionApp:match_performances", args=[self.match.pk])

    def donnees(self, minutes_est=90, buts_est=1, minutes_ca=0):
        donnees = {}
        valeurs = {
            self.joueur_est.pk: {
                "titulaire": "on" if minutes_est else "",
                "minutes_jouees": minutes_est,
                "buts": buts_est,
                "passes_decisives": 0,
                "tirs": 2 if minutes_est else 0,
                "cartons_jaunes": 0,
                "cartons_rouges": 0,
            },
            self.joueur_ca.pk: {
                "titulaire": "",
                "minutes_jouees": minutes_ca,
                "buts": 0,
                "passes_decisives": 0,
                "tirs": 0,
                "cartons_jaunes": 0,
                "cartons_rouges": 0,
            },
        }
        for joueur_id, champs in valeurs.items():
            for champ, valeur in champs.items():
                donnees[f"joueur-{joueur_id}-{champ}"] = valeur
        return donnees

    def test_staff_enregistre_les_performances_sans_lignes_vides(self):
        self.client.force_login(self.staff)
        reponse = self.client.post(self.url, self.donnees())
        self.assertRedirects(
            reponse,
            self.match.get_absolute_url() + "?onglet=statistiques",
        )
        self.assertEqual(Performance.objects.filter(match=self.match).count(), 1)
        performance = Performance.objects.get(match=self.match, joueur=self.joueur_est)
        self.assertEqual((performance.minutes_jouees, performance.buts), (90, 1))

    def test_nouvelle_saisie_met_a_jour_sans_doublon(self):
        self.client.force_login(self.staff)
        self.client.post(self.url, self.donnees())
        self.client.post(self.url, self.donnees(minutes_est=75, buts_est=0))
        self.assertEqual(Performance.objects.filter(match=self.match).count(), 1)
        performance = Performance.objects.get(match=self.match, joueur=self.joueur_est)
        self.assertEqual((performance.minutes_jouees, performance.buts), (75, 0))

    def test_statistiques_invalides_ne_sont_pas_enregistrees(self):
        self.client.force_login(self.staff)
        reponse = self.client.post(self.url, self.donnees(minutes_est=-1))
        self.assertEqual(reponse.status_code, 200)
        groupe = reponse.context["groupes_performances"][0]
        formulaire = next(
            ligne["form"]
            for ligne in groupe["lignes"]
            if ligne["joueur"] == self.joueur_est
        )
        self.assertIn("minutes_jouees", formulaire.errors)
        self.assertFalse(Performance.objects.filter(match=self.match).exists())

    def test_joueur_ne_peut_pas_saisir_les_performances(self):
        self.client.force_login(self.utilisateur_joueur)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_match_valide_verrouille_les_performances(self):
        self.match.valide_par = self.staff
        self.match.save()
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(self.url, self.donnees()).status_code, 404)


# ---------------------------------------------------------------------------
# Comparateur de performances
# ---------------------------------------------------------------------------

class ComparateurTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        self.coupe = Competition.objects.create(nom="Coupe", type="Coupe",
                                                date_debut=date(2026, 8, 1), date_fin=date(2027, 5, 31))

    def match_avec_stats(self, competition, jour, stats_est, stats_ca, valide=True):
        match = Match.objects.create(
            competition=competition, equipe_domicile=self.est, equipe_exterieur=self.ca,
            date_heure=date_heure(2026, 12, jour), statut=Match.Statut.TERMINE,
            score_domicile=1, score_exterieur=0, valide_par=self.staff if valide else None,
        )
        StatistiqueMatch.objects.create(match=match, equipe=self.est, **valeurs_stats(**stats_est))
        StatistiqueMatch.objects.create(match=match, equipe=self.ca, **valeurs_stats(**stats_ca))
        return match

    def test_moyennes_et_precision_ponderee(self):
        # EST : 2 tirs cadrés / 2 tirs, puis 2 / 18 -> précision = 4/20 = 20 % (et non (100+11)/2)
        self.match_avec_stats(self.ligue, 1, dict(possession=60, tirs=2, tirs_cadres=2),
                              dict(possession=40))
        self.match_avec_stats(self.ligue, 8, dict(possession=40, tirs=18, tirs_cadres=2),
                              dict(possession=60))
        resultat = comparer_equipes(self.est, self.ca)
        lignes = {ligne["libelle"]: ligne for ligne in resultat["lignes"]}
        self.assertEqual(resultat["nb_matchs_a"], 2)
        self.assertEqual(lignes["Possession"]["valeur_a"], 50)
        self.assertEqual(lignes["Tirs"]["valeur_a"], 10)
        self.assertEqual(lignes["Précision des tirs"]["valeur_a"], 20)

    def test_seuls_les_matchs_valides_comptent(self):
        self.match_avec_stats(self.ligue, 1, {}, {}, valide=False)
        self.assertEqual(comparer_equipes(self.est, self.ca)["nb_matchs_a"], 0)

    def test_filtres_competition_et_periode(self):
        self.match_avec_stats(self.ligue, 1, {}, {})
        self.match_avec_stats(self.coupe, 20, {}, {})
        self.assertEqual(comparer_equipes(self.est, self.ca, competition=self.coupe)["nb_matchs_a"], 1)
        resultat = comparer_equipes(self.est, self.ca, date_debut=date(2026, 12, 10))
        self.assertEqual(resultat["nb_matchs_a"], 1)

    def test_moins_de_fautes_est_meilleur(self):
        self.match_avec_stats(self.ligue, 1, dict(fautes=8), dict(fautes=15))
        lignes = {ligne["libelle"]: ligne for ligne in comparer_equipes(self.est, self.ca)["lignes"]}
        self.assertEqual(lignes["Fautes"]["meilleur"], "a")

    def test_comparaison_d_un_match_sans_statistiques(self):
        self.assertIsNone(comparer_un_match(self.match))

    def test_page_comparateur(self):
        self.match_avec_stats(self.ligue, 1, {}, {})
        self.client.force_login(self.utilisateur_joueur)  # consultation ouverte à tous les rôles
        url = reverse("competitionApp:comparateur")
        self.assertEqual(self.client.get(url).status_code, 200)
        reponse = self.client.get(url, {"equipe_a": self.est.pk, "equipe_b": self.ca.pk})
        self.assertEqual(reponse.context["comparaison"]["nb_matchs_b"], 1)

    def test_meme_equipe_refusee(self):
        self.client.force_login(self.staff)
        reponse = self.client.get(reverse("competitionApp:comparateur"),
                                  {"equipe_a": self.est.pk, "equipe_b": self.est.pk})
        self.assertNotIn("comparaison", reponse.context)
        self.assertTrue(reponse.context["form"].errors)


# ---------------------------------------------------------------------------
# Calendrier par semaine et compétitions par saison
# ---------------------------------------------------------------------------

class CalendrierSemaineTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        self.client.force_login(self.utilisateur_joueur)
        self.url = reverse("competitionApp:match_list")
        # Deuxième match dans la même semaine (vendredi 20/11, le premier est le dimanche 22/11)
        self.match_vendredi = Match.objects.create(
            competition=self.ligue, equipe_domicile=self.ca, equipe_exterieur=self.est,
            date_heure=date_heure(2026, 11, 20), lieu="Radès",
        )

    def test_outils_de_calendrier(self):
        self.assertEqual(lundi_de(date(2026, 11, 22)), date(2026, 11, 16))
        self.assertEqual(saison_de(date(2026, 7, 1)), 2026)
        self.assertEqual(saison_de(date(2026, 6, 30)), 2025)
        self.assertEqual(libelle_saison(2025), "2025-2026")

    def test_matchs_regroupes_par_jour(self):
        reponse = self.client.get(self.url, {"semaine": "2026-11-18"})  # n'importe quel jour de la semaine
        self.assertEqual(reponse.context["lundi"], date(2026, 11, 16))
        jours = reponse.context["jours"]
        self.assertEqual([jour["date"] for jour in jours], [date(2026, 11, 20), date(2026, 11, 22)])
        self.assertEqual(jours[0]["matchs"], [self.match_vendredi])

    def test_mini_calendrier_pour_choisir_une_semaine(self):
        reponse = self.client.get(self.url, {"semaine": "2026-11-18", "competition": self.ligue.pk})
        # Jours avec match (marqués d'un point) et adresse modèle qui garde les filtres
        self.assertIn("2026-11-20", reponse.context["jours_avec_matchs"])
        self.assertIn("2026-11-22", reponse.context["jours_avec_matchs"])
        modele = reponse.context["url_semaine_modele"]
        self.assertIn("semaine=AAAA-MM-JJ", modele)
        self.assertIn(f"competition={self.ligue.pk}", modele)
        self.assertContains(reponse, 'id="mini-cal"')
        self.assertContains(reponse, 'data-lundi="2026-11-16"')
        self.assertContains(reponse, 'id="jours-avec-matchs"')

    def test_semaine_vide_propose_le_prochain_match(self):
        reponse = self.client.get(self.url, {"semaine": "2026-11-02"})
        self.assertEqual(reponse.context["jours"], [])
        self.assertEqual(reponse.context["match_suivant"], self.match_vendredi)
        self.assertIn("semaine=2026-11-16", reponse.context["url_match_suivant"])
        self.assertContains(reponse, "Prochain match le")

    def test_pastilles_de_statut_gardent_la_semaine(self):
        self.match.statut = Match.Statut.TERMINE
        self.match.save()
        reponse = self.client.get(self.url, {"semaine": "2026-11-16", "statut": "TERMINE"})
        self.assertEqual(list(reponse.context["match_list"]), [self.match])
        pastilles = {p["libelle"]: p for p in reponse.context["pastilles_statut"]}
        self.assertEqual(pastilles["Tous"]["nombre"], 2)
        self.assertTrue(pastilles["Terminé"]["actif"])
        self.assertIn("semaine=2026-11-16", pastilles["Tous"]["url"])
        self.assertNotIn("statut=", pastilles["Tous"]["url"])

    def test_filtre_equipe_et_mon_equipe(self):
        coach = Entraineur(email="coach.liste@devai.tn", nom="Coach", prenom="Liste", role=Utilisateur.Role.ENTRAINEUR, equipe=self.est)
        coach.set_password("motdepasse123")
        coach.save()
        self.client.force_login(coach)
        reponse = self.client.get(self.url, {"semaine": "2026-11-16"})
        self.assertEqual(reponse.context["mes_equipes"], [self.est])           # « Mon équipe » en tête du menu
        self.assertNotIn(self.est, reponse.context["equipes_filtre"])          # pas deux fois dans le menu
        self.assertContains(reponse, "Seulement Espérance ST")
        reponse = self.client.get(self.url, {"semaine": "2026-11-16", "equipe": self.est.pk})
        self.assertEqual(len(reponse.context["match_list"]), 2)
        self.assertContains(reponse, "Effacer les filtres")
        reponse = self.client.get(self.url, {"semaine": "2026-11-16", "equipe": self.ess.pk})
        self.assertEqual(list(reponse.context["match_list"]), [])
        # Le statut est maintenant un menu déroulant
        self.assertContains(reponse, '<select name="statut"')
        self.assertContains(reponse, 'name="equipe"')

    def test_semaine_invalide_affiche_la_semaine_courante(self):
        reponse = self.client.get(self.url, {"semaine": "pas-une-date"})
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(reponse.context["lundi"], lundi_de(timezone.localdate()))

    def test_carte_entierement_cliquable_sans_bouton_details(self):
        reponse = self.client.get(self.url, {"semaine": "2026-11-16"})
        self.assertContains(reponse, 'class="carte-lien" href="%s"' % self.match.get_absolute_url())
        self.assertNotContains(reponse, "<span>Détails</span>")


class CompetitionsSaisonTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        self.client.force_login(self.utilisateur_joueur)
        self.url = reverse("competitionApp:competition_list")
        self.ancienne = Competition.objects.create(
            nom="Ligue 1 (ancienne)", type="Championnat",
            date_debut=date(2025, 8, 1), date_fin=date(2026, 5, 31),
        )

    def test_filtre_par_saison(self):
        reponse = self.client.get(self.url, {"saison": "2026"})
        self.assertEqual(list(reponse.context["competition_list"]), [self.ligue])
        self.assertEqual(reponse.context["saison_choisie"], "2026-2027")
        reponse = self.client.get(self.url, {"saison": "2025"})
        self.assertEqual(list(reponse.context["competition_list"]), [self.ancienne])

    def test_saison_par_defaut_est_la_saison_en_cours(self):
        reponse = self.client.get(self.url)
        attendu = libelle_saison(saison_de(timezone.localdate()))
        self.assertEqual(reponse.context["saison_choisie"], attendu)

    def test_saison_vide_propose_la_plus_proche(self):
        reponse = self.client.get(self.url, {"saison": "2030"})
        self.assertEqual(list(reponse.context["competition_list"]), [])
        self.assertEqual(reponse.context["saison_proche"], "2026-2027")


# ---------------------------------------------------------------------------
# Classement : départage (confrontations directes, fair-play) et podium
# ---------------------------------------------------------------------------

class DepartageEtPodiumTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        self.ligue.equipes.add(self.ess)

    match_valide = ClassementTest.match_valide  # même outil que ClassementTest

    def test_confrontation_directe_avant_difference_de_buts(self):
        self.match_valide(self.ca, self.est, 1, 1, 0)    # CA bat EST
        self.match_valide(self.est, self.ess, 8, 5, 0)   # EST : meilleure différence (+4 contre +1)
        classement = calculer_classement(self.ligue)
        self.assertEqual([ligne.equipe for ligne in classement[:2]], [self.ca, self.est])
        self.assertEqual(classement[1].departage, "les confrontations directes (points)")

    def test_fair_play_si_tout_est_egal(self):
        match = self.match_valide(self.est, self.ca, 1, 1, 1)
        EvenementMatch.objects.create(match=match, equipe=self.est, type_evenement="CJ", minute=30)
        classement = calculer_classement(self.ligue)
        self.assertEqual([ligne.equipe for ligne in classement[:2]], [self.ca, self.est])
        self.assertEqual(classement[1].departage, "le fair-play (moins de cartons)")

    def test_jamais_deux_equipes_au_meme_rang(self):
        self.match_valide(self.est, self.ca, 1, 0, 0)
        rangs = [ligne.rang for ligne in calculer_classement(self.ligue)]
        self.assertEqual(rangs, [1, 2, 3])

    def test_podium_affiche_2e_1er_3e(self):
        self.match_valide(self.est, self.ca, 1, 2, 1)
        self.match_valide(self.ess, self.est, 8, 0, 0)
        self.match_valide(self.ca, self.ess, 15, 3, 0)
        self.client.force_login(self.utilisateur_joueur)
        reponse = self.client.get(reverse("competitionApp:competition_detail", args=[self.ligue.pk]))
        self.assertEqual([ligne.rang for ligne in reponse.context["podium"]], [2, 1, 3])
        self.assertContains(reponse, 'class="podium"')

    def test_pas_de_podium_sans_match_joue(self):
        self.client.force_login(self.utilisateur_joueur)
        reponse = self.client.get(reverse("competitionApp:competition_detail", args=[self.ligue.pk]))
        self.assertNotIn("podium", reponse.context)


# ---------------------------------------------------------------------------
# Détail d'un match : onglets, frise, faits, radar, écart à la moyenne
# ---------------------------------------------------------------------------

class OngletsMatchTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        self.client.force_login(self.utilisateur_joueur)

    def terminer(self, match, score=(2, 0), valide=True):
        match.statut = Match.Statut.TERMINE
        match.score_domicile, match.score_exterieur = score
        match.valide_par = self.staff if valide else None
        match.save()

    def ajouter_stats(self, match, possession_est=60):
        StatistiqueMatch.objects.create(match=match, equipe=self.est, **valeurs_stats(possession=possession_est))
        StatistiqueMatch.objects.create(match=match, equipe=self.ca, **valeurs_stats(possession=100 - possession_est))

    def test_onglet_par_defaut(self):
        url = self.match.get_absolute_url()
        self.assertEqual(self.client.get(url).context["onglet"], "evenements")  # match programmé
        self.terminer(self.match, valide=False)
        self.assertEqual(self.client.get(url).context["onglet"], "resume")      # match terminé
        self.assertEqual(self.client.get(url, {"onglet": "statistiques"}).context["onglet"], "statistiques")
        self.assertEqual(self.client.get(url, {"onglet": "nimporte"}).context["onglet"], "resume")

    def test_resume_frise_et_faits(self):
        self.terminer(self.match, score=(1, 0))
        EvenementMatch.objects.create(match=self.match, equipe=self.est, type_evenement="BUT", minute=82)
        reponse = self.client.get(self.match.get_absolute_url())
        reperes = reponse.context["frise"]["reperes"]
        self.assertEqual(len(reperes), 1)
        self.assertEqual(reperes[0]["cote"], "domicile")
        titres = [fait["titre"] for fait in reponse.context["faits"]]
        self.assertIn("Tournant tardif", titres)

    def test_radar_present_avec_les_statistiques(self):
        self.terminer(self.match)
        self.ajouter_stats(self.match)
        reponse = self.client.get(self.match.get_absolute_url(), {"onglet": "statistiques"})
        self.assertIn("radar", reponse.context)
        self.assertContains(reponse, 'class="radar-a"')

    def test_ecart_a_la_moyenne_sans_compter_le_match(self):
        self.terminer(self.match)
        self.ajouter_stats(self.match, possession_est=40)
        autre = Match.objects.create(
            competition=self.ligue, equipe_domicile=self.est, equipe_exterieur=self.ca,
            date_heure=date_heure(2026, 12, 6), lieu="Radès",
        )
        self.terminer(autre)
        self.ajouter_stats(autre, possession_est=60)
        reponse = self.client.get(autre.get_absolute_url(), {"onglet": "statistiques", "vue": "moyenne"})
        bloc_est = reponse.context["ecarts"][0]
        self.assertEqual(bloc_est["nb_matchs"], 1)  # seul l'autre match compte
        possession = bloc_est["lignes"][0]
        self.assertEqual((possession["valeur"], possession["moyenne"], possession["ecart"]), (60, 40, 20))
        self.assertEqual(possession["sens"], "mieux")


class ComparateurEnrichiTest(DonneesDeTest):

    match_avec_stats = ComparateurTest.match_avec_stats  # même outil que ComparateurTest

    def test_radar_forme_et_confrontations(self):
        self.match_avec_stats(self.ligue, 1, {}, {})     # EST gagne 1-0
        self.match_avec_stats(self.ligue, 8, {}, {})
        self.client.force_login(self.utilisateur_joueur)
        reponse = self.client.get(reverse("competitionApp:comparateur"),
                                  {"equipe_a": self.est.pk, "equipe_b": self.ca.pk})
        self.assertIn("radar", reponse.context)
        formes = reponse.context["formes"]
        self.assertEqual([r["lettre"] for r in formes[0]["forme"]], ["V", "V"])
        self.assertEqual([r["lettre"] for r in formes[1]["forme"]], ["D", "D"])
        confrontations = reponse.context["confrontations"]
        self.assertEqual((confrontations["victoires_a"], confrontations["nuls"], confrontations["victoires_b"]), (2, 0, 0))


# ---------------------------------------------------------------------------
# Détail d'une compétition en onglets + comparateur pré-rempli
# ---------------------------------------------------------------------------

class OngletsCompetitionTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        self.client.force_login(self.utilisateur_joueur)
        self.url = reverse("competitionApp:competition_detail", args=[self.ligue.pk])

    def test_onglet_par_defaut_apercu(self):
        reponse = self.client.get(self.url)
        self.assertEqual(reponse.context["onglet"], "apercu")
        self.assertNotContains(reponse, 'id="classement"')
        self.assertEqual(self.client.get(self.url, {"onglet": "nimporte"}).context["onglet"], "apercu")

    def test_onglet_matchs_separe_a_venir_et_joues(self):
        joue = Match.objects.create(
            competition=self.ligue, equipe_domicile=self.ca, equipe_exterieur=self.est,
            date_heure=date_heure(2026, 10, 4), statut=Match.Statut.TERMINE,
            score_domicile=1, score_exterieur=1,
        )
        reponse = self.client.get(self.url, {"onglet": "matchs"})
        self.assertEqual(list(reponse.context["matchs_a_venir"]), [self.match])
        self.assertEqual(list(reponse.context["matchs_joues"]), [joue])
        self.assertContains(reponse, "À venir")

    def test_confettis_seulement_si_la_competition_est_terminee(self):
        self.ligue.date_fin = date(2026, 1, 31)
        self.ligue.date_debut = date(2025, 8, 1)
        self.ligue.save()
        self.match.date_heure = date_heure(2025, 12, 1)
        self.match.statut = Match.Statut.TERMINE
        self.match.score_domicile, self.match.score_exterieur = 2, 0
        self.match.valide_par = self.staff
        self.match.save()
        reponse = self.client.get(self.url)
        self.assertTrue(reponse.context["competition_terminee"])
        self.assertContains(reponse, "data-confettis")
        self.assertContains(reponse, "Champion")

    def test_lien_comparer_pre_remplit_la_competition_sans_erreur(self):
        reponse = self.client.get(reverse("competitionApp:comparateur"), {"competition": self.ligue.pk})
        form = reponse.context["form"]
        self.assertFalse(form.is_bound)
        self.assertEqual(str(form.initial["competition"]), str(self.ligue.pk))
        self.assertNotIn("comparaison", reponse.context)


# ---------------------------------------------------------------------------
# Import des statistiques : modèles (journal et correspondances)
# ---------------------------------------------------------------------------

class ModelesImportTest(DonneesDeTest):

    def nouvel_import(self, statut=ImportStatistiques.Statut.APPLIQUE, quand=None):
        return ImportStatistiques.objects.create(
            match=self.match, auteur=self.staff, source=SourceDonnees.CSV,
            mode=ImportStatistiques.Mode.FICHIER, nom_fichier="stats.csv", empreinte="a" * 64,
            statut=statut, date_application=quand,
        )

    def test_un_nom_externe_ne_designe_qu_une_equipe_par_source(self):
        CorrespondanceEquipe.objects.create(source=SourceDonnees.STATSBOMB, nom_externe="Barcelona", equipe=self.est)
        # Même nom, autre source : autorisé
        CorrespondanceEquipe.objects.create(source=SourceDonnees.CSV, nom_externe="Barcelona", equipe=self.ca)
        with self.assertRaises(IntegrityError), transaction_test.atomic():
            CorrespondanceEquipe.objects.create(source=SourceDonnees.STATSBOMB, nom_externe="Barcelona", equipe=self.ca)

    def test_un_import_commence_en_brouillon(self):
        import_ = self.nouvel_import(statut=ImportStatistiques.Statut.BROUILLON)
        self.assertTrue(import_.est_brouillon)
        self.assertEqual(import_.donnees, {})
        self.assertEqual(import_.avertissements, [])

    def test_seul_le_dernier_import_applique_est_annulable(self):
        ancien = self.nouvel_import(quand=timezone.now() - timedelta(hours=1))
        recent = self.nouvel_import(quand=timezone.now())
        self.nouvel_import(statut=ImportStatistiques.Statut.BROUILLON)  # un brouillon ne compte pas
        self.assertTrue(recent.est_dernier_applique())
        self.assertFalse(ancien.est_dernier_applique())


# ---------------------------------------------------------------------------
# Import des statistiques : lecture (Extraire / Transformer) et contrôles
# ---------------------------------------------------------------------------

def evenement(type_, equipe, **details):
    """Fabrique un événement au format StatsBomb (version réduite)."""
    return {"type": {"name": type_}, "team": {"name": equipe}, "period": details.pop("period", 1), **details}


FICHIER_DEMO = Path(settings.BASE_DIR) / "data_demo" / "events" / "15946.json"


class LectureStatsBombTest(SimpleTestCase):

    def lire(self, evenements):
        return importation.lire_statsbomb(json.dumps(evenements).encode())

    def test_calcul_des_statistiques(self):
        donnees = self.lire([
            evenement("Pass", "A", **{"pass": {}}),
            evenement("Pass", "A", **{"pass": {"outcome": {"name": "Incomplete"}}}),
            evenement("Pass", "B", **{"pass": {"type": {"name": "Corner"}}}),
            evenement("Shot", "A", shot={"outcome": {"name": "Goal"}}),
            evenement("Shot", "A", shot={"outcome": {"name": "Off T"}}),
            evenement("Foul Committed", "B"),
        ])
        equipe_a, equipe_b = donnees["equipes"]
        self.assertEqual(equipe_a["stats"]["passes"], 2)
        self.assertEqual(equipe_a["stats"]["passes_reussies"], 1)
        self.assertEqual((equipe_a["stats"]["tirs"], equipe_a["stats"]["tirs_cadres"], equipe_a["buts"]), (2, 1, 1))
        self.assertEqual((equipe_b["stats"]["corners"], equipe_b["stats"]["fautes"]), (1, 1))
        self.assertEqual(equipe_a["stats"]["possession"] + equipe_b["stats"]["possession"], 100)

    def test_csc_comptes_et_tirs_au_but_ignores(self):
        donnees = self.lire([
            evenement("Own Goal For", "B"),
            evenement("Shot", "A", period=5, shot={"outcome": {"name": "Goal"}}),
            evenement("Pass", "A", **{"pass": {}}),
        ])
        # Les équipes sont dans l'ordre d'apparition du fichier : on les retrouve par leur nom
        par_nom = {e["nom"]: e for e in donnees["equipes"]}
        self.assertEqual((par_nom["A"]["buts"], par_nom["B"]["buts"]), (0, 1))
        self.assertEqual(par_nom["A"]["stats"]["tirs"], 0)  # le tir au but (période 5) ne compte pas

    def test_fichier_invalide(self):
        for contenu in [b"pas du json", b'{"cle": 1}', json.dumps([evenement("Pass", "A")]).encode()]:
            with self.assertRaises(importation.ErreurFormat):
                importation.lire_statsbomb(contenu)

    @skipUnless(FICHIER_DEMO.exists(), "fichier de démonstration absent")
    def test_vrai_match_barcelona_alaves(self):
        donnees = importation.lire_statsbomb(FICHIER_DEMO.read_bytes())
        barcelone, alaves = donnees["equipes"]
        self.assertEqual((barcelone["nom"], barcelone["buts"], alaves["buts"]), ("Barcelona", 3, 0))
        self.assertEqual(barcelone["stats"]["passes"], 917)
        self.assertEqual(barcelone["stats"]["possession"], 81)


class LectureCsvTest(SimpleTestCase):

    def test_modele_telechargeable_se_relit(self):
        donnees = importation.lire_csv(importation.modele_csv().encode("utf-8-sig"))
        self.assertEqual(donnees["equipes"][0]["nom"], "Espérance ST")
        self.assertEqual(donnees["equipes"][1]["buts"], 1)

    def test_entetes_avec_accents_et_virgules(self):
        texte = "Équipe,Possession,Tirs,Tirs cadrés,Passes,Passes réussies,Corners,Fautes\nA,50,1,1,10,9,1,1\nB,50,2,2,10,8,0,3\n"
        donnees = importation.lire_csv(texte.encode("cp1252"))
        self.assertEqual(donnees["equipes"][1]["stats"]["fautes"], 3)
        self.assertIsNone(donnees["equipes"][0]["buts"])

    def test_erreurs_signalees_ligne_par_ligne(self):
        with self.assertRaises(importation.ErreurFormat) as contexte:
            importation.lire_csv(importation.modele_csv().replace("512", "abc").replace("Club Africain", "").encode())
        self.assertEqual(len(contexte.exception.erreurs), 2)
        self.assertIn("Ligne 2", contexte.exception.erreurs[0])

    def test_suggestion_de_correspondance(self):
        equipes = [(1, "Espérance ST"), (2, "Club Africain")]
        self.assertEqual(importation.suggerer_equipe("esperance st", equipes), 1)
        self.assertIsNone(importation.suggerer_equipe("Barcelona", equipes))


class ControlesImportTest(SimpleTestCase):

    def setUp(self):
        self.donnees = {"source": "CSV", "equipes": [
            {"nom": "X", "buts": 2, "stats": {"possession": 60, "tirs": 12, "tirs_cadres": 5, "passes": 500,
                                             "passes_reussies": 430, "corners": 6, "fautes": 10}},
            {"nom": "Y", "buts": 1, "stats": {"possession": 40, "tirs": 8, "tirs_cadres": 3, "passes": 350,
                                             "passes_reussies": 280, "corners": 3, "fautes": 14}},
        ]}
        self.match = {"modifiable": True, "equipe_domicile_id": 1, "equipe_exterieur_id": 2,
                      "score_domicile": None, "score_exterieur": None, "noms": {1: "EST", 2: "CA"}}
        self.correspondances = {"X": 1, "Y": 2}

    def controler(self, **kwargs):
        return controles.controler(self.donnees, kwargs.pop("match", self.match),
                                   kwargs.pop("correspondances", self.correspondances), **kwargs)

    def test_import_propre(self):
        self.assertEqual(self.controler(), {"erreurs": [], "avertissements": [], "differences": []})

    def test_erreurs_bloquantes(self):
        self.donnees["equipes"][0]["stats"].update(tirs_cadres=20, possession=70)
        resultat = self.controler(match=dict(self.match, modifiable=False))
        self.assertEqual(len(resultat["erreurs"]), 3)  # match verrouillé, tirs cadrés, possession

    def test_equipes_mal_associees(self):
        self.assertTrue(self.controler(correspondances={"X": 1})["erreurs"])
        self.assertTrue(self.controler(correspondances={"X": 1, "Y": 1})["erreurs"])

    def test_score_du_fichier_compare_au_score_saisi(self):
        self.assertTrue(self.controler(match=dict(self.match, score_domicile=1, score_exterieur=1))["erreurs"])
        self.assertFalse(self.controler(match=dict(self.match, score_domicile=2, score_exterieur=1))["erreurs"])

    def test_avertissements_et_differences(self):
        moyennes = {1: {"nb_matchs": 5, "tirs": 5, "tirs_cadres": 4, "passes": 480, "passes_reussies": 400,
                        "corners": 5, "fautes": 9}}
        actuelles = {2: dict(self.donnees["equipes"][1]["stats"], corners=7)}
        resultat = self.controler(moyennes=moyennes, stats_actuelles=actuelles, deja_importe=True)
        self.assertEqual(len(resultat["avertissements"]), 2)  # déjà importé + 12 tirs au lieu de 5
        self.assertEqual(resultat["differences"][0]["champ"], "corners")
        self.assertEqual((resultat["differences"][0]["actuel"], resultat["differences"][0]["nouveau"]), (7, 3))


class FausseReponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class SourcesImportTest(SimpleTestCase):

    def setUp(self):
        cache.clear()
        self.dossier = isoler_copies_statsbomb(self)

    def test_copie_locale_evite_un_second_telechargement(self):
        with mock.patch.object(sources, "telecharger", return_value=b'[{"id": "a"}]') as telecharger:
            premier = sources.evenements_statsbomb(15946)
            second = sources.evenements_statsbomb(15946)
            sources.compositions_statsbomb(15946)
            self.assertEqual(sources.compositions_statsbomb(15946), [{"id": "a"}])
        self.assertEqual(telecharger.call_count, 2)      # un pour les événements, un pour les compositions
        self.assertEqual(premier, second)
        self.assertTrue((self.dossier / "events" / "15946.json.gz").exists())

    def test_copie_abimee_ou_reponse_incorrecte(self):
        copie = self.dossier / "events" / "15946.json.gz"
        with mock.patch.object(sources, "telecharger", return_value=b"pas du json"):
            sources.evenements_statsbomb(15946)
        self.assertFalse(copie.exists())                 # une réponse incorrecte n'est pas gardée
        copie.parent.mkdir(parents=True)
        copie.write_bytes(b"abime")
        with mock.patch.object(sources, "telecharger", return_value=b"[]"):
            self.assertEqual(sources.evenements_statsbomb(15946)["contenu"], b"[]")

    def test_fichier_envoye(self):
        fichier = SimpleUploadedFile("stats.csv", importation.modele_csv().encode())
        resultat = sources.lire_fichier_envoye(fichier)
        self.assertEqual(resultat["source"], "CSV")
        self.assertEqual(len(resultat["empreinte"]), 64)

    def test_fichier_refuse(self):
        for fichier in [SimpleUploadedFile("stats.xlsx", b"x"), SimpleUploadedFile("vide.csv", b"  ")]:
            with self.assertRaises(sources.ErreurSource):
                sources.lire_fichier_envoye(fichier)

    @mock.patch("competitionApp.sources.urllib.request.urlopen")
    def test_liste_des_matchs_mise_en_cache(self, urlopen):
        urlopen.return_value = FausseReponse(json.dumps([{
            "match_id": 7, "match_date": "2024-06-18", "home_score": 2, "away_score": 1,
            "home_team": {"home_team_name": "Portugal"}, "away_team": {"away_team_name": "Czech Republic"},
        }]).encode())
        matchs = sources.matchs_statsbomb("55", "282")
        sources.matchs_statsbomb(55, 282)
        self.assertEqual(urlopen.call_count, 1)  # le 2e appel vient du cache
        self.assertIn("Portugal 2–1 Czech Republic", matchs[0]["libelle"])
        self.assertTrue(urlopen.call_args[0][0].full_url.startswith(sources.ADRESSE_STATSBOMB))

    def test_identifiant_non_numerique_refuse(self):
        with self.assertRaises(sources.ErreurSource):
            sources.evenements_statsbomb("../../secret")

    @mock.patch("competitionApp.sources.urllib.request.urlopen", side_effect=urllib.error.URLError("hors ligne"))
    def test_statsbomb_injoignable(self, urlopen):
        with self.assertRaisesMessage(sources.ErreurSource, "Internet"):
            sources.evenements_statsbomb(15946)


# ---------------------------------------------------------------------------
# Import des statistiques : parcours complet (pages, chargement, annulation)
# ---------------------------------------------------------------------------

def csv_import(nom_domicile="Espérance ST", nom_exterieur="Club Africain", possession=(58, 42), buts=(2, 1)):
    texte = (
        "equipe;possession;tirs;tirs_cadres;passes;passes_reussies;corners;fautes;buts\n"
        f"{nom_domicile};{possession[0]};14;6;512;441;7;11;{buts[0]}\n"
        f"{nom_exterieur};{possession[1]};9;3;371;298;4;15;{buts[1]}\n"
    )
    return SimpleUploadedFile("stats.csv", texte.encode("utf-8"))


def json_statsbomb(nom_a="Barcelona", nom_b="Deportivo Alavés"):
    evenements = [
        evenement("Pass", nom_a, **{"pass": {}}, duration=3, possession_team={"name": nom_a}),
        evenement("Shot", nom_a, shot={"outcome": {"name": "Goal"}}, duration=1, possession_team={"name": nom_a}),
        evenement("Pass", nom_b, **{"pass": {}}, duration=1, possession_team={"name": nom_b}),
    ]
    return SimpleUploadedFile("15946.json", json.dumps(evenements).encode("utf-8"))


class ImportParcoursTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        cache.clear()
        self.match.statut = Match.Statut.TERMINE
        self.match.save()
        self.client.force_login(self.staff)
        self.url_choix = reverse("competitionApp:import_choix", args=[self.match.pk])

    def envoyer(self, fichier):
        return self.client.post(self.url_choix, {"action": "fichier", "fichier": fichier})

    def dernier_import(self):
        return ImportStatistiques.objects.latest("pk")

    def test_csv_avec_les_memes_noms_puis_confirmation(self):
        reponse = self.envoyer(csv_import())
        import_stats = self.dernier_import()
        self.assertRedirects(reponse, reverse("competitionApp:import_detail", args=[import_stats.pk]))
        self.assertTrue(import_stats.est_brouillon)
        self.assertEqual(import_stats.correspondances, {"Espérance ST": self.est.pk, "Club Africain": self.ca.pk})
        self.assertEqual(self.match.statistiques.count(), 0)  # rien n'est écrit avant confirmation

        page = self.client.get(reverse("competitionApp:import_detail", args=[import_stats.pk]))
        self.assertEqual(page.context["controle"]["erreurs"], [])

        reponse = self.client.post(reverse("competitionApp:import_detail", args=[import_stats.pk]), {"action": "confirmer"})
        self.assertRedirects(reponse, self.match.get_absolute_url() + "?onglet=statistiques")
        import_stats.refresh_from_db()
        self.assertTrue(import_stats.est_applique)
        self.assertEqual(import_stats.avant, {})
        self.assertEqual(self.match.statistiques.get(equipe=self.est).passes, 512)

        # Choix « pré-remplir la validation » : le score vient du fichier
        page = self.client.get(reverse("competitionApp:match_validation", args=[self.match.pk]))
        self.assertEqual(page.context["form"].initial, {"score_domicile": 2, "score_exterieur": 1})

    def test_json_statsbomb_demande_puis_memorise_la_correspondance(self):
        self.envoyer(json_statsbomb())
        import_stats = self.dernier_import()
        url = reverse("competitionApp:import_detail", args=[import_stats.pk])
        self.assertEqual(import_stats.correspondances, {})
        # Sans correspondance, la confirmation est refusée
        self.client.post(url, {"action": "confirmer"})
        import_stats.refresh_from_db()
        self.assertTrue(import_stats.est_brouillon)

        self.client.post(url, {"action": "correspondance", "equipe_0": self.est.pk, "equipe_1": self.ca.pk})
        self.assertTrue(CorrespondanceEquipe.objects.filter(source="STATSBOMB", nom_externe="Barcelona", equipe=self.est).exists())
        self.client.post(url, {"action": "confirmer"})
        import_stats.refresh_from_db()
        self.assertTrue(import_stats.est_applique)
        self.assertEqual(self.match.statistiques.get(equipe=self.est).possession, 80)

        # Import suivant du même fichier : la correspondance est déjà connue, mais un avertissement signale le doublon
        self.match.statistiques.all().delete()
        self.envoyer(json_statsbomb())
        nouveau = self.dernier_import()
        self.assertEqual(nouveau.correspondances, {"Barcelona": self.est.pk, "Deportivo Alavés": self.ca.pk})
        self.assertIn("Ce fichier a déjà été importé pour ce match.", nouveau.controler()["avertissements"])

    def test_meme_equipe_choisie_deux_fois_refusee(self):
        self.envoyer(json_statsbomb())
        url = reverse("competitionApp:import_detail", args=[self.dernier_import().pk])
        reponse = self.client.post(url, {"action": "correspondance", "equipe_0": self.est.pk, "equipe_1": self.est.pk})
        self.assertFalse(reponse.context["form_correspondance"].is_valid())

    def test_fichier_illisible_ne_cree_pas_de_brouillon(self):
        self.envoyer(SimpleUploadedFile("stats.csv", b"equipe;possession\nA;50\nB;50\n"))
        self.assertFalse(ImportStatistiques.objects.exists())

    def test_erreur_bloquante_empeche_la_confirmation(self):
        self.envoyer(csv_import(possession=(60, 60)))
        import_stats = self.dernier_import()
        self.client.post(reverse("competitionApp:import_detail", args=[import_stats.pk]), {"action": "confirmer"})
        import_stats.refresh_from_db()
        self.assertTrue(import_stats.est_brouillon)
        self.assertEqual(self.match.statistiques.count(), 0)

    def test_abandon_supprime_le_brouillon(self):
        self.envoyer(csv_import())
        self.client.post(reverse("competitionApp:import_abandon", args=[self.dernier_import().pk]))
        self.assertFalse(ImportStatistiques.objects.exists())

    def test_annulation_remet_les_statistiques_precedentes(self):
        StatistiqueMatch.objects.create(match=self.match, equipe=self.est, **valeurs_stats(possession=50))
        StatistiqueMatch.objects.create(match=self.match, equipe=self.ca, **valeurs_stats(possession=50))
        self.envoyer(csv_import())
        import_stats = self.dernier_import()
        self.client.post(reverse("competitionApp:import_detail", args=[import_stats.pk]), {"action": "confirmer"})
        self.assertEqual(self.match.statistiques.get(equipe=self.est).possession, 58)

        self.client.post(reverse("competitionApp:import_annuler", args=[import_stats.pk]))
        import_stats.refresh_from_db()
        self.assertEqual(import_stats.statut, ImportStatistiques.Statut.ANNULE)
        self.assertEqual(self.match.statistiques.get(equipe=self.est).possession, 50)
        self.assertEqual(self.match.statistiques.count(), 2)

    def test_annulation_impossible_apres_validation_ou_par_un_autre_staff(self):
        self.envoyer(csv_import())
        import_stats = self.dernier_import()
        import_stats.appliquer(self.staff)
        autre_staff = Utilisateur.objects.create_user(
            email="staff2@devai.tn", password="motdepasse123", nom="Ben", prenom="Ali", role=Utilisateur.Role.STAFF,
        )
        self.assertFalse(import_stats.peut_etre_annule_par(autre_staff))
        admin = Utilisateur.objects.create_user(
            email="admin@devai.tn", password="motdepasse123", nom="Admin", prenom="Club", role=Utilisateur.Role.ADMIN,
        )
        self.assertTrue(import_stats.peut_etre_annule_par(admin))
        self.match.marquer_valide(self.staff)
        self.match.save()
        self.assertFalse(import_stats.peut_etre_annule_par(admin))

    @mock.patch("competitionApp.views.sources.evenements_statsbomb")
    @mock.patch("competitionApp.views.sources.matchs_statsbomb")
    def test_import_direct_depuis_statsbomb(self, matchs_statsbomb, evenements_statsbomb):
        matchs_statsbomb.return_value = [{"match_id": 15946, "libelle": "2018-08-18 · Barcelona 3–0 Deportivo Alavés",
                                          "date": "2018-08-18"}]
        contenu = json_statsbomb().read()
        evenements_statsbomb.return_value = {
            "source": "STATSBOMB", "contenu": contenu, "nom_fichier": "events/15946.json",
            "empreinte": sources.empreinte(contenu), "reference_externe": "15946",
        }
        reponse = self.client.post(self.url_choix + "?competition=11:4",
                                   {"action": "statsbomb", "competition": "11:4", "match_id": "15946"})
        import_stats = self.dernier_import()
        self.assertRedirects(reponse, reverse("competitionApp:import_detail", args=[import_stats.pk]))
        self.assertEqual(import_stats.mode, ImportStatistiques.Mode.DIRECT)
        self.assertEqual(import_stats.reference_externe, "15946")
        evenements_statsbomb.assert_called_once_with("15946")

    def test_identifiant_statsbomb_hors_liste_refuse(self):
        with mock.patch("competitionApp.views.sources.matchs_statsbomb", return_value=[{"match_id": 1, "libelle": "x"}]), \
                mock.patch("competitionApp.views.sources.competitions_statsbomb", return_value=[]):
            reponse = self.client.post(self.url_choix + "?competition=11:4",
                                       {"action": "statsbomb", "competition": "11:4", "match_id": "999"})
        self.assertEqual(reponse.status_code, 200)
        self.assertFalse(ImportStatistiques.objects.exists())

    def test_droits_d_acces(self):
        self.envoyer(csv_import())
        import_stats = self.dernier_import()
        self.client.force_login(self.utilisateur_joueur)
        self.assertEqual(self.client.get(self.url_choix).status_code, 403)
        self.assertEqual(self.client.get(reverse("competitionApp:import_detail", args=[import_stats.pk])).status_code, 403)
        # La page Données et le modèle CSV restent accessibles (sans le journal)
        page = self.client.get(reverse("competitionApp:donnees"))
        self.assertEqual(page.status_code, 200)
        self.assertNotIn("imports", page.context)
        modele = self.client.get(reverse("competitionApp:modele_csv"))
        self.assertEqual(modele["Content-Type"], "text/csv; charset=utf-8")

    def test_import_refuse_pour_un_match_valide(self):
        self.match.marquer_valide(self.staff)
        self.match.save()
        self.assertEqual(self.client.get(self.url_choix).status_code, 404)


# ---------------------------------------------------------------------------
# Export CSV
# ---------------------------------------------------------------------------

class ExportCsvTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        self.match.statut = Match.Statut.TERMINE
        self.match.score_domicile, self.match.score_exterieur = 2, 1
        self.match.save()
        StatistiqueMatch.objects.create(match=self.match, equipe=self.est, **valeurs_stats(possession=60))
        StatistiqueMatch.objects.create(match=self.match, equipe=self.ca, **valeurs_stats(possession=40))
        self.match.marquer_valide(self.staff)
        self.match.save()
        # Un match non validé ne doit pas apparaître
        Match.objects.create(competition=self.ligue, equipe_domicile=self.ca, equipe_exterieur=self.est,
                             date_heure=date_heure(2026, 12, 6), statut=Match.Statut.TERMINE,
                             score_domicile=0, score_exterieur=0)
        self.client.force_login(self.utilisateur_joueur)  # l'export est ouvert à tous les connectés

    def lire_export(self, **filtres):
        reponse = self.client.get(reverse("competitionApp:export_csv"), filtres)
        self.assertEqual(reponse.status_code, 200)
        texte = reponse.content.decode("utf-8-sig")
        return [ligne.split(";") for ligne in texte.strip().split("\r\n")]

    def test_deux_lignes_par_match_valide(self):
        lignes = self.lire_export()
        self.assertEqual(lignes[0][:9], ["date", "competition", "saison", "equipe", "adversaire", "lieu",
                                          "buts_pour", "buts_contre", "resultat"])
        self.assertEqual(len(lignes), 3)  # en-têtes + 2 lignes (le match non validé est exclu)
        est, ca = lignes[1], lignes[2]
        self.assertEqual(est[3:9], ["Espérance ST", "Club Africain", "domicile", "2", "1", "V"])
        self.assertEqual(ca[3:9], ["Club Africain", "Espérance ST", "exterieur", "1", "2", "D"])
        self.assertEqual(est[2], "2026-2027")
        self.assertEqual(est[9], "60")  # possession

    def test_statistiques_vides_si_non_saisies(self):
        self.match.statistiques.all().delete()
        lignes = self.lire_export()
        self.assertEqual(lignes[1][9:], [""] * 9)

    def test_filtres_competition_et_saison(self):
        coupe = Competition.objects.create(nom="Coupe", type="Coupe", date_debut=date(2026, 8, 1), date_fin=date(2027, 5, 31))
        self.assertEqual(len(self.lire_export(competition=coupe.pk)), 1)  # seulement les en-têtes
        self.assertEqual(len(self.lire_export(competition=self.ligue.pk, saison=2026)), 3)
        # Une saison sans match validé n'est pas proposée : la demander renvoie à la page Données
        reponse = self.client.get(reverse("competitionApp:export_csv"), {"saison": 2025})
        self.assertRedirects(reponse, reverse("competitionApp:donnees"))

    def test_page_donnees_propose_l_export(self):
        page = self.client.get(reverse("competitionApp:donnees"))
        self.assertEqual(page.context["nb_matchs_exportables"], 1)
        self.assertIn((2026, "2026-2027"), page.context["form_export"].fields["saison"].choices)
        self.assertContains(page, "Télécharger le CSV")

    def test_filtre_invalide(self):
        reponse = self.client.get(reverse("competitionApp:export_csv"), {"competition": "abc"})
        self.assertRedirects(reponse, reverse("competitionApp:donnees"))


# ---------------------------------------------------------------------------
# Commandes de données : completer_matchs et preparer_statsbomb
# ---------------------------------------------------------------------------

class CompleterMatchsCommandeTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        hier = timezone.now() - timedelta(days=1)
        self.match.date_heure = hier          # match passé resté « Programmé »
        self.match.save()
        self.futur = Match.objects.create(
            competition=self.ligue, equipe_domicile=self.ca, equipe_exterieur=self.est,
            date_heure=timezone.now() + timedelta(days=10), lieu="Radès",
        )

    def lancer(self, *args):
        from django.core.management import call_command
        call_command("completer_matchs", *args, stdout=io.StringIO())

    def test_match_passe_complete_et_valide(self):
        self.lancer("--garder", "0")
        self.match.refresh_from_db()
        self.assertEqual(self.match.statut, Match.Statut.TERMINE)
        self.assertTrue(self.match.est_valide)
        self.assertIsNotNone(self.match.score_domicile)
        # Événements cohérents avec le score, statistiques des deux équipes, performances
        self.assertEqual(self.match.score_selon_evenements(), (self.match.score_domicile, self.match.score_exterieur))
        self.assertEqual(self.match.statistiques.count(), 2)
        self.assertEqual(sum(s.possession for s in self.match.statistiques.all()), 100)
        self.assertTrue(Performance.objects.filter(match=self.match).exists())
        # Le match à venir n'est pas touché
        self.futur.refresh_from_db()
        self.assertEqual(self.futur.statut, Match.Statut.PROGRAMME)

    def test_derniers_matchs_gardes_pour_l_import(self):
        self.lancer("--garder", "1")
        self.match.refresh_from_db()
        self.assertEqual(self.match.statut, Match.Statut.TERMINE)
        self.assertFalse(self.match.est_valide)
        self.assertEqual(self.match.statistiques.count(), 0)   # à importer
        self.assertTrue(self.match.accepte_statistiques)

    def test_simulation_ne_modifie_rien(self):
        self.lancer("--simulation")
        self.match.refresh_from_db()
        self.assertEqual(self.match.statut, Match.Statut.PROGRAMME)


from django.test import override_settings

MEDIA_TEST = tempfile.mkdtemp(prefix="yalla-media-test-")


@override_settings(MEDIA_ROOT=MEDIA_TEST)
class PreparerStatsBombCommandeTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        def brut(match_id, jour, dom, ext, sd, se, stade="BayArena"):
            return {"match_id": match_id, "match_date": jour, "kick_off": "15:30:00.000",
                    "home_team": {"home_team_name": dom}, "away_team": {"away_team_name": ext},
                    "home_score": sd, "away_score": se, "stadium": {"name": stade}}
        # Bundesliga 2015/2016 (extrait) : la saison est décalée sur la saison actuelle
        self.brutes = [
            brut(1, "2015-08-14", "Bayer Leverkusen", "RB Leipzig", 3, 2),
            brut(2, "2015-08-22", "Borussia Mönchengladbach", "Bayer Leverkusen", 0, 3, "Borussia-Park"),
            brut(3, "2016-05-14", "Bayer Leverkusen", "Augsburg", 2, 1),
        ]
        self.competitions = [{"competition_id": 9, "season_id": 27, "valeur": "9:27",
                              "libelle": "1. Bundesliga · 2015/2016", "pays": "Germany"}]

    def lancer(self, *args):
        from django.core.management import call_command
        with mock.patch.object(sources, "telecharger_json", return_value=self.brutes), \
                mock.patch.object(sources, "competitions_statsbomb", return_value=self.competitions):
            call_command("preparer_statsbomb", "--competition", "9", "--saison", "27", *args, stdout=io.StringIO())

    def test_premier_league_par_defaut_remplace_la_bundesliga(self):
        from django.core.management import call_command
        from competitionApp.ecussons import code_equipe
        self.lancer()
        joueur = Joueur.objects.create_user(email="statsbomb.1.1@devai.tn", password=None, nom="Wirtz", prenom="F",
                                            equipe=Equipe.objects.get(nom="Bayer Leverkusen"))
        brutes = [
            {"match_id": 11, "match_date": "2015-08-08", "kick_off": "16:00:00.000",
             "home_team": {"home_team_name": "Manchester United"}, "away_team": {"away_team_name": "Manchester City"},
             "home_score": 1, "away_score": 0, "stadium": {"name": "Old Trafford "}},
        ]
        competitions = [{"competition_id": 2, "season_id": 27, "valeur": "2:27",
                         "libelle": "Premier League · 2015/2016", "pays": "England"}]
        with mock.patch.object(sources, "telecharger_json", return_value=brutes) as telecharger_json, \
                mock.patch.object(sources, "competitions_statsbomb", return_value=competitions):
            call_command("preparer_statsbomb", "--vider", stdout=io.StringIO())
        telecharger_json.assert_called_once_with("matches/2/27.json")
        competition = Competition.objects.get(description__contains="statsbomb:2:27")
        self.assertEqual((competition.nom, competition.type), ("Premier League 2015/2016 · rejouée", "Championnat"))
        self.assertEqual(competition.matchs.get().lieu, "Old Trafford")       # espace en trop retiré
        self.assertEqual(competition.matchs.get().reference_statsbomb, 11)
        club = Equipe.objects.get(nom="Manchester United")
        self.assertEqual((club.ville, club.pays, club.niveau), ("Manchester", "Angleterre", "Premier League"))
        self.assertNotEqual(code_equipe("Manchester United"), code_equipe("Manchester City"))
        # La Bundesliga, ses clubs et ses joueurs ont disparu ; les autres données sont toujours là
        self.assertFalse(Competition.objects.filter(description__contains="statsbomb:9:27").exists())
        self.assertFalse(Equipe.objects.filter(nom="Bayer Leverkusen").exists())
        self.assertFalse(Joueur.objects.filter(pk=joueur.pk).exists())
        self.assertTrue(Competition.objects.filter(pk=self.ligue.pk).exists())
        self.assertTrue(Match.objects.filter(pk=self.match.pk).exists())
        self.assertEqual(Equipe.objects.filter(pk__in=[self.est.pk, self.ca.pk, self.ess.pk]).count(), 3)

    def test_bundesliga_rejouee_avec_vrais_clubs_et_scores(self):
        from competitionApp.calendrier import saison_de
        self.lancer()
        competition = Competition.objects.get(description__contains="statsbomb:9:27")
        self.assertEqual(competition.nom, "Bundesliga 2015/2016 · rejouée")
        self.assertEqual(competition.type, "Championnat")
        noms = set(competition.equipes.values_list("nom", flat=True))
        self.assertEqual(noms, {"Bayer Leverkusen", "RB Leipzig", "Borussia Mönchengladbach", "Augsburg"})
        self.assertNotIn(self.est, competition.equipes.all())
        leverkusen = Equipe.objects.get(nom="Bayer Leverkusen")
        self.assertEqual((leverkusen.ville, leverkusen.pays, leverkusen.niveau), ("Leverkusen", "Allemagne", "Bundesliga"))
        self.assertEqual(CorrespondanceEquipe.objects.get(source=SourceDonnees.STATSBOMB, nom_externe="Augsburg").equipe.nom,
                         "Augsburg")
        matchs = list(competition.matchs.order_by("date_heure"))
        self.assertEqual(len(matchs), 3)
        premier = matchs[0]
        jour = timezone.localtime(premier.date_heure).date()
        self.assertEqual(saison_de(jour), saison_de(timezone.localdate()))   # saison actuelle
        self.assertEqual(jour.weekday(), date(2015, 8, 14).weekday())        # même jour de la semaine
        self.assertEqual(premier.lieu, "BayArena")
        for match, (sd, se) in zip(matchs, [(3, 2), (0, 3), (2, 1)]):
            if match.date_heure + timedelta(hours=2) <= timezone.now():
                self.assertEqual(match.statut, Match.Statut.TERMINE)
                self.assertEqual((match.score_domicile, match.score_exterieur), (sd, se))
            else:
                self.assertEqual(match.statut, Match.Statut.PROGRAMME)

    def test_anciennes_donnees_supprimees_sans_toucher_aux_clubs(self):
        from competitionApp.management.commands.preparer_statsbomb import MARQUEUR, MARQUEUR_EQUIPE
        ancienne = Competition.objects.create(nom="Coupe du monde FIFA 2022 · rejouée", type="Coupe",
                                              date_debut=date(2026, 11, 1), date_fin=date(2026, 12, 31),
                                              description=f"{MARQUEUR} [statsbomb:43:106]")
        france = Equipe.objects.create(nom="France", ville="Paris", description=MARQUEUR_EQUIPE)
        ancienne.equipes.add(self.est, france)
        CorrespondanceEquipe.objects.create(source=SourceDonnees.STATSBOMB, nom_externe="Spain", equipe=self.est)
        CorrespondanceEquipe.objects.create(source=SourceDonnees.STATSBOMB, nom_externe="France", equipe=france)
        self.lancer()
        self.assertFalse(Competition.objects.filter(pk=ancienne.pk).exists())
        self.assertFalse(Equipe.objects.filter(pk=france.pk).exists())           # équipe créée, inutilisée
        self.assertFalse(CorrespondanceEquipe.objects.filter(nom_externe__in=["Spain", "France"]).exists())
        self.assertTrue(Equipe.objects.filter(pk=self.est.pk).exists())          # un club n'est jamais supprimé

    def test_ecusson_original_aux_couleurs_du_club(self):
        from competitionApp.ecussons import code_equipe
        self.lancer()
        leverkusen = Equipe.objects.get(nom="Bayer Leverkusen")
        self.assertTrue(leverkusen.logo.name.endswith(".svg"))
        contenu = leverkusen.logo.read().decode("utf-8")
        self.assertIn("LEV", contenu)
        self.assertIn("#E32221", contenu)
        self.assertEqual(code_equipe("Borussia Mönchengladbach"), "MON")
        self.assertEqual(code_equipe("Borussia Dortmund"), "DOR")
        # Un logo mis à la main n'est jamais remplacé ; les clubs du site ne sont pas touchés
        from django.core.management import call_command
        leverkusen.logo.save("vrai-logo.png", ContentFile(b"png"), save=True)
        call_command("ecussons_statsbomb", "--remplacer", stdout=io.StringIO())
        leverkusen.refresh_from_db()
        self.assertIn("vrai-logo", leverkusen.logo.name)
        self.assertFalse(Equipe.objects.get(pk=self.est.pk).logo)

    def test_supprimer_seulement(self):
        self.lancer()
        self.lancer("--supprimer")
        self.assertFalse(Competition.objects.filter(description__contains="statsbomb:").exists())
        self.assertFalse(Equipe.objects.filter(nom="Bayer Leverkusen").exists())
        self.assertTrue(Equipe.objects.filter(pk=self.est.pk).exists())

    def test_deja_existante_sans_vider(self):
        from django.core.management.base import CommandError
        self.lancer()
        with self.assertRaises(CommandError):
            self.lancer()
        self.lancer("--vider")
        self.assertEqual(Competition.objects.filter(description__contains="statsbomb:9:27").count(), 1)


class EvenementsStatsBombCommandeTest(DonneesDeTest):
    """Commande evenements_statsbomb : vrais joueurs, événements, performances et statistiques."""

    def setUp(self):
        super().setUp()
        from competitionApp.management.commands.preparer_statsbomb import MARQUEUR
        from staffApp.models import Staff
        from competitionApp.management.commands.remplir_bd import Command as RemplirBd
        if not Staff.objects.exists():   # un compte Staff de test existe peut-être déjà dans la base
            Staff.objects.create_user(email="valideur.test@devai.tn", password="x", nom="A", prenom="B")
        self.staff_validation = RemplirBd().compte_validation()   # le compte que la commande utilisera
        self.lev = Equipe.objects.create(nom="Bayer Leverkusen", ville="Leverkusen")
        self.rbl = Equipe.objects.create(nom="RB Leipzig", ville="Leipzig")
        decalage = timezone.localdate() - timedelta(days=10) - date(2023, 8, 19)
        self.competition = Competition.objects.create(
            nom="Bundesliga 2023/2024 · rejouée", type="Championnat",
            date_debut=timezone.localdate() - timedelta(days=30), date_fin=timezone.localdate() + timedelta(days=30),
            description=f"{MARQUEUR} [statsbomb:9:281] [decalage:{decalage.days}]")
        self.competition.equipes.add(self.lev, self.rbl)
        for nom, equipe in [("Bayer Leverkusen", self.lev), ("RB Leipzig", self.rbl)]:
            CorrespondanceEquipe.objects.create(source=SourceDonnees.STATSBOMB, nom_externe=nom, equipe=equipe)
        self.rejoue = Match.objects.create(
            competition=self.competition, equipe_domicile=self.lev, equipe_exterieur=self.rbl,
            date_heure=timezone.now() - timedelta(days=10), lieu="BayArena")   # encore « Programmé »

        def joueur(pid, nom, numero, poste, debut="00:00", fin=None, raison="Starting XI"):
            return {"player_id": pid, "player_name": nom, "player_nickname": None, "jersey_number": numero,
                    "country": {"name": "Germany"},
                    "positions": [{"position": poste, "from": debut, "to": fin, "start_reason": raison}]}
        self.compositions = [
            {"team_name": "Bayer Leverkusen", "lineup": [
                joueur(1, "Lukáš Hrádecký", 1, "Goalkeeper"),
                joueur(2, "Florian Wirtz", 10, "Center Attacking Midfield", fin="70:00"),
                joueur(3, "Victor Boniface", 22, "Center Forward"),
                joueur(4, "Jonas Hofmann", 7, "Right Wing", debut="70:00", raison="Substitution - On"),
                {"player_id": 9, "player_name": "Sur Le Banc", "jersey_number": 30, "positions": []},
            ]},
            {"team_name": "RB Leipzig", "lineup": [
                joueur(5, "Lois Openda", 11, "Center Forward"),
                joueur(6, "Willi Orban", 4, "Left Center Back"),
            ]},
        ]
        equipe = lambda nom: {"id": 1, "name": nom}
        self.evenements = [
            {"id": "p1", "period": 1, "minute": 10, "type": {"name": "Pass"}, "team": equipe("Bayer Leverkusen"),
             "possession_team": equipe("Bayer Leverkusen"), "player": {"id": 2, "name": "Florian Wirtz"},
             "pass": {"goal_assist": True}, "duration": 1.0},
            {"id": "s1", "period": 1, "minute": 11, "type": {"name": "Shot"}, "team": equipe("Bayer Leverkusen"),
             "possession_team": equipe("Bayer Leverkusen"), "player": {"id": 3, "name": "Victor Boniface"},
             "shot": {"outcome": {"name": "Goal"}, "type": {"name": "Open Play"}, "key_pass_id": "p1"}},
            {"id": "s2", "period": 2, "minute": 47, "type": {"name": "Shot"}, "team": equipe("RB Leipzig"),
             "possession_team": equipe("RB Leipzig"), "player": {"id": 5, "name": "Lois Openda"},
             "shot": {"outcome": {"name": "Goal"}, "type": {"name": "Penalty"}}},
            {"id": "f1", "period": 1, "minute": 45, "type": {"name": "Foul Committed"}, "team": equipe("RB Leipzig"),
             "possession_team": equipe("Bayer Leverkusen"), "player": {"id": 6, "name": "Willi Orban"},
             "foul_committed": {"card": {"name": "Yellow Card"}}},
            {"id": "r1", "period": 2, "minute": 69, "type": {"name": "Substitution"}, "team": equipe("Bayer Leverkusen"),
             "possession_team": equipe("Bayer Leverkusen"), "player": {"id": 2, "name": "Florian Wirtz"},
             "substitution": {"replacement": {"id": 4, "name": "Jonas Hofmann"}}},
            {"id": "s3", "period": 2, "minute": 92, "type": {"name": "Shot"}, "team": equipe("Bayer Leverkusen"),
             "possession_team": equipe("Bayer Leverkusen"), "player": {"id": 4, "name": "Jonas Hofmann"},
             "shot": {"outcome": {"name": "Goal"}, "type": {"name": "Open Play"}}},
        ]
        self.liste = [{"match_id": 3895052, "date": "2023-08-19", "domicile": "Bayer Leverkusen",
                       "exterieur": "RB Leipzig", "score_domicile": 2, "score_exterieur": 1, "libelle": "x"}]

    def lancer(self, *args):
        from django.core.management import call_command
        contenu = json.dumps(self.evenements).encode("utf-8")
        with mock.patch.object(sources, "matchs_statsbomb", return_value=self.liste), \
                mock.patch.object(sources, "compositions_statsbomb", return_value=self.compositions), \
                mock.patch.object(sources, "evenements_statsbomb", return_value={"contenu": contenu}):
            call_command("evenements_statsbomb", *args, stdout=io.StringIO())
        self.rejoue.refresh_from_db()

    def test_vrais_evenements_joueurs_et_validation(self):
        self.lancer("--garder", "0")
        self.assertEqual(self.rejoue.statut, Match.Statut.TERMINE)
        self.assertEqual((self.rejoue.score_domicile, self.rejoue.score_exterieur), (2, 1))
        # Joueurs réels : seulement ceux entrés en jeu, sans mot de passe
        wirtz = Joueur.objects.get(nom="Wirtz")
        self.assertEqual((wirtz.prenom, wirtz.numero_maillot, wirtz.equipe), ("Florian", 10, self.lev))
        self.assertFalse(wirtz.has_usable_password())
        self.assertEqual(Joueur.objects.get(nom="Hrádecký").poste, Joueur.Poste.GARDIEN)
        self.assertFalse(Joueur.objects.filter(nom="Le Banc").exists())
        # Événements réels, à la bonne minute
        evenements = self.rejoue.evenements
        but = evenements.get(type_evenement=EvenementMatch.TypeEvenement.BUT, minute=12)
        self.assertEqual((but.joueur.nom, but.description), ("Boniface", "Passe décisive : Florian Wirtz"))
        self.assertTrue(evenements.filter(type_evenement=EvenementMatch.TypeEvenement.PENALTY, equipe=self.rbl).exists())
        jaune = evenements.get(type_evenement=EvenementMatch.TypeEvenement.CARTON_JAUNE)
        self.assertEqual((jaune.minute, jaune.minute_additionnelle), (45, 1))
        tardif = evenements.get(type_evenement=EvenementMatch.TypeEvenement.BUT, joueur__nom="Hofmann")
        self.assertEqual((tardif.minute, tardif.minute_additionnelle), (90, 3))
        rempl = evenements.get(type_evenement=EvenementMatch.TypeEvenement.REMPLACEMENT)
        self.assertEqual((rempl.joueur, rempl.joueur_entrant.nom), (wirtz, "Hofmann"))
        self.assertEqual(self.rejoue.score_selon_evenements(), (2, 1))
        # Performances
        perf = Performance.objects.get(joueur=wirtz, match=self.rejoue)
        self.assertEqual((perf.titulaire, perf.minutes_jouees, perf.passes_decisives), (True, 70, 1))
        self.assertFalse(Performance.objects.get(joueur__nom="Hofmann", match=self.rejoue).titulaire)
        # Statistiques calculées depuis le fichier, puis validation
        self.assertEqual(self.rejoue.statistiques.get(equipe=self.lev).tirs, 2)
        self.assertEqual(self.rejoue.valide_par_id, self.staff_validation.pk)

    def test_dernier_match_garde_pour_l_import(self):
        self.lancer("--garder", "1")
        self.assertTrue(self.rejoue.evenements.exists())
        self.assertFalse(self.rejoue.statistiques.exists())
        self.assertFalse(self.rejoue.est_valide)
        self.assertTrue(self.rejoue.accepte_statistiques)

    def test_page_import_preselectionne_le_match_d_origine(self):
        self.lancer("--garder", "1")
        self.client.force_login(self.staff)
        with mock.patch.object(sources, "competitions_statsbomb",
                               return_value=[{"valeur": "9:281", "libelle": "1. Bundesliga · 2023/2024"}]), \
                mock.patch.object(sources, "matchs_statsbomb", return_value=self.liste):
            page = self.client.get(reverse("competitionApp:import_choix", args=[self.rejoue.pk]))
        self.assertEqual(page.context["competition_choisie"], "9:281")
        self.assertEqual(page.context["form_statsbomb"]["match_id"].value(), "3895052")
        self.assertNotContains(page, "Charger les compétitions StatsBomb")

    def test_supprimer_retire_aussi_les_joueurs(self):
        from django.core.management import call_command
        self.lancer("--garder", "0")
        call_command("preparer_statsbomb", "--supprimer", stdout=io.StringIO())
        self.assertFalse(Joueur.objects.filter(email__startswith="statsbomb.").exists())
        self.assertFalse(Competition.objects.filter(pk=self.competition.pk).exists())


# ---------------------------------------------------------------------------
# Analyse d'un match (analyse.py)
# ---------------------------------------------------------------------------

def ev(type_, equipe, joueur=None, minute=10, periode=1, position=(60, 40), **details):
    """Fabrique un événement StatsBomb. `joueur` est un numéro ; son nom est « J<numéro> »."""
    e = {"type": {"name": type_}, "team": {"name": equipe}, "period": periode, "minute": minute, "second": 0,
         "location": list(position), **details}
    if joueur:
        e["player"] = {"id": joueur, "name": f"J{joueur}"}
    return e


def passe(equipe, de, vers, minute=10, position=(60, 40), reussie=True, **plus):
    details = {"recipient": {"id": vers}, **plus}
    if not reussie:
        details["outcome"] = {"name": "Incomplete"}
    return ev("Pass", equipe, de, minute, position=position, **{"pass": details})


def tir(equipe, joueur, resultat="Goal", xg=0.5, minute=20, periode=1, position=(110, 30), type_tir="Open Play"):
    return ev("Shot", equipe, joueur, minute, periode, position,
              shot={"statsbomb_xg": xg, "outcome": {"name": resultat}, "type": {"name": type_tir}})


def fiche_joueur(numero, poste="Center Midfield", debut="00:00", fin=None, periodes=(1, None)):
    return {"player_id": numero, "player_name": f"J{numero}", "player_nickname": None, "jersey_number": numero,
            "positions": [{"position": poste, "from": debut, "to": fin, "from_period": periodes[0],
                           "to_period": periodes[1],
                           "start_reason": "Starting XI" if debut == "00:00" else "Substitution - On"}]}


def onze(equipe, numeros):
    return ev("Starting XI", equipe, minute=0, tactics={"lineup": [{"player": {"id": n}} for n in numeros]})


def analyser(evenements, joueurs_a, joueurs_b):
    """Analyse du match inventé A (domicile) contre B (extérieur)."""
    evenements = [{**e, "index": i} for i, e in enumerate(evenements, 1)]
    return analyse.calculer_analyse(
        evenements, [{"team_name": "A", "lineup": joueurs_a}, {"team_name": "B", "lineup": joueurs_b}], "A", "B")


class CalculsAnalyseTest(SimpleTestCase):
    """Les calculs, sur un petit match inventé dont on connaît les résultats."""

    def test_tirs_xg_et_sens_du_jeu(self):
        resultat = analyser([
            tir("A", 1, "Goal", 0.6, position=(110, 30)),
            tir("A", 1, "Off T", 0.1, minute=46),
            tir("B", 2, "Saved", 0.25, position=(110, 30)),
            tir("B", 2, "Goal", 0.76, periode=5, minute=120),      # séance de tirs au but : exclue
        ], [fiche_joueur(1)], [fiche_joueur(2)])
        self.assertEqual(len(resultat["tirs"]), 3)
        domicile, hors_cadre, exterieur = resultat["tirs"]
        # Le domicile garde sa position ; l'extérieur est retourné (il attaque vers la gauche)
        self.assertEqual((domicile["x_commun"], domicile["y_commun"]), (110, 30))
        self.assertEqual((exterieur["x"], exterieur["y"]), (110, 30))
        self.assertEqual((exterieur["x_commun"], exterieur["y_commun"]), (10, 50))
        self.assertEqual((hors_cadre["minute"], hors_cadre["resultat"]), ("45+2", "Non cadré"))
        a, b = resultat["domicile"]["indicateurs"], resultat["exterieur"]["indicateurs"]
        self.assertEqual((a["buts"], a["tirs"], a["tirs_cadres"], a["xg"]), (1, 2, 1, 0.7))
        self.assertEqual((b["buts"], b["tirs"], b["xg"]), (0, 1, 0.25))
        self.assertEqual(a["plus_grosse_occasion"]["xg"], 0.6)

    def test_penalty_et_but_contre_son_camp(self):
        resultat = analyser([
            tir("A", 1, "Goal", 0.76, type_tir="Penalty"),
            ev("Own Goal Against", "B", 2, minute=30),
            ev("Own Goal For", "A", minute=30),
        ], [fiche_joueur(1)], [fiche_joueur(2, "Left Back")])
        self.assertTrue(resultat["tirs"][0]["penalty"])
        self.assertEqual(resultat["domicile"]["indicateurs"]["buts"], 2)
        self.assertEqual(resultat["domicile"]["indicateurs"]["tirs"], 1)
        defenseur = resultat["exterieur"]["joueurs"][0]
        actions = {d["action"]: d["nombre"] for d in defenseur["detail"]}
        self.assertEqual(actions, {"but contre son camp": 1, "but encaissé (défenseur)": 2})

    def test_heatmap_en_pourcentages(self):
        resultat = analyser([
            passe("A", 1, 3, position=(5, 5)), passe("A", 1, 3, position=(5, 5)),
            passe("A", 1, 3, position=(65, 45)), passe("A", 1, 3, position=(120, 80)),   # coin du terrain
            ev("Pressure", "A", 1, position=(100, 40)),                                  # sans ballon : ignoré
        ], [fiche_joueur(1), fiche_joueur(3)], [])
        carte = resultat["domicile"]["heatmap"]
        self.assertEqual((len(carte["cases"]), len(carte["cases"][0])), (8, 12))
        self.assertEqual((carte["cases"][0][0], carte["cases"][4][6], carte["cases"][7][11]), (50, 25, 25))
        self.assertEqual(sum(map(sum, carte["cases"])), 100)
        self.assertEqual(carte["tiers"], {"défensif": 50, "milieu": 25, "offensif": 25})
        self.assertEqual(carte["tiers_principal"], "défensif")
        self.assertIsNone(resultat["exterieur"]["heatmap"]["tiers_principal"])           # aucune action

    def test_reseau_jusqu_au_premier_remplacement(self):
        evenements = [
            onze("A", [1, 2, 3]),
            passe("A", 1, 2, position=(20, 40)), passe("A", 2, 1, position=(50, 20)),
            passe("A", 1, 2, position=(40, 40)),
            passe("A", 1, 3, position=(30, 40)), passe("A", 3, 1, position=(70, 60)),    # 2 passes : pas de lien
            passe("A", 1, 3, position=(30, 40), reussie=False),
            ev("Substitution", "B", 8, minute=30),                                       # l'autre équipe : ignoré
            ev("Substitution", "A", 3, minute=59, periode=2),
            passe("A", 1, 3, minute=70), passe("A", 1, 3, minute=71),                    # après : ignorées
        ]
        fiches = [fiche_joueur(n) for n in (1, 2, 3)]
        reseau = analyser(evenements, fiches, [])["domicile"]["reseau"]
        self.assertEqual(reseau["jusqu_a"], "60")
        self.assertEqual(reseau["liens"], [{"de": 1, "vers": 2, "nombre": 3}])
        joueur = reseau["joueurs"][0]
        self.assertEqual((joueur["nom"], joueur["x"], joueur["y"], joueur["passes"]), ("J1", 30, 40, 5))
        self.assertEqual(reseau["joueur_central"]["nom"], "J1")
        # Sans remplacement de l'équipe, tout le match compte
        complet = analyser([e for e in evenements if e["type"]["name"] != "Substitution"], fiches, [])
        self.assertIsNone(complet["domicile"]["reseau"]["jusqu_a"])
        self.assertEqual(len(complet["domicile"]["reseau"]["liens"]), 2)

    def test_reseau_continue_apres_un_remplacement_precoce(self):
        evenements = [
            onze("A", [1, 2]),
            passe("A", 1, 2), passe("A", 2, 1),
            ev("Substitution", "A", 2, minute=17, substitution={"replacement": {"id": 5}}),
            passe("A", 1, 5, minute=20), passe("A", 5, 1, minute=25),        # 5 prend la place de 2
            ev("Substitution", "A", 1, minute=40, substitution={"replacement": {"id": 6}}),
            passe("A", 5, 6, minute=42),
        ]
        reseau = analyser(evenements, [fiche_joueur(n) for n in (1, 2, 5, 6)], [])["domicile"]["reseau"]
        self.assertEqual(reseau["jusqu_a"], "41")
        self.assertEqual(reseau["liens"], [{"de": 1, "vers": 2, "nombre": 4}])
        self.assertEqual([(j["nom"], j["remplacant"]) for j in reseau["joueurs"]], [("J1", None), ("J2", "J5")])

    def test_note_et_son_detail(self):
        resultat = analyser([
            tir("A", 1, "Goal"), tir("A", 1, "Saved"),
            passe("A", 2, 1, goal_assist=True),
            ev("Foul Committed", "A", 2, foul_committed={"card": {"name": "Yellow Card"}}),
            ev("Goal Keeper", "B", 9, goalkeeper={"type": {"name": "Shot Saved"}}),
            passe("A", 1, 2, minute=90),
        ], [fiche_joueur(1), fiche_joueur(2), fiche_joueur(4, debut="80:00", periodes=(2, None))],
            [fiche_joueur(9, "Goalkeeper")])
        buteur, passeur, entre_tard = resultat["domicile"]["joueurs"]
        self.assertEqual(buteur["note"], 7.2)               # 6 + 1 (but) + 0,2 (tir cadré)
        self.assertIn({"action": "but", "nombre": 1, "points": 1.0}, buteur["detail"])
        self.assertEqual(passeur["note"], 6.4)              # 6 + 0,7 (passe décisive) - 0,05 (faute) - 0,3 (jaune)
        self.assertEqual((entre_tard["minutes"], entre_tard["note"]), (11, None))          # moins de 15 minutes
        gardien = resultat["exterieur"]["joueurs"][0]
        self.assertEqual(gardien["note"], 6)                # 6 + 0,25 (arrêt) - 0,25 (but encaissé)
        self.assertEqual(resultat["joueur_cle"]["nom"], "J1")

    def test_note_entre_3_et_10(self):
        resultat = analyser([tir("A", 1) for _ in range(9)] + [ev("Error", "B", 2) for _ in range(9)],
                            [fiche_joueur(1)], [fiche_joueur(2)])
        self.assertEqual(resultat["domicile"]["joueurs"][0]["note"], 10)
        self.assertEqual(resultat["exterieur"]["joueurs"][0]["note"], 3)

    def test_but_encaisse_seulement_si_present(self):
        sorti = fiche_joueur(2, "Left Back", fin="45:00", periodes=(1, 2))     # remplacé à la mi-temps
        entre = fiche_joueur(3, "Left Back", debut="45:00", periodes=(2, None))
        resultat = analyser([tir("A", 1, minute=46, periode=1), tir("A", 1, minute=60, periode=2),
                             tir("A", 1, minute=70, periode=2)], [fiche_joueur(1)], [sorti, entre])
        encaisses = {j["nom"]: j["detail"][0]["nombre"] for j in resultat["exterieur"]["joueurs"]}
        self.assertEqual(encaisses, {"J2": 1, "J3": 2})


class AvecMatchStatsBomb(DonneesDeTest):
    """Base des tests ci-dessous : le match Espérance – Club Africain, terminé et relié à StatsBomb."""

    def setUp(self):
        super().setUp()
        for nom, equipe in [("A", self.est), ("B", self.ca)]:
            CorrespondanceEquipe.objects.create(source=SourceDonnees.STATSBOMB, nom_externe=nom, equipe=equipe)
        self.match.statut = Match.Statut.TERMINE
        self.match.score_domicile, self.match.score_exterieur = 1, 0
        self.match.reference_statsbomb = 77
        self.match.save()
        self.fichiers = {
            "events/77.json": [tir("A", 1), passe("B", 2, 2)],
            "lineups/77.json": [{"team_name": "A", "lineup": [fiche_joueur(1)]},
                                {"team_name": "B", "lineup": [fiche_joueur(2)]}],
            "matches/2/27.json": [{"match_id": 77, "match_date": "2015-11-22", "home_score": 1, "away_score": 0,
                                   "home_team": {"home_team_name": "A"}, "away_team": {"away_team_name": "B"}}],
        }

    def en_ligne(self):
        return mock.patch.object(sources, "telecharger",
                                 side_effect=lambda chemin: json.dumps(self.fichiers[chemin]).encode())


class AnalyserMatchTest(AvecMatchStatsBomb):
    """analyser_match et resume_base, avec la base (jamais avec Internet)."""

    def test_analyse_enregistree_puis_relue(self):
        with self.en_ligne() as telecharger:
            premiere = analyse.analyser_match(self.match)
            self.assertEqual(telecharger.call_count, 2)
        self.assertEqual(premiere["domicile"]["indicateurs"]["buts"], 1)
        with mock.patch.object(analyse, "calculer_analyse") as calcul:      # hors ligne et sans recalcul
            self.assertEqual(analyse.analyser_match(self.match), premiere)
            calcul.assert_not_called()
        with mock.patch.object(analyse, "VERSION_ANALYSE", 999):            # formule changée : recalcul
            self.assertEqual(analyse.analyser_match(self.match)["version"], 999)

    def test_sans_numero_on_cherche_par_nom_et_date(self):
        self.match.reference_statsbomb = None
        self.match.save()
        self.ligue.description = "[statsbomb:2:27] [decalage:4018]"
        self.ligue.save()
        with self.en_ligne():
            self.assertEqual(analyse.analyser_match(self.match)["tirs"][0]["joueur"], "J1")

    def test_pas_d_analyse(self):
        self.match.statut = Match.Statut.PROGRAMME                          # ne pas dévoiler le futur
        with self.en_ligne():
            self.assertIsNone(analyse.analyser_match(self.match))
        self.match.statut = Match.Statut.TERMINE
        self.match.reference_statsbomb = None                               # match tunisien
        self.assertIsNone(analyse.analyser_match(self.match))

    def test_fichier_d_autres_equipes_refuse(self):
        self.fichiers["lineups/77.json"][0]["team_name"] = "Autre club"
        with self.en_ligne():
            self.assertIsNone(analyse.analyser_match(self.match))

    def test_internet_coupe(self):
        with self.assertRaises(sources.ErreurSource):
            analyse.analyser_match(self.match)

    def test_liste_des_matchs_disponible_hors_ligne(self):
        with self.en_ligne():
            en_ligne = sources.matchs_statsbomb(2, 27)
        cache.clear()
        self.assertEqual(sources.matchs_statsbomb(2, 27), en_ligne)         # copie locale

    def test_resume_base_sans_statsbomb(self):
        joueur = Joueur.objects.create_user(email="j@devai.tn", password=None, nom="Msakni", prenom="Y", equipe=self.est)
        EvenementMatch.objects.create(match=self.match, equipe=self.est, joueur=joueur, type_evenement="BUT", minute=12)
        Performance.objects.create(match=self.match, joueur=joueur, titulaire=True, minutes_jouees=90, buts=1)
        StatistiqueMatch.objects.create(match=self.match, equipe=self.est, possession=55, tirs=10, tirs_cadres=4,
                                        passes=400, passes_reussies=320, corners=5, fautes=9)
        resume = analyse.resume_base(self.match)
        self.assertEqual((resume["domicile"]["nom"], resume["domicile"]["score"]), ("Espérance ST", 1))
        self.assertEqual(resume["domicile"]["indicateurs"]["possession"], 55)
        self.assertIsNone(resume["exterieur"]["indicateurs"])
        self.assertEqual((resume["evenements"][0]["type"], resume["evenements"][0]["joueur"]), ("But", "Y Msakni"))
        self.assertEqual(resume["performances"][0]["buts"], 1)
        json.dumps(resume)                                                  # envoyable à l'IA

    def test_commande_rattacher(self):
        from django.core.management import call_command
        from competitionApp.management.commands.preparer_statsbomb import MARQUEUR
        Match.objects.filter(pk=self.match.pk).update(reference_statsbomb=None, valide_par=self.staff)
        self.ligue.description = f"{MARQUEUR} [statsbomb:2:27] [decalage:4018]"
        self.ligue.save()
        inconnu = Match.objects.create(competition=self.ligue, equipe_domicile=self.ca, equipe_exterieur=self.est,
                                       date_heure=date_heure(2026, 12, 5))
        sortie = io.StringIO()
        with self.en_ligne():
            call_command("preparer_statsbomb", "--rattacher", stdout=sortie)
        self.match.refresh_from_db()
        inconnu.refresh_from_db()
        self.assertEqual(self.match.reference_statsbomb, 77)
        self.assertTrue(self.match.est_valide)                              # rien d'autre n'a changé
        self.assertIsNone(inconnu.reference_statsbomb)
        self.assertIn("1 non trouvé", sortie.getvalue())

    def test_commande_preparer_analyses(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError
        with self.assertRaises(CommandError):                               # hors ligne : erreur claire
            call_command("preparer_analyses", stdout=io.StringIO())
        sortie = io.StringIO()
        self.fichiers["competitions.json"] = []
        with self.en_ligne():
            call_command("preparer_analyses", stdout=sortie)
        self.assertIn("1 analyse(s) prête(s)", sortie.getvalue())
        self.assertTrue(analyse.fichier_analyse(77).exists())


class PhraseOccasionsTest(SimpleTestCase):

    def test_phrase_selon_le_score_et_les_xg(self):
        for score, xg, attendu in [
            ((2, 1), (0.64, 2.06), "B a eu les meilleures occasions, mais A a gagné."),
            ((2, 1), (2.1, 0.5), "A a eu les meilleures occasions et a gagné."),
            ((0, 0), (2.1, 0.5), "A a eu les meilleures occasions, sans réussir à gagner."),
            ((0, 1), (1.0, 1.1), "Les deux équipes ont eu des occasions équivalentes, mais B en a mieux profité."),
            ((1, 1), (1.0, 1.1), "Les deux équipes ont eu des occasions équivalentes."),
        ]:
            self.assertEqual(dessins.phrase_occasions("A", "B", *score, *xg), attendu)


class ReseauLisibleTest(SimpleTestCase):

    def test_deux_joueurs_au_meme_endroit_sont_ecartes(self):
        places = dessins.ecarter([{"x": 80, "y": 30}, {"x": 80, "y": 30}, {"x": 20, "y": 40}])
        self.assertGreaterEqual(abs(places[0]["x"] - places[1]["x"]), 6.9)
        self.assertEqual((places[2]["x"], places[2]["y"]), (20, 40))        # les autres ne bougent pas


class OngletAnalyseTest(AvecMatchStatsBomb):
    """L'onglet « Analyse » de la page du match."""

    def ouvrir(self, **parametres):
        with self.en_ligne():
            return self.client.get(self.match.get_absolute_url(), {"onglet": "analyse", **parametres})

    def test_visible_par_chaque_role(self):
        for role in Utilisateur.Role.values:
            utilisateur = Utilisateur.objects.create_user(
                email=f"role-{role.lower()}@devai.tn", password="motdepasse123", nom="N", prenom="P", role=role)
            self.client.force_login(utilisateur)
            reponse = self.ouvrir()
            self.assertEqual((role, reponse.status_code, reponse.context["onglet"]), (role, 200, "analyse"))
            self.assertContains(reponse, "Carte des tirs")
        self.client.logout()
        self.assertEqual(self.ouvrir().status_code, 302)                    # il faut être connecté

    def test_visuels_et_detail_des_notes(self):
        self.client.force_login(self.utilisateur_joueur)
        reponse = self.ouvrir()
        self.assertContains(reponse, "<circle class=\"tir ", count=1)
        self.assertContains(reponse, 'cx="110" cy="30"')
        self.assertContains(reponse, "Espérance ST), 21' : But, xG 0,50")
        self.assertContains(reponse, '<rect class="case"', count=96)
        self.assertNotContains(reponse, 'fill-opacity="0,')                 # un SVG n'accepte pas la virgule
        self.assertContains(reponse, "Le jeu de Espérance ST")
        self.assertContains(reponse, '<b class="note-valeur">7,0</b>')
        self.assertContains(reponse, 'class="labo-chiffres"')              # les chiffres clés dans le tableau du rapport
        self.assertContains(reponse, 'class="note-jauge')
        self.assertContains(reponse, "+1</b>")

    def test_filtres_de_la_carte_des_tirs(self):
        self.client.force_login(self.utilisateur_joueur)
        reponse = self.ouvrir()
        self.assertContains(reponse, 'data-filtres-tirs')
        self.assertContains(reponse, 'data-filtre-periode="1"')
        self.assertContains(reponse, 'data-filtre-periode="2"')
        self.assertNotContains(reponse, 'data-filtre-periode="prolongation"')   # match fini en 90 minutes
        self.assertContains(reponse, 'data-periode="1"', count=2)              # le cercle et sa ligne du tableau
        self.assertContains(reponse, "<option value=\"domicile-", count=1)
        self.assertContains(reponse, "(1 tir)</option>")

    def test_reseau_de_passes_cliquable(self):
        self.client.force_login(self.utilisateur_joueur)
        reponse = self.ouvrir()
        self.assertContains(reponse, "data-reseau")
        joueurs = reponse.context["dessins"]["reseau"]["joueurs"]
        self.assertContains(reponse, "data-joueur-reseau=", count=len(joueurs))
        for lien in reponse.context["dessins"]["reseau"]["liens"]:
            self.assertContains(reponse, f'data-de="{lien["de"]}" data-vers="{lien["vers"]}"')
            self.assertTrue(0.3 <= lien["opacite"] <= 0.95)

    def test_choix_de_l_equipe(self):
        self.client.force_login(self.utilisateur_joueur)
        self.assertContains(self.ouvrir(equipe="exterieur"), "Le jeu de Club Africain")
        self.assertContains(self.ouvrir(equipe="nimporte"), "Le jeu de Espérance ST")

    def test_pas_d_onglet_pour_un_match_a_venir(self):
        Match.objects.filter(pk=self.match.pk).update(statut=Match.Statut.PROGRAMME)
        self.client.force_login(self.utilisateur_joueur)
        reponse = self.ouvrir()
        self.assertEqual(reponse.context["onglet"], "evenements")
        self.assertNotContains(reponse, "?onglet=analyse")
        self.assertNotIn("dessins", reponse.context)

    def test_match_sans_statsbomb(self):
        Match.objects.filter(pk=self.match.pk).update(reference_statsbomb=None)
        self.client.force_login(self.utilisateur_joueur)
        self.assertContains(self.ouvrir(), "Visuels disponibles pour les matchs reliés à StatsBomb")

    def test_statsbomb_injoignable(self):
        self.client.force_login(self.utilisateur_joueur)
        reponse = self.client.get(self.match.get_absolute_url(), {"onglet": "analyse"})     # hors ligne
        self.assertContains(reponse, "momentanément injoignables")

    def test_les_autres_onglets_ne_telechargent_rien(self):
        self.client.force_login(self.utilisateur_joueur)
        with self.en_ligne() as telecharger:
            self.client.get(self.match.get_absolute_url(), {"onglet": "resume"})
        telecharger.assert_not_called()


# ---------------------------------------------------------------------------
# Rapport de l'analyste IA
# ---------------------------------------------------------------------------

class FiltresAnalyseTest(SimpleTestCase):

    def test_mi_temps(self):
        self.assertEqual([dessins.mi_temps(m) for m in ("1", "45", "45+3", "46", "90+4", "91", "120")],
                         ["1", "1", "1", "2", "2", "prolongation", "prolongation"])

    def test_nom_au_dessus_quand_deux_joueurs_sont_proches(self):
        joueurs = [{"id": 1, "x": 60, "y": 30}, {"id": 2, "x": 63, "y": 34},     # proches : 1 est plus haut
                   {"id": 3, "x": 20, "y": 40}]                                   # seul
        self.assertEqual(dessins.noms_au_dessus(joueurs), {1})

    def test_tireurs_regroupes_et_tries(self):
        tirs = [{"cote": "exterieur", "joueur_id": 7, "joueur": "B", "equipe": "CA"},
                {"cote": "domicile", "joueur_id": 3, "joueur": "A", "equipe": "EST"},
                {"cote": "exterieur", "joueur_id": 7, "joueur": "B", "equipe": "CA"},
                {"cote": "domicile", "joueur_id": None, "joueur": "Inconnu", "equipe": "EST"}]
        liste = dessins.tireurs(tirs)
        self.assertEqual([(t["cle"], t["tirs"]) for t in liste],
                         [("domicile-3", 1), ("domicile-Inconnu", 1), ("exterieur-7", 2)])


class RemettreLesNomsTest(SimpleTestCase):

    def test_codes_remplaces_et_elision(self):
        noms = {"J1": "Andy King", "J12": "Riyad Mahrez"}
        self.assertEqual(rapport_ia.remettre_les_noms("But de J1, passe de J12.", noms),
                         "But d'Andy King, passe de Riyad Mahrez.")
        self.assertEqual(rapport_ia.remettre_les_noms("J12 et J1 ; plus que J1", noms),
                         "Riyad Mahrez et Andy King ; plus qu'Andy King")

    def test_joueur_invente_refuse(self):
        with self.assertRaises(ErreurIA):
            rapport_ia.remettre_les_noms("J9 a marqué", {"J1": "Andy King"})


class RapportIATest(AvecMatchStatsBomb):
    """Gemini est toujours remplacé par une fausse réponse : aucun test n'appelle Internet."""

    def setUp(self):
        super().setUp()
        self.url = reverse("competitionApp:rapport_generer", args=[self.match.pk])
        self.client.force_login(self.staff)

    def reponse_ia(self, **modifs):
        """Une bonne réponse de Gemini pour le match de test (J1 a marqué à la 21e minute)."""
        return json.dumps({
            "titre": "L'Espérance gagne grâce à J1",
            "resume": "Le but de J1 a suffi, avec 0.50 xG. Le Club Africain n'a pas tiré.",
            "moments_cles": [{"minute": "21", "texte": "J1 marque."}],
            "joueur_cle": {"joueur": "J1", "raison": "J1 a marqué le seul but."},
            "recommandations": [{"equipe": "domicile", "texte": "Garder le ballon."},
                                {"equipe": "exterieur", "texte": "Tirer plus souvent."},
                                {"equipe": "exterieur", "texte": "Mieux défendre."}],
            **modifs,
        })

    def generer(self, reponse=None, erreur=None):
        self.gemini.side_effect = erreur
        self.gemini.return_value = reponse
        with self.en_ligne():
            return self.client.post(self.url, follow=True)

    def rapport(self):
        return RapportAnalyseIA.objects.get(match=self.match)

    # --- Voix naturelle (Edge-TTS simulé) ---

    @override_settings(MEDIA_ROOT=MEDIA_TEST)
    def test_voix_naturelle_creee_avec_le_rapport(self):
        def faux_mp3(texte, chemin):
            self.texte_lu = texte
            Path(chemin).write_bytes(b"ID3 faux mp3")
        with mock.patch.object(voix, "ecrire_mp3", side_effect=faux_mp3):
            page = self.generer(self.reponse_ia())
        rapport = self.rapport()
        self.assertTrue(rapport.audio.name.endswith(".mp3"))
        self.assertContains(page, "data-voix-audio")
        self.assertIn("Recommandations.", self.texte_lu)
        # On lit le texte enregistré (avec les noms remis par rapport_ia), dans l'ordre de la page
        self.assertTrue(self.texte_lu.startswith(rapport.contenu["titre"]))
        self.assertIn(rapport.contenu["joueur_cle"]["raison"], self.texte_lu)
        # Régénérer remplace le fichier au lieu d'en empiler
        with mock.patch.object(voix, "ecrire_mp3", side_effect=faux_mp3):
            self.generer(self.reponse_ia(titre="Nouveau titre"))
        dossier = Path(self.rapport().audio.path).parent
        self.assertEqual(len(list(dossier.glob(f"rapport_match_{self.match.pk}*.mp3"))), 1)

    def test_sans_voix_naturelle_le_rapport_reste(self):
        page = self.generer(self.reponse_ia())                 # Edge-TTS « coupé » par le setUp
        rapport = self.rapport()
        self.assertEqual((rapport.source, bool(rapport.audio)), ("gemini", False))
        self.assertContains(page, "La voix du navigateur sera utilisée")
        self.assertNotContains(page, "data-voix-audio")

    def test_texte_a_lire(self):
        texte = voix.texte_a_lire({"titre": "Victoire 2–1", "resume": "0,8 xG à la 45+2.", "moments_cles": [],
                                   "joueur_cle": None, "recommandations": [{"equipe": "Leicester", "texte": "Presser."}]})
        self.assertEqual(texte, "Victoire 2 à 1 0,8 x G à la 45 plus 2. Recommandations. Leicester. Presser.")

    def test_bonne_reponse_enregistree_et_affichee(self):
        page = self.generer(self.reponse_ia())
        rapport = self.rapport()
        self.assertEqual((rapport.source, rapport.cree_par), ("gemini", self.staff))
        nom = rapport.contenu["joueur_cle"]["nom"]
        self.assertEqual(rapport.contenu["moments_cles"], [{"minute": "21", "texte": f"{nom} marque."}])
        self.assertContains(page, "Tirer plus souvent.")
        self.assertContains(page, "avec 0,50 xG. Le Club")            # nombres à la française
        self.assertNotContains(page, "IA indisponible")
        self.assertFalse(page.context["rapport_perime"])

    def test_aucun_nom_de_joueur_envoye(self):
        joueur = Joueur.objects.create(nom="Msakni", prenom="Youssef", equipe=self.est, numero_maillot=7)
        EvenementMatch.objects.create(match=self.match, equipe=self.est, joueur=joueur, type_evenement="BUT", minute=21,
                                      description="Passe décisive : Anice Badri")
        EvenementMatch.objects.create(match=self.match, equipe=self.est, joueur=joueur, type_evenement="CJ", minute=30,
                                      description="Dispute avec Khalil")
        Performance.objects.create(joueur=joueur, match=self.match, minutes_jouees=90)
        self.generer(self.reponse_ia())
        envoye = self.gemini.call_args[0][0]
        for nom in ("Msakni", "Youssef", "Badri", "Khalil"):
            self.assertNotIn(nom, envoye)
        self.assertIn("Espérance ST", envoye)

    def test_mauvaises_reponses_donnent_le_rapport_de_secours(self):
        une_seule_equipe = [{"equipe": "domicile", "texte": "x"}] * 3
        mauvaises = {
            "pas du JSON": "désolé",
            "joueur inventé": self.reponse_ia(resume="J99 a tout changé."),
            "minute inventée": self.reponse_ia(moments_cles=[{"minute": "88", "texte": "But."}]),
            "autre joueur clé": self.reponse_ia(joueur_cle={"joueur": "J2", "raison": "Bon match."}),
            "deux recommandations": self.reponse_ia(recommandations=une_seule_equipe[:2]),
            "une équipe oubliée": self.reponse_ia(recommandations=une_seule_equipe),
            "équipe mal formée": self.reponse_ia(recommandations=[{"equipe": ["domicile"], "texte": "x"}] * 3),
            "titre absent": self.reponse_ia(titre=None),
            "résumé trop long": self.reponse_ia(resume="a" * 5000),
            "mauvaise forme": self.reponse_ia(moments_cles="aucun"),
        }
        for cas, reponse in mauvaises.items():
            with self.subTest(cas):
                page = self.generer(reponse)
                self.assertEqual(self.rapport().source, "secours")
                self.assertEqual(len(self.rapport().contenu["recommandations"]), 3)
                self.assertContains(page, "Rapport automatique (IA indisponible)")

    def test_panne_de_gemini(self):
        for erreur in (ErreurIA("quota épuisé"), ConnectionResetError(), json.JSONDecodeError("x", "", 0)):
            with self.subTest(type(erreur).__name__):
                self.assertEqual(self.generer(erreur=erreur).status_code, 200)
                self.assertEqual(self.rapport().source, "secours")

    def test_une_panne_ne_remplace_pas_un_bon_rapport(self):
        self.generer(self.reponse_ia())
        page = self.generer(erreur=ErreurIA("quota épuisé"))
        self.assertEqual(self.rapport().source, "gemini")
        self.assertContains(page, "ancien rapport est conservé")

    def test_regenerer_remplace_l_ancien(self):
        self.generer(erreur=ErreurIA("panne"))
        self.generer(self.reponse_ia(titre="Nouveau titre"))
        self.assertEqual((self.rapport().source, self.rapport().contenu["titre"]), ("gemini", "Nouveau titre"))

    def test_ouvrir_la_page_n_appelle_jamais_gemini(self):
        self.generer(self.reponse_ia())
        self.gemini.reset_mock()
        with self.en_ligne():
            self.client.get(self.match.get_absolute_url(), {"onglet": "analyse"})
        self.gemini.assert_not_called()

    def test_rapport_signale_si_les_chiffres_changent(self):
        self.generer(self.reponse_ia())
        Match.objects.filter(pk=self.match.pk).update(score_domicile=2)
        with self.en_ligne():
            page = self.client.get(self.match.get_absolute_url(), {"onglet": "analyse"})
        self.assertTrue(page.context["rapport_perime"])
        self.assertContains(page, "Les chiffres du match ont changé")

    def test_droits(self):
        self.generer(self.reponse_ia())
        self.client.force_login(self.utilisateur_joueur)
        with self.en_ligne():
            page = self.client.get(self.match.get_absolute_url(), {"onglet": "analyse"})
        self.assertContains(page, "Tirer plus souvent.")             # un joueur lit et écoute le rapport…
        self.assertContains(page, "data-voix-lire")
        self.assertNotContains(page, self.url)                       # … mais n'a pas le bouton
        self.gemini.reset_mock()
        self.assertEqual(self.client.post(self.url).status_code, 403)
        self.gemini.assert_not_called()
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url).status_code, 405)  # POST uniquement
        self.client.logout()
        self.assertEqual(self.client.post(self.url).status_code, 302)

    def test_entraineur_du_club_genere_le_premier_rapport(self):
        coach = Entraineur(email="coach.est@devai.tn", nom="Coach", prenom="Un", role=Utilisateur.Role.ENTRAINEUR, equipe=self.est)
        coach.set_password("motdepasse123")
        coach.save()
        autre = Entraineur(email="coach.autre@devai.tn", nom="Coach", prenom="Deux", role=Utilisateur.Role.ENTRAINEUR)
        autre.set_password("motdepasse123")
        autre.save()
        # Un entraîneur d'un autre club ne voit pas le bouton et reçoit un refus
        self.client.force_login(autre)
        with self.en_ligne():
            self.assertNotContains(self.client.get(self.match.get_absolute_url(), {"onglet": "analyse"}), self.url)
        self.assertEqual(self.client.post(self.url).status_code, 403)
        # L'entraîneur de l'Espérance voit « Générer le rapport » et peut le créer
        self.client.force_login(coach)
        with self.en_ligne():
            page = self.client.get(self.match.get_absolute_url(), {"onglet": "analyse"})
        self.assertContains(page, self.url)
        self.assertContains(page, "Générer le rapport")
        self.generer(self.reponse_ia())
        self.assertEqual(self.rapport().cree_par_id, coach.pk)
        # Une fois le rapport créé, il ne peut plus le régénérer (quota Gemini) : le bouton disparaît
        with self.en_ligne():
            page = self.client.get(self.match.get_absolute_url(), {"onglet": "analyse"})
        self.assertNotContains(page, self.url)
        self.gemini.reset_mock()
        self.assertEqual(self.client.post(self.url).status_code, 403)
        self.gemini.assert_not_called()

    def test_pas_de_rapport_pour_un_match_a_venir(self):
        Match.objects.filter(pk=self.match.pk).update(statut=Match.Statut.PROGRAMME)
        self.assertEqual(self.client.post(self.url).status_code, 404)

    def test_match_sans_statsbomb(self):
        Match.objects.filter(pk=self.match.pk).update(reference_statsbomb=None)
        joueur = Joueur.objects.create(nom="Msakni", prenom="Youssef", equipe=self.est, numero_maillot=7)
        EvenementMatch.objects.create(match=self.match, equipe=self.est, joueur=joueur, type_evenement="BUT", minute=12)
        page = self.generer(erreur=ErreurIA("panne"))
        contenu = self.rapport().contenu
        self.assertEqual(contenu["joueur_cle"], {"nom": "Youssef Msakni", "raison": "1 but."})
        self.assertEqual(contenu["moments_cles"], [{"minute": "12", "texte": "But : Youssef Msakni (Espérance ST)."}])
        self.assertContains(page, "Visuels disponibles pour les matchs reliés à StatsBomb")

    def test_match_sans_aucune_donnee(self):
        Match.objects.filter(pk=self.match.pk).update(
            reference_statsbomb=None, score_domicile=None, score_exterieur=None)
        self.generer(erreur=ErreurIA("panne"))
        contenu = self.rapport().contenu
        self.assertIsNone(contenu["joueur_cle"])
        self.assertEqual((contenu["moments_cles"], len(contenu["recommandations"])), ([], 3))

    def test_statsbomb_injoignable(self):
        self.client.post(self.url)                                    # hors ligne, sans copie locale
        self.assertFalse(RapportAnalyseIA.objects.exists())
        self.gemini.assert_not_called()


# ---------------------------------------------------------------------------
# Coach tactique IA
# ---------------------------------------------------------------------------

class CoachIATest(DonneesDeTest):
    """L'Espérance (14 joueurs) prépare son match contre le Club Africain. Gemini est toujours simulé."""

    POSTES_442 = ["GB", "DG", "DC1", "DC2", "DD", "MG", "MC1", "MC2", "MD", "BU1", "BU2"]

    def setUp(self):
        super().setUp()
        postes = ["GB"] + ["DEF"] * 4 + ["MIL"] * 4 + ["ATT"] * 2 + ["GB", "DEF", "ATT"]
        self.joueurs = [Joueur.objects.create(email=f"est{n}@devai.tn", nom=f"Nomest{chr(65 + n)}", prenom="Ali", poste=poste,
                                              equipe=self.est, numero_maillot=n + 1) for n, poste in enumerate(postes)]
        self.adverse = Joueur.objects.create(email="ca9@devai.tn", nom="Khénissi", prenom="Taha", poste="ATT", equipe=self.ca, numero_maillot=9)
        self.coach = self.entraineur("coach@devai.tn", self.est)
        self.client.force_login(self.coach)
        self.url = reverse("competitionApp:match_preparer", args=[self.match.pk])

    def entraineur(self, email, equipe):
        coach = Entraineur(email=email, nom="Coach", prenom="Un", role=Utilisateur.Role.ENTRAINEUR, equipe=equipe)
        coach.set_password("motdepasse123")
        coach.save()
        return coach

    def reponse_ia(self, **modifs):
        """Une bonne réponse. Les codes suivent l'ordre de dossier.joueurs."""
        dossier = coach_ia.Dossier(self.match, self.est)
        codes = [dossier.codes[j.pk] for j in self.joueurs]
        return json.dumps({
            "reponse": f"Je fais confiance à {codes[9]}.", "dispositif": "4-4-2",
            "titulaires": [{"joueur": c, "poste": p} for c, p in zip(codes, self.POSTES_442)],
            "banc": codes[11:], "plan_de_jeu": ["Presser.", "Centrer.", "Rester compacts."],
            "points_attention": ["Ils jouent vite."], **modifs,
        })

    def envoyer(self, action, *reponses, **champs):
        self.gemini_coach.reset_mock()
        self.gemini_coach.side_effect = list(reponses) or ErreurIA("panne")
        return self.client.post(self.url, {"action": action, "equipe": self.est.pk, **champs}, follow=True)

    def conversation(self):
        return ConversationTactique.objects.first()

    # --- Proposition ---

    def test_bonne_proposition(self):
        page = self.envoyer("proposer", self.reponse_ia())
        conversation = self.conversation()
        self.assertEqual((conversation.source, conversation.auteur_id), ("gemini", self.coach.pk))
        self.assertEqual(conversation.proposition["titulaires"][0], {"joueur_id": self.joueurs[0].pk, "poste": "GB"})
        self.assertContains(page, "Je fais confiance à Ali NomestJ.")
        self.assertContains(page, '<g class="noeud noeud-choix', count=11)
        self.assertContains(page, 'class="prepa-fiche"', count=11)          # une fiche « Pourquoi lui ? » par titulaire
        self.assertNotContains(page, "Dernière réponse du coach IA")
        self.assertNotContains(page, "IA indisponible")

    def test_mauvaises_propositions_refusees(self):
        dossier = coach_ia.Dossier(self.match, self.est)
        codes = [dossier.codes[j.pk] for j in self.joueurs]
        bons = [{"joueur": c, "poste": p} for c, p in zip(codes, self.POSTES_442)]
        adverse = dossier.codes_adverses["Taha Khénissi"]
        mauvaises = {
            "dix titulaires": {"titulaires": bons[:10]},
            "joueur en double": {"titulaires": bons[:10] + [{"joueur": codes[0], "poste": "BU2"}]},
            "joueur adverse": {"titulaires": bons[:10] + [{"joueur": adverse, "poste": "BU2"}]},
            "joueur inventé": {"titulaires": bons[:10] + [{"joueur": "J99", "poste": "BU2"}]},
            "poste inconnu": {"titulaires": bons[:10] + [{"joueur": codes[10], "poste": "XX"}]},
            "attaquant dans le but": {"titulaires": [{"joueur": codes[13], "poste": "GB"}, *bons[1:]], "banc": []},
            "gardien en attaque": {"titulaires": bons[:10] + [{"joueur": codes[11], "poste": "BU2"}], "banc": []},
            "attaquant en défense": {"titulaires": [
                bons[0], {"joueur": codes[9], "poste": "DG"}, *bons[2:9], {"joueur": codes[1], "poste": "BU1"}, bons[10]]},
            "titulaire aussi sur le banc": {"banc": [codes[0]]},
            "banc trop court": {"banc": codes[11:13]},
            "dispositif inconnu": {"dispositif": "1-1-8"},
            "plan trop court": {"plan_de_jeu": ["Presser."]},
            "mauvaise forme": {"titulaires": "tous"},
            "nom inventé dans le texte": {"reponse": "J99 sera décisif."},
        }
        for cas, modifs in mauvaises.items():
            with self.subTest(cas), self.assertRaises(ErreurIA):
                coach_ia.lire_proposition(json.loads(self.reponse_ia(**modifs)), dossier)

    def test_une_erreur_est_corrigee_au_deuxieme_essai(self):
        self.envoyer("proposer", self.reponse_ia(dispositif="1-1-8"), self.reponse_ia())
        self.assertEqual(self.conversation().source, "gemini")
        self.assertIn("Le dispositif n'existe pas", self.gemini_coach.call_args[0][0])

    def test_secours_si_l_ia_echoue(self):
        for reponses in ([], ["pas du JSON", "toujours pas"]):
            with self.subTest(reponses):
                page = self.envoyer("proposer", *reponses)
                conversation = self.conversation()
                self.assertEqual(conversation.source, "secours")
                dossier = coach_ia.Dossier(self.match, self.est)
                self.assertEqual(coach_ia.verifier_equipe(conversation.proposition, dossier.disponibles), "")
                self.assertContains(page, "Proposition automatique (IA indisponible)")

    def test_blesses_et_suspendus_ecartes(self):
        Joueur.objects.filter(pk=self.joueurs[1].pk).update(statut=Joueur.Statut.BLESSE)
        precedent = Match.objects.create(
            competition=self.ligue, equipe_domicile=self.ca, equipe_exterieur=self.est, statut=Match.Statut.TERMINE,
            date_heure=date_heure(2026, 11, 15), score_domicile=0, score_exterieur=1)
        EvenementMatch.objects.create(match=precedent, equipe=self.est, joueur=self.joueurs[9], type_evenement="CR", minute=80)
        dossier = coach_ia.Dossier(self.match, self.est)
        absents = {j["id"]: j["absence"] for j in dossier.joueurs if j["absence"]}
        self.assertEqual(absents, {self.joueurs[1].pk: "Blessé",
                                   self.joueurs[9].pk: "Suspendu (carton rouge au dernier match)"})
        _, proposition = coach_ia.proposition_de_secours(dossier)
        choisis = {t["joueur_id"] for t in proposition["titulaires"]} | set(proposition["banc"])
        self.assertFalse(choisis & set(absents))
        self.assertEqual([r["lettre"] for r in dossier.notre_fiche["forme"]], ["V"])
        self.assertEqual([r["lettre"] for r in dossier.fiche_adversaire["forme"]], ["D"])

    def test_pas_assez_de_joueurs(self):
        Joueur.objects.filter(pk__in=[j.pk for j in self.joueurs[10:]]).delete()
        page = self.envoyer("proposer", "jamais demandé")
        self.gemini_coach.assert_not_called()
        self.assertFalse(ConversationTactique.objects.exists())
        self.assertContains(page, "il en faut 11")
        Joueur.objects.filter(pk=self.joueurs[0].pk).delete()
        for n in range(5):
            Joueur.objects.create(email=f"plus{n}@devai.tn", nom=f"Plus{n}", prenom="A", poste="MIL", equipe=self.est, numero_maillot=50 + n)
        self.assertIn("aucun gardien", coach_ia.Dossier(self.match, self.est).pourquoi_impossible())

    def test_le_onze_calcule_respecte_les_roles(self):
        dossier = coach_ia.Dossier(self.match, self.est)
        dossier.par_id[self.joueurs[7].pk].update(forme=10, minutes=450)         # un milieu en très grande forme…
        _, onze = coach_ia.choisir_onze(dossier.disponibles, "5-3-2")
        milieu = next(t["poste"] for t in onze if t["joueur_id"] == self.joueurs[7].pk)
        self.assertIn(milieu, ["MC1", "MDC", "MC2"])                             # … ne devient pas défenseur
        self.assertEqual(coach_ia.hors_de_leur_role(onze, "5-3-2", dossier.disponibles), [])
        self.assertEqual((coach_ia.cote_en_face("gauche"), coach_ia.cote_en_face(None)), ("droit", None))

    # --- Noms et conversation ---

    def test_aucun_nom_envoye(self):
        self.envoyer("proposer", self.reponse_ia())
        self.envoyer("message", self.reponse_ia(), question="Et si nomestb est blessé ? Ali NomestC et KHENISSI ?")
        envoye = self.gemini_coach.call_args[0][0]
        for nom in ("nomest", "khenissi", "khénissi", "taha"):
            self.assertNotIn(nom, envoye.lower())
        self.assertIn("Espérance ST", envoye)

    def test_question_puis_reponse(self):
        self.envoyer("proposer", self.reponse_ia())
        page = self.envoyer("message", self.reponse_ia(reponse="D'accord, plus prudent."), question="Plus défensif ?")
        self.assertEqual([m["auteur"] for m in self.conversation().messages], ["ia", "entraineur", "ia"])
        self.assertContains(page, "D&#x27;accord, plus prudent.")
        self.assertContains(page, "Encore 9 messages")

    # --- « Pourquoi lui ? » et changements surlignés ---

    def test_raisons_de_l_ia_et_raisons_calculees(self):
        dossier = coach_ia.Dossier(self.match, self.est)
        codes = [dossier.codes[j.pk] for j in self.joueurs]
        raisons = {codes[9]: "Il marque contre les équipes qui défendent bas.", codes[12]: "Remplaçant.",
                   "J99": "Inventé.", codes[1]: "x" * 300}
        _, proposition = coach_ia.lire_proposition(json.loads(self.reponse_ia(raisons=raisons)), dossier)
        # Seule la raison d'un titulaire, courte, est gardée (banc, joueur inventé et texte trop long ignorés)
        self.assertEqual(proposition["raisons"], {str(self.joueurs[9].pk): "Il marque contre les équipes qui défendent bas."})
        dessin = coach_ia.dessiner_equipe(proposition, dossier)
        avant_centre = next(j for j in dessin["titulaires"] if j["id"] == self.joueurs[9].pk)
        self.assertEqual(avant_centre["raison_ia"], "Il marque contre les équipes qui défendent bas.")
        self.assertTrue(avant_centre["raisons"])                     # nos phrases chiffrées, toujours là
        self.assertEqual(avant_centre["charge_niveau"], "ok")

    def test_niveaux_de_charge(self):
        self.assertEqual([coach_ia.niveau_de_charge(m)[0] for m in (0, 149, 150, 209, 210)],
                         ["ok", "ok", "elevee", "elevee", "forte"])

    def test_changements_surlignes_apres_une_reponse(self):
        self.envoyer("proposer", self.reponse_ia())
        dossier = coach_ia.Dossier(self.match, self.est)
        codes = [dossier.codes[j.pk] for j in self.joueurs]
        titulaires = [{"joueur": c, "poste": p} for c, p in zip(codes, self.POSTES_442)]
        titulaires[10] = {"joueur": codes[13], "poste": "BU2"}           # l'attaquant n° 14 remplace le n° 11
        banc = [codes[10], codes[11], codes[12]]
        page = self.envoyer("message", self.reponse_ia(titulaires=titulaires, banc=banc), question="Plus de vitesse ?")
        self.assertIsNotNone(self.conversation().proposition_precedente)
        self.assertContains(page, "Dernière réponse du coach IA")
        self.assertContains(page, f"Sort : {self.joueurs[10].prenom} {self.joueurs[10].nom}")
        self.assertContains(page, f"Entre : {self.joueurs[13].prenom} {self.joueurs[13].nom}")
        self.assertContains(page, "noeud-choix is-nouveau", count=1)
        # Une réponse qui garde la même équipe : plus rien à surligner
        page = self.envoyer("message", self.reponse_ia(titulaires=titulaires, banc=banc), question="Merci")
        self.assertIsNone(self.conversation().proposition_precedente)
        self.assertNotContains(page, "Dernière réponse du coach IA")

    def test_panne_pendant_la_discussion(self):
        self.envoyer("proposer", self.reponse_ia())
        avant = self.conversation().proposition
        page = self.envoyer("message", question="Plus défensif ?")
        self.assertEqual((self.conversation().proposition, len(self.conversation().messages)), (avant, 1))
        self.assertContains(page, "Plus défensif ?</textarea>")                 # la question n'est pas perdue

    def test_limite_de_messages(self):
        self.envoyer("proposer", self.reponse_ia())
        conversation = self.conversation()
        conversation.messages = [{"auteur": "entraineur", "texte": "?"}] * coach_ia.QUESTIONS_MAX
        conversation.save()
        page = self.envoyer("message", self.reponse_ia(), question="Encore une")
        self.gemini_coach.assert_not_called()
        self.assertContains(page, "Limite de messages atteinte")

    def test_question_vide_ou_echappee(self):
        self.envoyer("proposer", self.reponse_ia())
        self.envoyer("message", self.reponse_ia(), question="   ")
        self.gemini_coach.assert_not_called()
        page = self.envoyer("message", self.reponse_ia(), question="<script>alert(1)</script>")
        self.assertNotContains(page, "<script>alert(1)")

    # --- Brouillon ---

    def test_brouillon_cree_une_seule_fois(self):
        self.envoyer("proposer", self.reponse_ia())
        page = self.envoyer("brouillon")
        composition = Composition.objects.get()
        editeur = reverse("entraineur:composition_editer", args=[composition.pk])
        self.assertRedirects(page, f"{editeur}?{urlencode({'retour': f'{self.url}?equipe={self.est.pk}'})}")
        # Le retour de l'éditeur ramène à la préparation, avec le fil d'Ariane du match
        self.assertEqual((page.context["url_retour"], page.context["libelle_retour"]),
                         (f"{self.url}?equipe={self.est.pk}", "Retour à la préparation"))
        self.assertEqual([libelle for libelle, _ in page.context["fil_ariane"]][-1], "Préparer le match")
        # Un capitaine est désigné : l'éditeur l'exige pour valider
        self.assertEqual(composition.slots.filter(role="CAPITAINE", est_titulaire=True).count(), 1)
        self.assertEqual((composition.statut, composition.equipe, composition.match, composition.dispositif),
                         ("BROUILLON", self.est, self.match, "4-4-2"))
        self.assertEqual(composition.slots.filter(est_titulaire=True).count(), 11)
        self.assertEqual(list(composition.slots.filter(est_titulaire=False).values_list("poste_code", flat=True)),
                         ["BANC_1", "BANC_2", "BANC_3"])
        self.envoyer("brouillon")
        self.assertEqual(Composition.objects.count(), 1)

    def test_les_quatre_etapes(self):
        def etats(page):
            return [e["etat"] for e in page.context["etapes"]]
        page = self.client.get(self.url, {"equipe": self.est.pk})
        self.assertEqual(etats(page), ["faite", "faite", "en_cours", "a_faire"])
        self.assertContains(page, "Proposer une équipe")
        self.assertNotContains(page, 'id="discussion"')                    # pas encore de discussion
        self.assertContains(page, 'id="onglet-adversaire"')                # l'adversaire et nos joueurs : en onglets
        self.assertContains(page, 'id="onglet-effectif"')
        self.assertNotContains(page, "Ouvrir dans l'éditeur")

        page = self.envoyer("proposer", self.reponse_ia())
        self.assertEqual(etats(page), ["faite", "faite", "faite", "en_cours"])
        self.assertEqual(page.context["etapes"][2]["resume"], "4-4-2 proposé")
        self.assertContains(page, 'class="salle salle-duo"')               # terrain et discussion côte à côte
        self.assertContains(page, 'id="discussion"')
        self.assertContains(page, 'id="onglet-plan"')
        self.assertContains(page, "Ouvrir dans l'éditeur")

        self.envoyer("brouillon")
        page = self.client.get(self.url, {"equipe": self.est.pk})
        composition = Composition.objects.get()
        self.assertEqual(page.context["etapes"][3]["resume"], f"Brouillon « {composition.nom} »")
        self.assertEqual(etats(page)[3], "en_cours")
        Composition.objects.update(statut=Composition.Statut.VALIDEE)
        page = self.client.get(self.url, {"equipe": self.est.pk})
        self.assertEqual(etats(page), ["faite"] * 4)

    def test_terrain_maillots_et_banc_a_glisser(self):
        page = self.envoyer("proposer", self.reponse_ia())
        dessin = page.context["dessin"]
        self.assertContains(page, 'class="maillot"', count=11)
        self.assertContains(page, "data-cible ", count=11)                  # chaque titulaire reçoit un remplaçant
        self.assertContains(page, 'class="maillot-brassard"', count=1)      # un seul capitaine
        self.assertEqual([j["gardien"] for j in dessin["titulaires"]].count(True), 1)
        self.assertContains(page, 'data-banc="', count=len(self.conversation().proposition["banc"]))
        self.assertContains(page, "glisser sur un titulaire", count=len(self.conversation().proposition["banc"]))
        self.assertContains(page, 'class="prepa-suggestions"')
        # La limite de messages atteinte, ce qui écrit un message disparaît
        conversation = self.conversation()
        conversation.messages = [{"auteur": "entraineur", "texte": "?"}] * coach_ia.QUESTIONS_MAX
        conversation.save()
        page = self.client.get(self.url, {"equipe": self.est.pk})
        self.assertNotContains(page, "glisser sur un titulaire")
        self.assertNotContains(page, 'class="prepa-suggestions"')
        self.assertNotContains(page, "Autre poste ?")

    def test_composition_deja_preparee_affichee(self):
        self.envoyer("proposer", self.reponse_ia())
        self.envoyer("brouillon")
        page = self.client.get(self.url, {"equipe": self.est.pk})
        self.assertContains(page, "Brouillon")
        self.assertIn("retour=", page.context["composition_url"])

    def test_retour_vers_un_autre_site_refuse(self):
        self.envoyer("proposer", self.reponse_ia())
        self.envoyer("brouillon")
        composition = Composition.objects.get()
        page = self.client.get(reverse("entraineur:composition_editer", args=[composition.pk]),
                               {"retour": "https://pirate.example/"})
        self.assertEqual((page.context["url_retour"], page.context["libelle_retour"]),
                         (self.match.get_absolute_url(), "Retour au match"))

    def test_pas_de_brouillon_si_un_joueur_s_est_blesse(self):
        self.envoyer("proposer", self.reponse_ia())
        Joueur.objects.filter(pk=self.joueurs[5].pk).update(statut=Joueur.Statut.BLESSE)
        page = self.envoyer("brouillon")
        self.assertFalse(Composition.objects.exists())
        self.assertContains(page, "pas disponible")
        Joueur.objects.filter(pk=self.joueurs[5].pk).delete()                   # la page ne plante pas
        self.assertEqual(self.client.get(self.url).status_code, 200)

    # --- Droits ---

    def test_droits(self):
        autre = self.entraineur("autre@devai.tn", self.ess)
        sans_club = self.entraineur("sansclub@devai.tn", None)
        for utilisateur in (self.staff, self.utilisateur_joueur, autre, sans_club):
            self.client.force_login(utilisateur)
            self.assertEqual((utilisateur.email, self.client.get(self.url).status_code), (utilisateur.email, 403))
            self.assertEqual(self.client.post(self.url, {"action": "proposer"}).status_code, 403)
            self.assertNotContains(self.client.get(self.match.get_absolute_url()), self.url)
        self.gemini_coach.assert_not_called()
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_un_entraineur_ne_prepare_que_son_equipe(self):
        self.assertContains(self.client.get(self.match.get_absolute_url()), self.url)
        reponse = self.client.get(self.url, {"equipe": self.ca.pk})
        self.assertEqual(reponse.context["equipe"], self.est)
        for role in (Utilisateur.Role.ADMIN, Utilisateur.Role.PRESIDENT):
            self.client.force_login(Utilisateur.objects.create_user(
                email=f"{role.lower()}@devai.tn", password="motdepasse123", nom="N", prenom="P", role=role))
            self.assertEqual(self.client.get(self.url, {"equipe": self.ca.pk}).context["equipe"], self.ca)

    def test_seulement_un_match_programme(self):
        Match.objects.filter(pk=self.match.pk).update(statut=Match.Statut.TERMINE)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertNotContains(self.client.get(self.match.get_absolute_url()), self.url)


class FicheAdversaireTest(AvecMatchStatsBomb):
    """bilan_equipe et effectif, à partir d'un match terminé relié à StatsBomb."""

    def setUp(self):
        super().setUp()
        self.prochain = Match.objects.create(
            competition=self.ligue, equipe_domicile=self.ca, equipe_exterieur=self.est, date_heure=date_heure(2026, 11, 27))

    def test_fiche(self):
        with self.en_ligne():
            fiche = adversaire.bilan_equipe(self.est, self.prochain)
            joueur = Joueur.objects.create(email="statsbomb.1.5@devai.tn", nom="Un", prenom="J", poste="ATT", equipe=self.est)
            Performance.objects.create(joueur=joueur, match=self.match, minutes_jouees=90)
            fiche_joueur_ = adversaire.effectif(self.est, self.prochain)[0]
        self.assertEqual((fiche["xg_pour"], fiche["xg_contre"], fiche["buts_pour"]), (0.5, 0, 1))
        self.assertEqual((fiche["dangereux"][0]["xg"], fiche["cotes"]["parts"]["axe"]), (0.5, 100))
        self.assertEqual((fiche_joueur_["postes"], fiche_joueur_["forme"], fiche_joueur_["charge"]), (["MC"], 7.0, 90))
        self.assertEqual(fiche_joueur_["poste"], "MIL")                         # le poste joué, pas celui de la fiche

    def test_donnees_injoignables(self):
        fiche = adversaire.bilan_equipe(self.est, self.prochain)                # hors ligne
        self.assertEqual((fiche["nb_analyses"], fiche["xg_pour"], fiche["cotes"], len(fiche["forme"])), (0, None, None, 1))

    def test_cote_d_attaque(self):
        def analyse_avec(ligne):
            cases = [[0] * 12 for _ in range(8)]
            cases[ligne][10] = 5
            return [({"domicile": {"heatmap": {"cases": cases}}}, "domicile")]
        # L'équipe attaque vers la droite : les premières lignes (y = 0) sont son côté gauche
        self.assertEqual(adversaire.cotes_d_attaque(analyse_avec(0))["prefere"], "gauche")
        self.assertEqual(adversaire.cotes_d_attaque(analyse_avec(7))["prefere"], "droit")
        self.assertIsNone(adversaire.cotes_d_attaque(analyse_avec(4))["prefere"])


# ---------------------------------------------------------------------------
# Droits d'accès : chaque page du module, avec chaque rôle
# ---------------------------------------------------------------------------

class DroitsAccesTest(DonneesDeTest):
    """Qui peut ouvrir quoi ? Une page ajoutée dans urls.py sans être classée ici fait échouer le test."""

    TOUS = {"joueur", "scout", "entraineur", "autre_entraineur", "president", "staff", "admin"}
    GESTION = {"staff", "admin"}                                    # modifier les matchs et les données
    PREPARATION = {"entraineur", "president", "admin"}              # l'entraîneur d'un des deux clubs
    RAPPORT = {"entraineur", "staff", "admin"}                      # premier rapport : aussi l'entraîneur d'un des clubs
    ADMIN = {"admin"}

    def setUp(self):
        super().setUp()
        Role = Utilisateur.Role
        self.comptes = {"joueur": self.utilisateur_joueur, "staff": self.staff}
        for nom, role in (("scout", Role.SCOUT), ("president", Role.PRESIDENT), ("admin", Role.ADMIN)):
            self.comptes[nom] = Utilisateur.objects.create_user(
                email=f"{nom}@droits.test", password="motdepasse123", nom=nom, prenom="Test", role=role)
        for nom, equipe in (("entraineur", self.est), ("autre_entraineur", self.ess)):
            self.comptes[nom] = Entraineur.objects.create(
                email=f"{nom}@droits.test", nom=nom, prenom="Test", role=Role.ENTRAINEUR, equipe=equipe)
        joueur = Joueur.objects.create(email="j9@droits.test", nom="Neuf", prenom="Ali", poste="ATT", equipe=self.est)
        but = EvenementMatch.objects.create(match=self.match, joueur=joueur, equipe=self.est, minute=5,
                                            type_evenement=EvenementMatch.TypeEvenement.BUT)
        import_ = ImportStatistiques.objects.create(
            match=self.match, auteur=self.staff, source=SourceDonnees.CSV, mode=ImportStatistiques.Mode.FICHIER,
            nom_fichier="stats.csv", empreinte="a" * 64,
            donnees={"equipes": []})
        # Certaines pages existent seulement pour un match joué, ou pour un match validé
        joue, valide = [Match.objects.create(
            competition=self.ligue, equipe_domicile=self.est, equipe_exterieur=self.ca, date_heure=date_heure(2026, 9, jour),
            statut=Match.Statut.TERMINE, score_domicile=1, score_exterieur=0) for jour in (6, 13)]
        Match.objects.filter(pk=valide.pk).update(valide_par=self.staff, date_validation=timezone.now())
        m, c, e, i, j, v = self.match.pk, self.ligue.pk, but.pk, import_.pk, joue.pk, valide.pk
        # nom de l'adresse -> (numéro, rôles autorisés)
        self.pages = {
            "match_list": (None, self.TOUS), "match_detail": (m, self.TOUS),
            "competition_list": (None, self.TOUS), "competition_detail": (c, self.TOUS),
            "comparateur": (None, self.TOUS), "donnees": (None, self.TOUS),
            "modele_csv": (None, self.TOUS), "export_csv": (None, self.TOUS),
            "match_create": (None, self.GESTION), "match_update": (m, self.GESTION), "match_delete": (m, self.GESTION),
            "match_validation": (j, self.GESTION), "match_statistiques": (j, self.GESTION),
            "match_performances": (j, self.GESTION), "rapport_generer": (j, self.RAPPORT),
            "import_choix": (j, self.GESTION), "import_detail": (i, self.GESTION),
            "import_abandon": (i, self.GESTION), "import_annuler": (i, self.GESTION),
            "evenement_create": (m, self.GESTION), "evenement_update": (e, self.GESTION),
            "evenement_delete": (e, self.GESTION),
            "competition_create": (None, self.GESTION), "competition_update": (c, self.GESTION),
            "competition_delete": (c, self.GESTION),
            "match_preparer": (m, self.PREPARATION),
            "match_annuler_validation": (v, self.ADMIN),
        }

    def adresse(self, nom):
        numero = self.pages[nom][0]
        return reverse(f"competitionApp:{nom}", args=[numero] if numero else [])

    def test_toutes_les_pages_sont_classees(self):
        from .urls import urlpatterns
        self.assertEqual({u.name for u in urlpatterns}, set(self.pages))

    def test_visiteur_non_connecte_renvoye_a_la_connexion(self):
        for nom in self.pages:
            for methode in (self.client.get, self.client.post):
                with self.subTest(page=nom, methode=methode.__name__):
                    reponse = methode(self.adresse(nom))
                    self.assertEqual(reponse.status_code, 302)
                    self.assertTrue(reponse.url.startswith(str(settings.LOGIN_URL) if str(settings.LOGIN_URL).startswith("/")
                                                           else reverse(settings.LOGIN_URL)), reponse.url)

    def test_chaque_role_ouvre_seulement_ses_pages(self):
        for role, compte in self.comptes.items():
            self.client.force_login(compte)
            for nom, (_, autorises) in self.pages.items():
                with self.subTest(role=role, page=nom):
                    code = self.client.get(self.adresse(nom)).status_code
                    if role in autorises:
                        self.assertIn(code, (200, 302, 405))        # 405 : page qui répond seulement à un bouton
                    else:
                        self.assertEqual(code, 403)

    def test_un_bouton_interdit_ne_change_rien(self):
        """Envoyer directement le formulaire, sans passer par la page, est refusé aussi."""
        for role, compte in self.comptes.items():
            self.client.force_login(compte)
            for nom, (_, autorises) in self.pages.items():
                if role not in autorises:
                    with self.subTest(role=role, page=nom):
                        self.assertEqual(self.client.post(self.adresse(nom)).status_code, 403)
        self.assertTrue(Match.objects.filter(pk=self.match.pk).exists())
