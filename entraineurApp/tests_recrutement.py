"""Tests du recrutement du staff : coach principal → président → candidat."""
from django.test import TestCase
from django.urls import reverse

from equipeApp.models import Equipe
from presidentApp.models import President
from utilisateurApp.models import Utilisateur

from .models import DemandeRecrutement, Entraineur

S = DemandeRecrutement.Statut


class RecrutementTests(TestCase):
    def setUp(self):
        self.president = President.objects.create_user(email="pres@rec.tn", password="Test2026!", prenom="Pia", nom="Pres")
        self.autre_president = President.objects.create_user(email="pres2@rec.tn", password="Test2026!", prenom="Bob", nom="Autre")
        self.club = Equipe.objects.create(nom="Club Rec", ville="Tunis", president=self.president)
        self.club2 = Equipe.objects.create(nom="Rival Rec", ville="Sfax", president=self.autre_president)
        self.coach = self.entraineur("coach", type="PRINCIPAL", equipe=self.club)
        self.rival = self.entraineur("rival", type="PRINCIPAL", equipe=self.club2)
        self.libre = self.entraineur("libre", type="ANALYSTE")

    def entraineur(self, nom, **champs):
        return Entraineur.objects.create_user(
            email=f"{nom}@rec.tn", password="Test2026!", prenom=nom.title(), nom="Rec", **champs)

    def poster(self, user, nom, pk, **data):
        self.client.force_login(user)
        return self.client.post(reverse(f"entraineur:{nom}", args=[pk]), data)

    def popup(self, user):
        self.client.force_login(user)
        return self.client.get(reverse("entraineur:recrutement_notification")).json().get("html", "")

    def demander(self, coach=None, **data):
        self.poster(coach or self.coach, "recruter", self.libre.pk, **data)
        return DemandeRecrutement.objects.filter(demandeur=coach or self.coach).first()

    def etat(self, demande):
        demande.refresh_from_db()
        self.libre.refresh_from_db()
        return demande.statut, self.libre.staff_de_id

    def test_parcours_complet(self):
        demande = self.demander(message="Besoin <b>vidéo</b>")
        self.assertEqual(self.etat(demande), (S.ATTENTE_PRESIDENT, None))
        self.assertEqual(self.popup(self.libre), "")            # le candidat ne sait encore rien
        self.assertEqual(self.popup(self.autre_president), "")
        popup = self.popup(self.president)
        self.assertIn("Demande de recrutement", popup)
        self.assertIn("&lt;b&gt;", popup)                       # le message est échappé

        self.poster(self.president, "recrutement_repondre", demande.pk, decision="accepter")
        self.assertEqual(self.etat(demande), (S.ATTENTE_CANDIDAT, None))
        self.assertEqual(self.popup(self.president), "")
        self.assertIn("Proposition pour vous", self.popup(self.libre))

        self.poster(self.libre, "recrutement_repondre", demande.pk, decision="accepter")
        self.assertEqual(self.etat(demande), (S.ACCEPTEE, self.coach.pk))
        self.assertIn("a accepté", self.popup(self.coach))
        self.poster(self.coach, "recrutement_vu", demande.pk)
        self.assertEqual(self.popup(self.coach), "")

    def test_refus_du_president(self):
        demande = self.demander()
        self.poster(self.president, "recrutement_repondre", demande.pk, decision="refuser", motif="Budget")
        self.assertEqual(self.etat(demande), (S.REFUSEE_PRESIDENT, None))
        self.assertEqual(self.popup(self.libre), "")
        self.client.force_login(self.libre)
        self.assertNotContains(self.client.get(reverse("entraineur:recrutement")), "Budget")
        self.assertIn("Budget", self.popup(self.coach))
        self.assertIsNotNone(self.demander())                   # une nouvelle demande reste possible
        self.assertEqual(DemandeRecrutement.objects.count(), 2)

    def test_refus_du_candidat(self):
        demande = self.demander()
        self.poster(self.president, "recrutement_repondre", demande.pk, decision="accepter")
        self.poster(self.libre, "recrutement_repondre", demande.pk, decision="refuser")
        self.assertEqual(self.etat(demande), (S.REFUSEE_CANDIDAT, None))

    def test_seule_la_bonne_personne_peut_repondre(self):
        demande = self.demander()
        for intrus in (self.coach, self.libre, self.rival, self.autre_president):
            self.poster(intrus, "recrutement_repondre", demande.pk, decision="accepter")
            self.assertEqual(self.etat(demande), (S.ATTENTE_PRESIDENT, None))
        self.poster(self.president, "recrutement_repondre", demande.pk, decision="accepter")
        for intrus in (self.coach, self.president, self.rival):
            self.poster(intrus, "recrutement_repondre", demande.pk, decision="accepter")
            self.assertEqual(self.etat(demande), (S.ATTENTE_CANDIDAT, None))

    def test_deux_clubs_sur_le_meme_candidat(self):
        d1, d2 = self.demander(), self.demander(self.rival)
        self.poster(self.president, "recrutement_repondre", d1.pk, decision="accepter")
        self.poster(self.libre, "recrutement_repondre", d1.pk, decision="accepter")
        self.assertEqual(self.etat(d2), (S.ANNULEE, self.coach.pk))
        self.poster(self.autre_president, "recrutement_repondre", d2.pk, decision="accepter")
        self.assertEqual(self.etat(d2), (S.ANNULEE, self.coach.pk))
        self.assertIn("rejoint un autre staff", self.popup(self.rival))

    def test_double_demande_et_annulation(self):
        demande = self.demander()
        self.demander()
        self.assertEqual(DemandeRecrutement.objects.count(), 1)
        self.poster(self.rival, "recrutement_annuler", demande.pk)
        self.assertEqual(self.etat(demande)[0], S.ATTENTE_PRESIDENT)
        self.poster(self.coach, "recrutement_annuler", demande.pk)
        self.assertEqual(self.etat(demande)[0], S.ANNULEE)

    def test_demandes_impossibles(self):
        sans_equipe = self.entraineur("seul", type="PRINCIPAL")
        for user in (sans_equipe, self.libre, self.president):
            self.poster(user, "recruter", self.libre.pk)
        self.poster(self.coach, "recruter", self.rival.pk)      # déjà en poste
        self.assertEqual(DemandeRecrutement.objects.count(), 0)

    def test_equipe_sans_president_admin_prevenu(self):
        Equipe.objects.filter(pk=self.club.pk).update(president=None)
        self.demander()
        admin = Utilisateur.objects.create_user(email="admin@rec.tn", password="Test2026!", role="ADMIN")
        self.assertIn("Demande de recrutement", self.popup(admin))

    def test_pages_et_autres_roles(self):
        self.demander()
        for user in (self.coach, self.president, self.libre):
            self.client.force_login(user)
            page = self.client.get(reverse("entraineur:recrutement"))
            self.assertEqual(page.status_code, 200)
            self.assertContains(page, "data-recrutement-url")
        joueur = Utilisateur.objects.create_user(email="j@rec.tn", password="Test2026!", role="JOUEUR")
        self.assertEqual(self.popup(joueur), "")
        self.assertNotContains(self.client.get(reverse("joueurs:liste")), "data-recrutement-url")
