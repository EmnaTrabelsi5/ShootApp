"""Tests du staff technique : bilan des assistants et accès du coach principal à leurs fiches."""
import json
from datetime import timedelta
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from competitionApp.models import Competition, Match
from equipeApp.models import Equipe

from utilisateurApp.models import Utilisateur

from . import staff_ia
from .ia_bilan import ErreurIA
from .models import AuditStaffIA, BilanIA, Entrainement, Entraineur
from .stats import calculer_evolution_entraineur, calculer_performance_entraineur, calculer_score_et_rang


class StaffDuCoachTests(TestCase):
    def setUp(self):
        self.club = Equipe.objects.create(nom="Club Test Staff")
        self.rival = Equipe.objects.create(nom="Rival Test Staff")
        self.principal = self.creer("principal", type="PRINCIPAL", equipe=self.club)
        self.autre = self.creer("autre", type="PRINCIPAL", equipe=self.rival)
        self.assistant = self.creer("assistant", type="ANALYSTE", staff_de=self.principal)
        self.libre = self.creer("libre", type="GARDIENS")
        Match.objects.create(
            competition=Competition.objects.create(
                nom="Coupe Test Staff", date_debut=timezone.localdate(), date_fin=timezone.localdate()),
            equipe_domicile=self.club, equipe_exterieur=self.rival,
            date_heure=timezone.now() - timedelta(days=3),
            score_domicile=2, score_exterieur=1, statut=Match.Statut.TERMINE,
        )

    def creer(self, nom, **champs):
        return Entraineur.objects.create_user(
            email=f"{nom}@test-staff.tn", password="Test2026!", prenom=nom, nom="Test", **champs)

    def test_assistant_partage_les_matchs_du_club(self):
        perf = calculer_performance_entraineur(self.assistant)
        self.assertEqual((perf["matchs_joues"], perf["victoires"]), (1, 1))
        self.assertEqual(calculer_evolution_entraineur(self.assistant)["domicile"]["victoires"], 1)
        # Le score reste individuel : sans séance, une victoire du club ne rapporte rien
        self.assertEqual(calculer_score_et_rang(perf)["score"], 0)

    def test_profil_libre_sans_match(self):
        self.assertEqual(calculer_performance_entraineur(self.libre)["matchs_joues"], 0)

    def test_principal_ouvre_la_fiche_de_son_assistant(self):
        self.client.force_login(self.principal)
        url = reverse("entraineur:detail", args=[self.assistant.pk])
        self.assertContains(self.client.get(reverse("entraineur:detail", args=[self.principal.pk])), url)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_autre_principal_refuse(self):
        self.client.force_login(self.autre)
        self.assertEqual(self.client.get(reverse("entraineur:detail", args=[self.assistant.pk])).status_code, 302)

    # ---------- Bouton retour ----------

    def test_bouton_retour(self):
        fiche = lambda coach: reverse("entraineur:detail", args=[coach.pk])
        self.client.force_login(self.principal)
        self.assertEqual(self.client.get(fiche(self.principal)).context["retour_url"], reverse("comptes:dashboard"))
        self.assertEqual(self.client.get(fiche(self.assistant)).context["retour_url"], fiche(self.principal) + "#mon-staff")
        admin = Utilisateur.objects.create_user(email="admin@test-staff.tn", password="Test2026!", role="ADMIN")
        self.client.force_login(admin)
        self.assertEqual(self.client.get(fiche(self.assistant)).context["retour_url"], reverse("entraineur:liste"))

    # ---------- Audit IA du staff ----------

    def reponse(self, **champs):
        return json.dumps({
            "resume": "S1 porte l'analyse.", "equilibre": ["Analyse couverte."], "vigilance": ["Pas de gardiens."],
            "responsabiliser": {"code": "S1", "raison": "S1 est régulier."}, "accompagner": {"code": ""},
            "recrutement": {"code": "C1", "raison": "C1 comble un manque."}, "actions": ["Voir C1."], **champs})

    def auditer(self, reponse):
        with mock.patch.object(staff_ia, "appeler_gemini", side_effect=[reponse]) as appel:
            page = self.client.post(reverse("entraineur:auditer_staff", args=[self.principal.pk]), follow=True)
        return page, appel

    def test_audit_ia_sans_nom_envoye(self):
        Entraineur.objects.exclude(pk__in=[self.principal.pk, self.autre.pk, self.assistant.pk, self.libre.pk]).delete()
        self.client.force_login(self.principal)
        seances = Entrainement.objects.count()
        page, appel = self.auditer(self.reponse())
        audit = self.principal.audits_staff.get()
        self.assertEqual(audit.source, "gemini")
        self.assertEqual(audit.contenu["resume"], "assistant Test porte l'analyse.")
        self.assertEqual(audit.contenu["recrutement"]["pk"], self.libre.pk)
        self.assertContains(page, "Recrutement prioritaire")
        prompt = appel.call_args[0][0]
        for prive in ("assistant", "libre Test", "@test-staff.tn", "Club Test Staff"):
            self.assertNotIn(prive, prompt)
        self.assertEqual(Entrainement.objects.count(), seances)

    def test_reponse_incorrecte_donne_un_audit_de_secours(self):
        for mauvaise in ("pas du json", self.reponse(resume="S99 est parfait."), self.reponse(actions=[]),
                         self.reponse(recrutement={"code": "S1", "raison": "x"}),
                         self.reponse(accompagner={"code": "S1", "raison": "x"}), ErreurIA("quota")):
            with self.subTest(mauvaise=str(mauvaise)[:30]):
                with mock.patch.object(staff_ia, "appeler_gemini", side_effect=[mauvaise]):
                    audit, source, erreur = staff_ia.generer_audit(self.principal)
                self.assertEqual(source, "secours")
                self.assertTrue(erreur and audit["resume"] and audit["actions"])

    def test_audit_reserve_au_principal_et_a_la_direction(self):
        url = reverse("entraineur:auditer_staff", args=[self.principal.pk])
        for intrus in (self.autre, self.assistant):
            self.client.force_login(intrus)
            with mock.patch.object(staff_ia, "appeler_gemini") as appel:
                self.client.post(url)
            appel.assert_not_called()
        self.assertEqual(AuditStaffIA.objects.count(), 0)
        self.client.force_login(self.principal)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_double_clic_et_staff_modifie(self):
        self.client.force_login(self.principal)
        self.auditer(ErreurIA("quota"))
        page, appel = self.auditer(self.reponse())
        appel.assert_not_called()
        self.assertFalse(page.context["audit_staff"].staff_modifie)
        self.libre.staff_de = self.principal
        self.libre.save()
        page = self.client.get(reverse("entraineur:detail", args=[self.principal.pk]))
        self.assertTrue(page.context["audit_staff"].staff_modifie)

    # ---------- Collègues : consultation seule ----------

    def test_assistant_consulte_un_collegue_sans_agir(self):
        collegue = self.creer("collegue", type="GARDIENS", staff_de=self.principal, telephone="+216 20 000 111")
        BilanIA.objects.create(entraineur=collegue, contenu={"resume": "Rapport du collègue."})
        fiche = reverse("entraineur:detail", args=[collegue.pk])
        self.client.force_login(self.assistant)
        self.assertContains(self.client.get(reverse("entraineur:detail", args=[self.assistant.pk])), fiche)

        page = self.client.get(fiche)
        self.assertContains(page, "Rapport du collègue.")
        self.assertContains(page, "Consultation seule")
        self.assertNotContains(page, "+216 20 000 111")
        actions = [reverse(f"entraineur:{nom}", args=[collegue.pk]) for nom in
                   ("generer_bilan_ia", "editer", "supprimer", "retirer_du_staff", "recruter", "affecter_equipe")]
        for url in actions:
            self.assertNotContains(page, url)
            with mock.patch("entraineurApp.ia_bilan.appeler_gemini") as appel:   # même en forçant l'adresse
                self.client.post(url, {"prenom": "Pirate"})
            appel.assert_not_called()
        collegue.refresh_from_db()
        self.assertEqual((collegue.prenom, collegue.staff_de_id), ("collegue", self.principal.pk))
        self.assertEqual(collegue.bilans_ia.count(), 1)

    def test_staff_d_un_autre_club_reste_invisible(self):
        etranger = self.creer("etranger", type="ADJOINT", staff_de=self.autre)
        self.client.force_login(self.assistant)
        for coach in (etranger, self.autre, self.principal):
            self.assertEqual(self.client.get(reverse("entraineur:detail", args=[coach.pk])).status_code, 302)

    def test_principal_et_soi_meme_peuvent_generer_un_bilan(self):
        for user in (self.principal, self.assistant):
            BilanIA.objects.all().delete()
            self.client.force_login(user)
            with mock.patch("entraineurApp.ia_bilan.appeler_gemini", side_effect=ErreurIA("quota")):
                self.client.post(reverse("entraineur:generer_bilan_ia", args=[self.assistant.pk]))
            self.assertEqual(self.assistant.bilans_ia.count(), 1)
