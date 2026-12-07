from datetime import date, datetime

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from equipeApp.models import Equipe
from joueurApp.models import Joueur, Performance
from utilisateurApp.models import Utilisateur

from .calendrier import libelle_saison, lundi_de, saison_de
from .classement import calculer_classement
from .models import Competition, EvenementMatch, Match, StatistiqueMatch
from .statistiques import comparer_equipes, comparer_un_match


def date_heure(annee, mois, jour, heure=17):
    """Crée une date/heure avec le fuseau horaire du projet (Africa/Tunis)."""
    return timezone.make_aware(datetime(annee, mois, jour, heure, 0))


class DonneesDeTest(TestCase):
    """Données communes à tous les tests (créées avant chaque test)."""

    def setUp(self):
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
# Saisie des statistiques (vue)
# ---------------------------------------------------------------------------

class SaisieStatistiquesTest(DonneesDeTest):

    def setUp(self):
        super().setUp()
        self.match.statut = Match.Statut.TERMINE
        self.match.save()
        self.url = reverse("competitionApp:match_statistiques", args=[self.match.pk])

    def donnees(self, possession_domicile=60, possession_exterieur=40):
        """Données POST des deux formulaires (préfixes domicile- et exterieur-)."""
        donnees = {}
        for prefixe, possession in [("domicile", possession_domicile), ("exterieur", possession_exterieur)]:
            for champ, valeur in valeurs_stats(possession=possession).items():
                donnees[f"{prefixe}-{champ}"] = valeur
        return donnees

    def test_staff_enregistre_les_deux_equipes(self):
        self.client.force_login(self.staff)
        reponse = self.client.post(self.url, self.donnees())
        # Retour sur l'onglet « Statistiques » du match
        self.assertRedirects(reponse, self.match.get_absolute_url() + "?onglet=statistiques")
        self.assertEqual(self.match.statistiques.count(), 2)
        self.assertEqual(self.match.statistiques.get(equipe=self.est).possession, 60)

    def test_possession_totale_differente_de_100_refusee(self):
        self.client.force_login(self.staff)
        reponse = self.client.post(self.url, self.donnees(60, 50))
        self.assertEqual(reponse.status_code, 200)
        self.assertContains(reponse, "actuellement 110 %")
        self.assertEqual(self.match.statistiques.count(), 0)  # rien n'est enregistré

    def test_nouvelle_saisie_modifie_sans_creer_de_doublon(self):
        self.client.force_login(self.staff)
        self.client.post(self.url, self.donnees(60, 40))
        self.client.post(self.url, self.donnees(55, 45))
        self.assertEqual(self.match.statistiques.count(), 2)
        self.assertEqual(self.match.statistiques.get(equipe=self.est).possession, 55)

    def test_joueur_ne_peut_pas_saisir(self):
        self.client.force_login(self.utilisateur_joueur)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_match_valide_verrouille_les_statistiques(self):
        self.match.valide_par = self.staff
        self.match.save()
        self.client.force_login(self.staff)
        self.assertEqual(self.client.post(self.url, self.donnees()).status_code, 404)

    def test_detail_du_match_affiche_la_comparaison(self):
        self.client.force_login(self.staff)
        self.client.post(self.url, self.donnees())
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
