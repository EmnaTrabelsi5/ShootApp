"""Tests du suivi des joueurs ciblés (US 6.8)."""
from django.test import TestCase
from django.urls import reverse

from equipeApp.models import Equipe
from joueurApp.models import Joueur
from utilisateurApp.models import Utilisateur

from .models import SuiviJoueur

S = SuiviJoueur.Statut


class SuiviTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.scout, cls.coach, cls.compte_joueur = (
            Utilisateur.objects.create_user(email=f"{r.lower()}@suivi.tn", password="Suivi12345!", nom=r, prenom="T", role=r)
            for r in ("SCOUT", "ENTRAINEUR", "JOUEUR"))
        cls.equipe = Equipe.objects.create(nom="Club suivi", ville="Tunis")
        cls.joueur = Joueur.objects.create(nom="Cible", prenom="Ali", email="cible@suivi.tn", poste="ATT", equipe=cls.equipe)
        cls.page = reverse("scoutApp:suivi")
        cls.enregistrer = reverse("scoutApp:suivi-enregistrer")

    def poster(self, statut, note="", joueur=None):
        return self.client.post(self.enregistrer, {"joueur": joueur or self.joueur.pk, "statut": statut, "note": note})

    def test_parcours_dans_les_cinq_statuts(self):
        self.assertEqual([label for _, label in S.choices], ["À observer", "Présélectionné", "Recommandé", "Recruté", "Rejeté"])
        self.client.force_login(self.scout)
        for statut in S.values:
            self.assertRedirects(self.poster(statut, "vu en match"), f"{self.page}#suivi-{self.joueur.pk}",
                                 fetch_redirect_response=False)
            suivi = SuiviJoueur.objects.get()   # toujours une seule ligne par joueur
            self.assertEqual((suivi.statut, suivi.note, suivi.auteur), (statut, "vu en match", self.scout))
            colonnes = {c["code"]: len(c["suivis"]) for c in self.client.get(self.page).context["colonnes"]}
            self.assertEqual(colonnes, {s: int(s == statut) for s in S.values})
        self.joueur.refresh_from_db()
        self.assertEqual(self.joueur.equipe, self.equipe)

    def test_valeurs_invalides_refusees(self):
        self.client.force_login(self.scout)
        for statut, joueur in (("INCONNU", None), (S.A_OBSERVER, 999999), (S.A_OBSERVER, "abc")):
            self.assertEqual(self.poster(statut, joueur=joueur).status_code, 400)
        self.assertFalse(SuiviJoueur.objects.exists())
        for joueur in ("abc", "999999"):
            self.assertEqual(self.client.get(self.page, {"joueur": joueur}).status_code, 404)

    def test_droits(self):
        suivi = SuiviJoueur.objects.create(joueur=self.joueur)
        retirer = reverse("scoutApp:suivi-retirer", args=[suivi.pk])
        self.assertEqual(self.client.get(self.page).status_code, 302)
        self.client.force_login(self.coach)   # lecture seule
        reponse = self.client.get(self.page)
        self.assertContains(reponse, "Ali Cible")
        self.assertNotContains(reponse, self.enregistrer)
        self.poster(S.REJETE)
        self.client.post(retirer)
        self.client.force_login(self.compte_joueur)
        self.assertNotEqual(self.client.get(self.page).status_code, 200)
        suivi.refresh_from_db()
        self.assertEqual(suivi.statut, S.A_OBSERVER)

    def test_retirer_en_post_seulement(self):
        suivi = SuiviJoueur.objects.create(joueur=self.joueur)
        retirer = reverse("scoutApp:suivi-retirer", args=[suivi.pk])
        self.client.force_login(self.scout)
        self.assertEqual(self.client.get(retirer).status_code, 405)
        self.assertEqual(self.client.get(self.enregistrer).status_code, 405)
        self.assertRedirects(self.client.post(retirer), self.page)
        self.assertFalse(SuiviJoueur.objects.exists())
        self.assertTrue(Joueur.objects.filter(pk=self.joueur.pk).exists())

    def test_note_echappee_et_formulaire_prerempli(self):
        SuiviJoueur.objects.create(joueur=self.joueur, statut=S.RECOMMANDE, note='"><script>x</script>')
        self.client.force_login(self.scout)
        reponse = self.client.get(self.page, {"joueur": self.joueur.pk})
        self.assertNotContains(reponse, "<script>x")
        self.assertContains(reponse, "Modifier le suivi")
        self.assertEqual(reponse.context["form"].initial["statut"], S.RECOMMANDE)

    def test_joueur_desactive_reste_modifiable(self):
        SuiviJoueur.objects.create(joueur=self.joueur)
        Joueur.objects.filter(pk=self.joueur.pk).update(is_active=False)
        self.client.force_login(self.scout)
        self.assertEqual(self.poster(S.REJETE).status_code, 302)

    def test_bouton_sur_le_plan_de_recrutement(self):
        autre = Equipe.objects.create(nom="Autre club", ville="Sfax")
        page = reverse("scoutApp:recrutement") + f"?equipe_id={autre.pk}&poste=ATT"
        self.client.force_login(self.scout)
        self.assertContains(self.client.get(page), f"{self.page}?joueur={self.joueur.pk}")
        SuiviJoueur.objects.create(joueur=self.joueur, statut=S.PRESELECTIONNE)
        self.assertContains(self.client.get(page), "Suivi : Présélectionné")
