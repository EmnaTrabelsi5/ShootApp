"""Règles de l'éditeur de composition : bon club, bon match, une seule feuille validée, joueurs disponibles."""
import json
from datetime import date, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from competitionApp.models import Competition, EvenementMatch, Match
from equipeApp.models import Equipe
from joueurApp.models import Joueur
from utilisateurApp.models import Utilisateur

from .formations import get_formation_slots
from .models import Composition, Entraineur


class ReglesCompositionTests(TestCase):

    def setUp(self):
        self.club = Equipe.objects.create(nom="Club A", ville="Tunis")
        self.rival = Equipe.objects.create(nom="Club B", ville="Sfax")
        self.vide = Equipe.objects.create(nom="Club Vide", ville="Gabès")
        self.joueurs = [
            Joueur.objects.create(email=f"a{n}@compo.test", nom=f"Nom{n}", prenom="Ali", numero_maillot=n, equipe=self.club,
                                  poste=Joueur.Poste.GARDIEN if n == 1 else Joueur.Poste.MILIEU)
            for n in range(1, 15)]
        self.etranger = Joueur.objects.create(email="b1@compo.test", nom="Rival", prenom="Sami", equipe=self.rival,
                                              poste=Joueur.Poste.MILIEU, numero_maillot=1)
        self.coach = Entraineur.objects.create_user(
            email="coach@compo.test", password="pass", nom="Ben", prenom="Sami",
            type=Entraineur.TypeEntraineur.PRINCIPAL, equipe=self.club)
        self.admin = Utilisateur.objects.create_superuser(
            email="admin@compo.test", password="pass", nom="Admin", prenom="Un")
        aujourd_hui = timezone.localdate()
        self.ligue = Competition.objects.create(
            nom="Ligue", type="Championnat",
            date_debut=aujourd_hui - timedelta(days=60), date_fin=aujourd_hui + timedelta(days=60))
        self.a_venir = self.match(7)
        self.client.force_login(self.coach)

    def match(self, jours, domicile=None, exterieur=None, **valeurs):
        return Match.objects.create(
            competition=self.ligue, equipe_domicile=domicile or self.club, equipe_exterieur=exterieur or self.rival,
            date_heure=timezone.now() + timedelta(days=jours), **valeurs)

    def match_joue(self):
        return self.match(-3, statut=Match.Statut.TERMINE, score_domicile=1, score_exterieur=0)

    def onze(self, banc=1):
        """Onze complet en 4-3-3 (le gardien est capitaine) et quelques remplaçants."""
        slots = [{"poste_code": s["poste_code"], "joueur_id": j.pk, "est_titulaire": True, "role": ""}
                 for s, j in zip(get_formation_slots("4-3-3"), self.joueurs)]
        slots[0]["role"] = "CAPITAINE"
        return slots + [{"poste_code": f"BANC_{n}", "joueur_id": j.pk, "est_titulaire": False, "ordre_banc": n, "role": ""}
                        for n, j in enumerate(self.joueurs[11:11 + banc], 1)]

    def enregistrer(self, statut="BROUILLON", pk=None, slots=None, match=None, **champs):
        url = (reverse("entraineur:composition_sauvegarder", args=[pk]) if pk
               else reverse("entraineur:composition_sauvegarder_nouveau"))
        donnees = {"nom": "Feuille", "dispositif": "4-3-3", "statut": statut, "match_id": match,
                   "slots": self.onze() if slots is None else slots, **champs}
        return self.client.post(url, json.dumps(donnees), content_type="application/json")

    def assertRefuse(self, reponse, texte):
        self.assertEqual(reponse.status_code, 400)
        self.assertIn(texte, " ".join(reponse.json()["errors"]))

    # --- Le club ---

    def test_joueur_d_un_autre_club_refuse(self):
        slots = [{"poste_code": "GB", "joueur_id": self.etranger.pk, "est_titulaire": True}]
        self.assertRefuse(self.enregistrer(slots=slots), "Sami Rival ne joue pas à Club A")
        self.assertFalse(Composition.objects.exists())

    def test_equipe_sans_joueur_liste_vide(self):
        self.client.force_login(self.admin)
        page = self.client.get(reverse("entraineur:composition_creer"), {"equipe": self.vide.pk})
        self.assertEqual(page.context["equipe_active"], self.vide)
        self.assertEqual(json.loads(page.context["joueurs_json"]), [])

    def test_equipe_demandee_incorrecte_sans_erreur(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("entraineur:composition_creer"), {"equipe": "abc"}).status_code, 200)

    def test_le_coach_garde_son_equipe(self):
        page = self.client.get(reverse("entraineur:composition_creer"), {"equipe": self.rival.pk})
        self.assertEqual(page.context["equipe_active"], self.club)

    # --- Le match ---

    def test_seulement_les_matchs_a_jouer_de_l_equipe(self):
        self.match_joue()
        self.match(5, domicile=self.rival, exterieur=self.vide)
        page = self.client.get(reverse("entraineur:composition_creer"))
        self.assertEqual(list(page.context["matchs"]), [self.a_venir])

    def test_match_d_une_autre_equipe_refuse(self):
        autre = self.match(5, domicile=self.rival, exterieur=self.vide)
        self.assertRefuse(self.enregistrer(match=autre.pk), "n'est pas un match de Club A")
        self.assertRefuse(self.enregistrer(match="abc"), "n'est pas un match de Club A")

    def test_match_deja_joue_refuse_sauf_s_il_etait_lie(self):
        joue = self.match_joue()
        self.assertRefuse(self.enregistrer(match=joue.pk), "match programmé")
        ancienne = Composition.objects.create(nom="Ancienne", equipe=self.club, match=joue)
        self.assertEqual(self.enregistrer(pk=ancienne.pk, match=joue.pk).status_code, 200)

    def test_une_seule_composition_validee_par_match(self):
        premiere = self.enregistrer("VALIDEE", match=self.a_venir.pk).json()["id"]
        self.assertRefuse(self.enregistrer("VALIDEE", match=self.a_venir.pk), "déjà validée pour ce match")
        # On peut toujours revalider la même, ou garder un brouillon à côté
        self.assertEqual(self.enregistrer("VALIDEE", pk=premiere, match=self.a_venir.pk).status_code, 200)
        self.assertEqual(self.enregistrer(match=self.a_venir.pk).status_code, 200)

    def test_composition_restauree_redevient_brouillon_si_une_autre_est_validee(self):
        corbeille = Composition.objects.create(nom="Corbeille", equipe=self.club, match=self.a_venir,
                                               statut="VALIDEE", deleted_at=timezone.now())
        Composition.objects.create(nom="Actuelle", equipe=self.club, match=self.a_venir, statut="VALIDEE")
        self.client.post(reverse("entraineur:composition_restaurer", args=[corbeille.pk]))
        corbeille.refresh_from_db()
        self.assertEqual((corbeille.deleted_at, corbeille.statut), (None, "BROUILLON"))

    # --- Le banc et les données incorrectes ---

    def test_ordre_du_banc_incorrect(self):
        for ordre in ("abc", -1, 12):
            slots = self.onze()
            slots[-1]["ordre_banc"] = ordre
            self.assertRefuse(self.enregistrer(slots=slots), "ordre du banc")

    def test_deux_remplacants_au_meme_rang(self):
        slots = self.onze(banc=2)
        slots[-1]["ordre_banc"] = 1
        self.assertRefuse(self.enregistrer(slots=slots), "BANC_1 est occupé deux fois")

    def test_donnees_incorrectes_sans_erreur_500(self):
        self.assertEqual(self.enregistrer(slots="abc").status_code, 400)
        self.assertEqual(self.enregistrer(slots=[1, 2]).status_code, 400)
        self.assertEqual(self.enregistrer(id="abc").status_code, 404)
        url = reverse("entraineur:composition_sauvegarder_nouveau")
        self.assertEqual(self.client.post(url, "[]", content_type="application/json").status_code, 400)

    # --- Les absents ---

    def test_joueur_blesse_brouillon_oui_validation_non(self):
        Joueur.objects.filter(pk=self.joueurs[3].pk).update(statut=Joueur.Statut.BLESSE)
        self.assertEqual(self.enregistrer().status_code, 200)
        self.assertRefuse(self.enregistrer("VALIDEE"), "Ali Nom4 n'est pas disponible")

    def test_joueur_suspendu_apres_un_carton_rouge(self):
        EvenementMatch.objects.create(match=self.match_joue(), joueur=self.joueurs[3], equipe=self.club, minute=80,
                                      type_evenement=EvenementMatch.TypeEvenement.CARTON_ROUGE)
        self.assertRefuse(self.enregistrer("VALIDEE", match=self.a_venir.pk), "Suspendu")
        page = self.client.get(reverse("entraineur:composition_creer"))
        fiche = next(j for j in json.loads(page.context["joueurs_json"]) if j["id"] == self.joueurs[3].pk)
        self.assertIn("Suspendu", fiche["suspension"])

    # --- Le menu ---

    def test_compositions_hors_du_menu_mais_accessibles(self):
        adresse = reverse("entraineur:composition_liste")
        self.assertNotContains(self.client.get(reverse("competitionApp:match_list")), adresse)
        self.assertContains(self.client.get(reverse("entraineur:detail", args=[self.coach.pk])), adresse)
