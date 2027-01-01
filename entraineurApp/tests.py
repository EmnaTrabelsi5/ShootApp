from datetime import date, timedelta
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from equipeApp.models import Equipe
from utilisateurApp.models import Utilisateur
from .forms import EntraineurForm
from .models import Entraineur


class EntraineurTests(TestCase):
    def setUp(self):
        # Admin pour tester les vues protégées
        self.admin_user = Utilisateur.objects.create_superuser(
            email="admin@shootapp.tn",
            password="AdminPassword123!",
            nom="Admin",
            prenom="Super",
        )

        # Utilisateur classique non-admin
        self.joueur_user = Utilisateur.objects.create_user(
            email="joueur@shootapp.tn",
            password="PlayerPassword123!",
            nom="Joueur",
            prenom="Simple",
            role=Utilisateur.Role.JOUEUR,
        )

        # Président du club
        self.president_user = Utilisateur.objects.create_user(
            email="president@shootapp.tn",
            password="PresidentPassword123!",
            nom="Ben Salah",
            prenom="Hédi",
            role=Utilisateur.Role.PRESIDENT,
        )

        # Équipes pour tester les affectations
        self.equipe1 = Equipe.objects.create(nom="Espérance Sportive", ville="Tunis")
        self.equipe2 = Equipe.objects.create(nom="Club Africain", ville="Tunis")

        # Entraîneur existant
        self.coach = Entraineur.objects.create(
            email="coach1@shootapp.tn",
            nom="Boumnijel",
            prenom="Ali",
            date_naissance=date(1975, 4, 13),
            type=Entraineur.TypeEntraineur.GARDIENS,
            fonction=Entraineur.Fonction.PREPARATEUR,
            specialite=Entraineur.Specialite.GARDIENS,
            equipe=self.equipe1,
        )
        self.coach.set_password("CoachPassword123!")
        self.coach.save()

    def test_modele_entraineur(self):
        """Vérifie l'assignation automatique du rôle et les propriétés."""
        self.assertEqual(self.coach.role, Utilisateur.Role.ENTRAINEUR)
        self.assertEqual(self.coach.initiales, "AB")
        self.assertGreaterEqual(self.coach.age, 45)
        self.assertEqual(self.coach.equipe, self.equipe1)

    def test_permission_admin_requise(self):
        """Vérifie que les vues sont interdites aux joueurs et accessibles aux admins."""
        url = reverse("entraineur:liste")

        # Anonyme -> redirection connexion
        r = self.client.get(url)
        self.assertEqual(r.status_code, 302)

        # Connecté en joueur -> refusé / redirigé
        self.client.force_login(self.joueur_user)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 302)

        # Connecté en admin -> succès 200
        self.client.force_login(self.admin_user)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Boumnijel")

    def test_acces_president_dashboard_et_entraineurs(self):
        """Le président a accès au dashboard et à la gestion complète des entraîneurs."""
        self.client.force_login(self.president_user)

        # Dashboard accessible sans 403
        r_dash = self.client.get(reverse("comptes:dashboard"))
        self.assertEqual(r_dash.status_code, 200)

        # Liste des entraîneurs
        r_liste = self.client.get(reverse("entraineur:liste"))
        self.assertEqual(r_liste.status_code, 200)
        self.assertTrue(r_liste.context["peut_gerer"])

        # Page de création
        r_creer = self.client.get(reverse("entraineur:creer"))
        self.assertEqual(r_creer.status_code, 200)

    def test_acces_entraineur_consultation(self):
        """Un entraîneur peut voir ses collègues mais pas créer ni supprimer."""
        self.client.force_login(self.coach)

        # Liste complète réservée à la direction : l'entraîneur est renvoyé vers sa fiche
        r_liste = self.client.get(reverse("entraineur:liste"))
        self.assertRedirects(r_liste, reverse("entraineur:detail", args=[self.coach.pk]))

        # Fiche accessible
        r_detail = self.client.get(reverse("entraineur:detail", args=[self.coach.pk]))
        self.assertEqual(r_detail.status_code, 200)

        # Tentative de création -> bloqué et redirigé
        r_creer = self.client.get(reverse("entraineur:creer"))
        self.assertEqual(r_creer.status_code, 302)

    def test_recherche_et_filtres(self):
        """Vérifie la recherche multi-critères."""
        self.client.force_login(self.admin_user)
        url = reverse("entraineur:liste")

        # Recherche par nom
        r = self.client.get(url, {"q": "Boumnijel"})
        self.assertEqual(len(r.context["entraineurs"]), 1)

        # Recherche sans résultat
        r = self.client.get(url, {"q": "Inconnu"})
        self.assertEqual(len(r.context["entraineurs"]), 0)

    def test_controle_age_minimum_18_ans(self):
        """Rejet si l'entraîneur a moins de 18 ans."""
        today = timezone.localdate()
        date_mineur = today - timedelta(days=365 * 16)  # 16 ans

        form_data = {
            "prenom": "Jeune",
            "nom": "Coach",
            "email": "jeune@shootapp.tn",
            "date_naissance": date_mineur.isoformat(),
            "type": Entraineur.TypeEntraineur.ADJOINT,
            "fonction": Entraineur.Fonction.ADJOINT,
            "specialite": Entraineur.Specialite.TACTIQUE,
            "password1": "SecurePass123!",
            "password2": "SecurePass123!",
        }
        form = EntraineurForm(data=form_data)
        self.assertFalse(form.is_valid())
        self.assertIn("date_naissance", form.errors)
        self.assertIn("18 ans", form.errors["date_naissance"][0])

    def test_filtre_intelligent_equipe(self):
        """Seules les équipes libres ou la sienne en édition sont sélectionnables."""
        # En création : equipe1 a déjà un coach, seule equipe2 est disponible
        form_creation = EntraineurForm()
        qs_creation = form_creation.fields["equipe"].queryset
        self.assertIn(self.equipe2, qs_creation)
        self.assertNotIn(self.equipe1, qs_creation)

        # En édition pour coach1 : equipe1 (son équipe) et equipe2 (libre) sont présentes
        form_edition = EntraineurForm(instance=self.coach)
        qs_edition = form_edition.fields["equipe"].queryset
        self.assertIn(self.equipe1, qs_edition)
        self.assertIn(self.equipe2, qs_edition)

    def test_creation_entraineur(self):
        """Création complète d'un entraîneur avec mot de passe haché."""
        self.client.force_login(self.admin_user)
        url = reverse("entraineur:creer")

        donnees = {
            "prenom": "Faouzi",
            "nom": "Benzarti",
            "email": "faouzi@shootapp.tn",
            "date_naissance": "1950-01-03",
            "type": Entraineur.TypeEntraineur.PRINCIPAL,
            "fonction": Entraineur.Fonction.PRINCIPAL,
            "specialite": Entraineur.Specialite.TACTIQUE,
            "equipe": self.equipe2.pk,
            "password1": "Benzarti1234!",
            "password2": "Benzarti1234!",
        }
        r = self.client.post(url, donnees)
        self.assertEqual(r.status_code, 302)

        nouveau = Entraineur.objects.get(email="faouzi@shootapp.tn")
        self.assertEqual(nouveau.role, Utilisateur.Role.ENTRAINEUR)
        self.assertTrue(nouveau.check_password("Benzarti1234!"))
        self.assertEqual(nouveau.equipe, self.equipe2)

    def test_edition_entraineur(self):
        """Modification d'un profil entraîneur existant."""
        self.client.force_login(self.admin_user)
        url = reverse("entraineur:editer", args=[self.coach.pk])

        donnees = {
            "prenom": "Ali",
            "nom": "Boumnijel (Mis à jour)",
            "email": "coach1@shootapp.tn",
            "date_naissance": "1975-04-13",
            "type": Entraineur.TypeEntraineur.GARDIENS,
            "fonction": Entraineur.Fonction.RESPONSABLE_TECHNIQUE,
            "specialite": Entraineur.Specialite.GARDIENS,
            "equipe": "",  # Libérer l'équipe
        }
        r = self.client.post(url, donnees)
        self.assertEqual(r.status_code, 302)

        self.coach.refresh_from_db()
        self.assertEqual(self.coach.nom, "Boumnijel (Mis à jour)")
        self.assertIsNone(self.coach.equipe)

    def test_securite_auto_suppression_interdite(self):
        """Un administrateur entraîneur ne peut pas supprimer son propre compte."""
        admin_coach = Entraineur.objects.create(
            email="admin_coach@shootapp.tn",
            nom="Admin",
            prenom="Coach",
            is_superuser=True,
            is_staff=True,
        )
        admin_coach.set_password("AdminPass123!")
        admin_coach.save()

        self.client.force_login(admin_coach)
        url = reverse("entraineur:supprimer", args=[admin_coach.pk])
        r = self.client.post(url)
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Entraineur.objects.filter(pk=admin_coach.pk).exists())

    def test_suppression_entraineur(self):
        """Suppression effective d'un profil tiers."""
        self.client.force_login(self.admin_user)
        url = reverse("entraineur:supprimer", args=[self.coach.pk])

        r = self.client.post(url)
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Entraineur.objects.filter(pk=self.coach.pk).exists())


class ScoreEtRangTests(TestCase):
    def setUp(self):
        self.equipe = Equipe.objects.create(nom="OCK", ville="Kerkennah")
        self.adversaire = Equipe.objects.create(nom="CSS", ville="Sfax")
        self.admin_user = Utilisateur.objects.create_superuser(
            email="admin-score@shootapp.tn",
            password="AdminPassword123!",
            nom="Admin",
            prenom="Super",
        )
        self.coach_equipe = Entraineur.objects.create(
            email="coach-equipe@shootapp.tn",
            nom="Farhat",
            prenom="Mounir",
            type=Entraineur.TypeEntraineur.PRINCIPAL,
            equipe=self.equipe,
        )
        self.coach_staff = Entraineur.objects.create(
            email="coach-staff@shootapp.tn",
            nom="Jlassi",
            prenom="Sami",
            type=Entraineur.TypeEntraineur.ADJOINT,
            equipe=None,
        )

    def test_score_nouveau_sans_donnees(self):
        from .stats import calculer_performance_entraineur, calculer_score_et_rang

        res_eq = calculer_score_et_rang(calculer_performance_entraineur(self.coach_equipe))
        self.assertEqual(res_eq["score"], 0)
        self.assertEqual(res_eq["rang"], "Nouveau")

        res_st = calculer_score_et_rang(calculer_performance_entraineur(self.coach_staff))
        self.assertEqual(res_st["score"], 0)
        self.assertEqual(res_st["rang"], "Staff · Nouveau")

    def test_score_elite_et_staff(self):
        from datetime import time
        from competitionApp.models import Competition, Match
        from .models import Entrainement
        from .stats import calculer_performance_entraineur, calculer_score_et_rang

        comp = Competition.objects.create(
            nom="Championnat",
            type="championnat",
            date_debut=date.today() - timedelta(days=30),
            date_fin=date.today() + timedelta(days=60),
        )
        now = timezone.now()
        # 2 victoires sur 2 => 100 %
        for d in (5, 2):
            Match.objects.create(
                competition=comp,
                equipe_domicile=self.equipe,
                equipe_exterieur=self.adversaire,
                date_heure=now - timedelta(days=d),
                score_domicile=2,
                score_exterieur=0,
                statut=Match.Statut.TERMINE,
            )

        # 5 séances pour coach_equipe => score = 60 + 20 = 80 (Tacticien Élite)
        for i in range(5):
            Entrainement.objects.create(
                entraineur=self.coach_equipe,
                titre=f"Séance {i}",
                date=date.today() + timedelta(days=i + 1),
                heure_debut=time(10, 0),
                heure_fin=time(11, 30),
                type=Entrainement.Type.ATTAQUE,
                statut=Entrainement.Statut.PLANIFIE,
            )

        eval_eq = calculer_score_et_rang(calculer_performance_entraineur(self.coach_equipe))
        self.assertEqual(eval_eq["score"], 80)
        self.assertEqual(eval_eq["rang"], "Tacticien Élite")

        # 4 séances pour coach_staff sans équipe => 4 * 12.5 = 50 (Confirmé)
        for i in range(4):
            Entrainement.objects.create(
                entraineur=self.coach_staff,
                titre=f"Atelier {i}",
                date=date.today() + timedelta(days=i + 1),
                heure_debut=time(14, 0),
                heure_fin=time(15, 0),
                type=Entrainement.Type.PHYSIQUE,
                statut=Entrainement.Statut.PLANIFIE,
            )

        eval_st = calculer_score_et_rang(calculer_performance_entraineur(self.coach_staff))
        self.assertEqual(eval_st["score"], 50)
        self.assertEqual(eval_st["rang"], "Confirmé")

        # Vérifier affichage dans liste et détail
        self.client.force_login(self.admin_user)
        r_liste = self.client.get(reverse("entraineur:liste"))
        self.assertEqual(r_liste.status_code, 200)
        self.assertContains(r_liste, "Tacticien Élite")
        self.assertContains(r_liste, "80")

        r_detail = self.client.get(reverse("entraineur:detail", args=[self.coach_equipe.pk]))
        self.assertEqual(r_detail.status_code, 200)
        self.assertContains(r_detail, "Tacticien Élite")


class CompositionsV2Tests(TestCase):
    def setUp(self):
        import json
        from equipeApp.models import Equipe
        from joueurApp.models import Joueur

        self.eq1 = Equipe.objects.create(nom="Club A", ville="Tunis")
        self.eq2 = Equipe.objects.create(nom="Club B", ville="Sfax")

        self.coach1 = Entraineur.objects.create_user(
            email="coach_a@yalla.tn",
            password="pass",
            nom="Ben",
            prenom="Sami",
            type=Entraineur.TypeEntraineur.PRINCIPAL,
            equipe=self.eq1,
        )
        self.coach2 = Entraineur.objects.create_user(
            email="coach_b@yalla.tn",
            password="pass",
            nom="Khelil",
            prenom="Mehdi",
            type=Entraineur.TypeEntraineur.PRINCIPAL,
            equipe=self.eq2,
        )
        self.joueurs = []
        for i in range(1, 14):
            poste = Joueur.Poste.GARDIEN if i == 1 else Joueur.Poste.MILIEU
            self.joueurs.append(
                Joueur.objects.create_user(
                    email=f"j{i}@yalla.tn",
                    password="pass",
                    nom=f"Joueur{i}",
                    prenom="Test",
                    poste=poste,
                    numero_maillot=i,
                    equipe=self.eq1,
                )
            )
        self.json = json

    def test_sauvegarde_brouillon_et_validation_serveur(self):
        from .formations import get_formation_slots
        from .models import Composition, CompositionSlot

        self.client.force_login(self.coach1)
        url_save = reverse("entraineur:composition_sauvegarder_nouveau")

        # 1) Brouillon incomplet autorisé
        resp_draft = self.client.post(
            url_save,
            data=self.json.dumps({
                "nom": "Compo Test",
                "dispositif": "4-3-3",
                "statut": "BROUILLON",
                "slots": [
                    {"poste_code": "GB", "joueur_id": self.joueurs[0].pk, "est_titulaire": True, "role": ""}
                ],
            }),
            content_type="application/json",
        )
        self.assertEqual(resp_draft.status_code, 200)
        compo_id = resp_draft.json()["id"]

        # 2) Validation refusée si incomplète ou sans capitaine
        resp_bad = self.client.post(
            reverse("entraineur:composition_sauvegarder", kwargs={"pk": compo_id}),
            data=self.json.dumps({
                "nom": "Compo Test",
                "dispositif": "4-3-3",
                "statut": "VALIDEE",
                "slots": [
                    {"poste_code": "GB", "joueur_id": self.joueurs[0].pk, "est_titulaire": True, "role": ""}
                ],
            }),
            content_type="application/json",
        )
        self.assertEqual(resp_bad.status_code, 400)
        self.assertFalse(resp_bad.json()["ok"])

        # 3) Validation réussie avec 11 titulaires + GB + Capitaine + 2 banc
        slots_def = get_formation_slots("4-3-3")
        slots_payload = [
            {
                "poste_code": slots_def[idx]["poste_code"],
                "joueur_id": self.joueurs[idx].pk,
                "est_titulaire": True,
                "role": "CAPITAINE" if idx == 0 else "",
            }
            for idx in range(11)
        ]
        slots_payload.append({
            "poste_code": "BANC_1",
            "joueur_id": self.joueurs[11].pk,
            "est_titulaire": False,
            "ordre_banc": 1,
            "role": "",
        })
        resp_ok = self.client.post(
            reverse("entraineur:composition_sauvegarder", kwargs={"pk": compo_id}),
            data=self.json.dumps({
                "nom": "Compo Finale",
                "dispositif": "4-3-3",
                "statut": "VALIDEE",
                "consignes": "Bloc haut",
                "slots": slots_payload,
            }),
            content_type="application/json",
        )
        self.assertEqual(resp_ok.status_code, 200)
        self.assertEqual(Composition.objects.get(pk=compo_id).statut, Composition.Statut.VALIDEE)
        self.assertEqual(CompositionSlot.objects.filter(composition_id=compo_id).count(), 12)

    def test_permissions_autre_equipe_et_suppression_douce(self):
        from .models import Composition

        compo = Composition.objects.create(nom="Secrète", equipe=self.eq1, dispositif="4-4-2")
        self.client.force_login(self.coach2)
        self.assertEqual(self.client.get(reverse("entraineur:composition_editer", kwargs={"pk": compo.pk})).status_code, 403)
        self.assertEqual(
            self.client.post(
                reverse("entraineur:composition_supprimer", kwargs={"pk": compo.pk}),
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            ).status_code,
            403,
        )

        # Suppression douce + restauration par coach1
        self.client.force_login(self.coach1)
        r_del = self.client.post(
            reverse("entraineur:composition_supprimer", kwargs={"pk": compo.pk}),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(r_del.status_code, 200)
        compo.refresh_from_db()
        self.assertIsNotNone(compo.deleted_at)

        r_res = self.client.post(reverse("entraineur:composition_restaurer", kwargs={"pk": compo.pk}))
        self.assertEqual(r_res.status_code, 200)
        compo.refresh_from_db()
        self.assertIsNone(compo.deleted_at)


class EvolutionEtSuggestionsTests(TestCase):
    """US 4.5 (évolution mensuelle, Domicile / Extérieur) et US 4.6 (recommandations staff)."""

    def setUp(self):
        from competitionApp.models import Competition

        self.equipe = Equipe.objects.create(nom="OCK Evo", ville="Kerkennah")
        self.adversaire = Equipe.objects.create(nom="CSS Evo", ville="Sfax")
        self.comp = Competition.objects.create(
            nom="Ligue Evo", type="championnat",
            date_debut=date(2026, 8, 1), date_fin=date(2027, 6, 30),
        )
        self.coach = Entraineur.objects.create(
            email="coach-evo@shootapp.tn", nom="Farhat", prenom="Mounir",
            type=Entraineur.TypeEntraineur.PRINCIPAL, equipe=self.equipe,
        )
        # On retire le vivier de profils de démonstration (migration 0006) pour des tests déterministes
        Entraineur.objects.filter(email__endswith="@staff.yalla.tn").delete()

    def _match(self, annee, mois, jour, domicile, bp, bc):
        from datetime import datetime
        from competitionApp.models import Match

        dom, ext = (self.equipe, self.adversaire) if domicile else (self.adversaire, self.equipe)
        s_dom, s_ext = (bp, bc) if domicile else (bc, bp)
        return Match.objects.create(
            competition=self.comp, equipe_domicile=dom, equipe_exterieur=ext,
            date_heure=timezone.make_aware(datetime(annee, mois, jour, 18, 0)),
            score_domicile=s_dom, score_exterieur=s_ext, statut=Match.Statut.TERMINE,
        )

    def _seance(self, coach, jour, statut=None):
        from datetime import time
        from .models import Entrainement

        return Entrainement.objects.create(
            entraineur=coach, titre="Séance", date=jour,
            heure_debut=time(10, 0), heure_fin=time(11, 30),
            type=Entrainement.Type.DEFENSE,
            statut=statut or Entrainement.Statut.PLANIFIE,
        )

    # ---------------- US 4.5 ----------------
    def test_evolution_domicile_exterieur_et_mensuel(self):
        from .models import Entrainement
        from .stats import calculer_evolution_entraineur

        self._match(2026, 10, 5, True, 2, 0)    # Oct : victoire à domicile
        self._match(2026, 10, 19, False, 0, 1)  # Oct : défaite à l'extérieur
        self._match(2026, 11, 2, True, 1, 1)    # Nov : nul à domicile
        self._match(2026, 11, 16, False, 3, 1)  # Nov : victoire à l'extérieur
        self._seance(self.coach, date(2026, 11, 10))
        self._seance(self.coach, date(2026, 11, 24), Entrainement.Statut.TERMINE)
        self._seance(self.coach, date(2026, 11, 26), Entrainement.Statut.ANNULE)  # ignorée

        evo = calculer_evolution_entraineur(self.coach)

        dom, ext = evo["domicile"], evo["exterieur"]
        self.assertEqual((dom["matchs"], dom["victoires"], dom["nuls"], dom["defaites"]), (2, 1, 1, 0))
        self.assertEqual((dom["buts_pour"], dom["buts_contre"]), (3, 1))
        self.assertEqual(dom["taux_victoire"], 50.0)
        self.assertEqual((ext["matchs"], ext["victoires"], ext["nuls"], ext["defaites"]), (2, 1, 0, 1))
        self.assertEqual((ext["buts_pour"], ext["buts_contre"]), (3, 2))
        self.assertEqual(ext["diff_buts_str"], "+1")

        self.assertEqual([m["mois"] for m in evo["mois"]], ["Oct", "Nov"])
        octobre, novembre = evo["mois"]
        self.assertEqual((octobre["matchs"], octobre["victoires"], octobre["seances"]), (2, 1, 0))
        self.assertEqual(octobre["taux_victoire"], 50.0)
        self.assertEqual(octobre["score"], 30)   # 0,6 × (0,7×50 + 0,3×50)
        self.assertEqual((novembre["matchs"], novembre["victoires"], novembre["seances"]), (2, 1, 2))
        self.assertEqual(novembre["score"], 41)  # 0,6 × 55 + 0,4 × 20
        self.assertEqual(evo["tendance"], 11)
        self.assertTrue(evo["courbe"]["points_score"])

    def test_evolution_limitee_aux_6_derniers_mois_actifs(self):
        from .stats import calculer_evolution_entraineur

        for mois in (3, 4, 5, 6, 7, 8, 9, 10):
            self._match(2026, mois, 10, True, 1, 0)
        evo = calculer_evolution_entraineur(self.coach)
        self.assertEqual(len(evo["mois"]), 6)
        self.assertEqual(evo["mois"][0]["mois"], "Mai")
        self.assertEqual(evo["mois"][-1]["label"], "Oct 2026")

    def test_evolution_sans_donnees(self):
        from .stats import calculer_evolution_entraineur

        evo = calculer_evolution_entraineur(self.coach)
        self.assertFalse(evo["a_des_donnees"])
        self.assertEqual(evo["mois"], [])
        self.assertEqual(evo["domicile"]["matchs"], 0)

    def test_detail_affiche_courbe_et_export_pdf(self):
        admin = Utilisateur.objects.create_superuser(
            email="admin-evo@shootapp.tn", password="AdminPassword123!", nom="Admin", prenom="Evo",
        )
        self._match(2026, 10, 5, True, 2, 0)
        self.client.force_login(admin)
        r = self.client.get(reverse("entraineur:detail", args=[self.coach.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertIn("evolution", r.context)
        self.assertContains(r, "Exporter le bilan PDF")
        self.assertContains(r, "Domicile")
        self.assertContains(r, "Extérieur")
        self.assertContains(r, 'class="evo-svg"', count=2)  # courbe affichée + courbe du bilan PDF

    # ---------------- US 4.6 ----------------
    def _titres(self, suggestions):
        return [s["titre"] for s in suggestions]

    def test_suggestions_staff_manquant(self):
        from .stats import calculer_performance_entraineur, generer_suggestions_coach

        sugg = generer_suggestions_coach(self.coach, calculer_performance_entraineur(self.coach))
        manquants = [s for s in sugg if s["titre"].startswith("Poste à pourvoir")]
        self.assertEqual(len(manquants), 4)  # adjoint, gardiens, préparateur physique, analyste
        self.assertTrue(all(s["niveau"] == "alerte" for s in manquants))
        for cle in ("niveau", "titre", "detail", "action_url", "action_label"):
            self.assertIn(cle, sugg[0])

        # Formulaire de création pré-rempli quand aucun profil libre n'existe
        gardiens = next(s for s in manquants if s["titre"].endswith("Entraîneur des Gardiens"))
        self.assertIn("type=GARDIENS", gardiens["action_url"])
        self.assertIn("specialite=GARDIENS", gardiens["action_url"])

        # Un entraîneur des gardiens libre (sans club) existe : il est proposé
        gardien = Entraineur.objects.create(
            email="gardien-libre@shootapp.tn", nom="Ben Ali", prenom="Aymen",
            type=Entraineur.TypeEntraineur.GARDIENS, equipe=None,
        )
        sugg = generer_suggestions_coach(self.coach, calculer_performance_entraineur(self.coach))
        poste = next(s for s in sugg if s["titre"] == "Profil suggéré : Entraîneur des Gardiens")
        self.assertEqual(poste["niveau"], "conseil")
        self.assertIn("Aymen Ben Ali", poste["detail"])
        self.assertEqual(poste["candidats"][0]["pk"], gardien.pk)
        self.assertEqual(poste["candidats"][0]["recruter_url"], reverse("entraineur:recruter", args=[gardien.pk]))

        # Une fois recruté dans le staff, la spécialité est couverte
        gardien.staff_de = self.coach
        gardien.save()
        titres = self._titres(generer_suggestions_coach(self.coach, calculer_performance_entraineur(self.coach)))
        self.assertNotIn("Profil suggéré : Entraîneur des Gardiens", titres)
        self.assertNotIn("Poste à pourvoir : Entraîneur des Gardiens", titres)

    def test_suggestions_alerte_forme(self):
        from .stats import generer_suggestions_coach

        perf = {
            "equipe": self.equipe, "matchs_joues": 5, "taux_victoire": 60.0, "points_par_match": 1.8,
            "seances_coach_planifiees": 3, "seances_coach_terminees": 0,
            "forme_recente": [{"issue": "D"}, {"issue": "V"}, {"issue": "D"}, {"issue": "V"}, {"issue": "V"}],
        }
        sugg = generer_suggestions_coach(self.coach, perf, adjoints_list=[])
        alerte = next(s for s in sugg if s["titre"].startswith("Forme en baisse"))
        self.assertEqual(alerte["niveau"], "alerte")
        self.assertIn("défensive", alerte["detail"])

        perf.update(taux_victoire=40.0, forme_recente=[{"issue": "V"}, {"issue": "D"}])
        self.assertIn("< 45 %", next(s for s in generer_suggestions_coach(self.coach, perf, [])
                                    if s["titre"].startswith("Forme en baisse"))["detail"])

        perf.update(taux_victoire=70.0, forme_recente=[{"issue": "V"}, {"issue": "D"}])
        self.assertFalse(any(t.startswith("Forme en baisse")
                             for t in self._titres(generer_suggestions_coach(self.coach, perf, []))))

    def test_suggestions_uniquement_staff_et_renforts(self):
        from .stats import calculer_performance_entraineur, generer_suggestions_coach

        # Staff complet : adjoint, gardiens, préparateur physique, analyste rattachés au coach
        for i, (type_, spec) in enumerate((
            ("ADJOINT", "TACTIQUE"), ("GARDIENS", "GARDIENS"),
            ("PREPARATEUR_PHYSIQUE", "PREPARATION_PHYSIQUE"), ("ANALYSTE", "ANALYSE_VIDEO"),
        )):
            Entraineur.objects.create(
                email=f"staff{i}@shootapp.tn", nom=f"Staff{i}", prenom="Membre",
                type=type_, specialite=spec, staff_de=self.coach,
            )
        sugg = generer_suggestions_coach(self.coach, calculer_performance_entraineur(self.coach))
        titres = self._titres(sugg)
        self.assertIn("Staff complet", titres)
        self.assertFalse(any(t.startswith(("Poste à pourvoir", "Profil suggéré")) for t in titres))
        # Plus aucune suggestion liée aux séances
        self.assertNotIn("Aucune séance planifiée", titres)
        self.assertNotIn("Équilibrer la charge du staff", titres)

        # Forme en baisse : un renfort libre (préparation mentale) est proposé
        mental = Entraineur.objects.create(
            email="mental@shootapp.tn", nom="Sassi", prenom="Hela",
            type=Entraineur.TypeEntraineur.PERFORMANCE, specialite=Entraineur.Specialite.PREPARATION_MENTALE,
        )
        perf = {"matchs_joues": 4, "taux_victoire": 25.0, "forme_recente": [{"issue": "D"}, {"issue": "D"}]}
        alerte = next(s for s in generer_suggestions_coach(self.coach, perf) if s["titre"] == "Forme en baisse : renforcer le staff")
        self.assertEqual(alerte["candidats"][0]["pk"], mental.pk)

    def test_pas_de_suggestions_pour_un_adjoint(self):
        from .stats import generer_suggestions_coach

        adjoint = Entraineur.objects.create(
            email="adj-sans-sugg@shootapp.tn", nom="Jlassi", prenom="Sami",
            type=Entraineur.TypeEntraineur.ADJOINT, staff_de=self.coach,
        )
        self.assertEqual(generer_suggestions_coach(adjoint, {}), [])

    def test_suggestions_dynamique_positive(self):
        from .stats import generer_suggestions_coach

        perf = {
            "equipe": self.equipe, "matchs_joues": 2, "taux_victoire": 100.0, "points_par_match": 3.0,
            "seances_coach_planifiees": 5, "seances_coach_terminees": 0,
            "forme_recente": [{"issue": "V"}, {"issue": "V"}],
        }
        sugg = generer_suggestions_coach(self.coach, perf, adjoints_list=[])
        positif = next(s for s in sugg if s["titre"] == "Dynamique Tacticien Élite")
        self.assertEqual(positif["niveau"], "positif")
        self.assertIn("80/100", positif["detail"])
        # Les alertes passent avant les points positifs
        self.assertEqual(sugg[0]["niveau"], "alerte")
        self.assertEqual(sugg[-1]["niveau"], "positif")

    def test_liste_affiche_recommandations(self):
        self.coach.set_password("CoachPassword123!")
        self.coach.save()
        self.client.force_login(self.coach)
        # Les recommandations de l'entraîneur sont sur son tableau de bord
        r = self.client.get(reverse("comptes:dashboard"))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context["suggestions"])
        self.assertContains(r, 'id="sugg-titre"')
        self.assertContains(r, "Poste à pourvoir")

    def test_direction_ne_voit_pas_les_suggestions(self):
        admin = Utilisateur.objects.create_superuser(
            email="admin-sugg@shootapp.tn", password="AdminPassword123!", nom="Admin", prenom="Sugg",
        )
        self.client.force_login(admin)
        r = self.client.get(reverse("entraineur:liste"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["suggestions"], [])
        self.assertNotContains(r, 'id="sugg-titre"')


class AffectationEquipeTests(TestCase):
    """L'Admin (et le Président) affecte un entraîneur à une équipe ; un entraîneur ne le peut pas."""

    def setUp(self):
        self.admin = Utilisateur.objects.create_superuser(
            email="admin-aff@shootapp.tn", password="AdminPassword123!", nom="Admin", prenom="Aff",
        )
        self.equipe = Equipe.objects.create(nom="OCK Aff", ville="Kerkennah")
        self.equipe2 = Equipe.objects.create(nom="ST Aff", ville="Tunis")
        self.titulaire = Entraineur.objects.create(
            email="titulaire@shootapp.tn", nom="Farhat", prenom="Mounir",
            type=Entraineur.TypeEntraineur.PRINCIPAL, equipe=self.equipe,
        )
        self.libre = Entraineur.objects.create(
            email="libre@shootapp.tn", nom="Jlassi", prenom="Sami",
            type=Entraineur.TypeEntraineur.PRINCIPAL, equipe=None,
        )
        self.url = reverse("entraineur:affecter_equipe", args=[self.libre.pk])

    def test_admin_affecte_une_equipe_libre(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("entraineur:detail", args=[self.libre.pk]))
        self.assertContains(r, "Affectation d'équipe")
        self.assertContains(r, "ST Aff (Tunis) — libre")
        self.assertContains(r, "OCK Aff (Kerkennah) — actuellement : Mounir Farhat")

        r = self.client.post(self.url, {"equipe": self.equipe2.pk})
        self.assertRedirects(r, reverse("entraineur:detail", args=[self.libre.pk]))
        self.libre.refresh_from_db()
        self.assertEqual(self.libre.equipe, self.equipe2)

    def test_admin_reaffecte_et_libere_ancien_entraineur(self):
        self.client.force_login(self.admin)
        self.client.post(self.url, {"equipe": self.equipe.pk})
        self.libre.refresh_from_db()
        self.titulaire.refresh_from_db()
        self.assertEqual(self.libre.equipe, self.equipe)
        self.assertIsNone(self.titulaire.equipe)

    def test_admin_retire_l_equipe(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("entraineur:affecter_equipe", args=[self.titulaire.pk]), {"equipe": ""})
        self.titulaire.refresh_from_db()
        self.assertIsNone(self.titulaire.equipe)

    def test_entraineur_ne_peut_pas_affecter(self):
        self.titulaire.set_password("CoachPassword123!")
        self.titulaire.save()
        self.client.force_login(self.titulaire)
        self.client.post(reverse("entraineur:affecter_equipe", args=[self.titulaire.pk]), {"equipe": self.equipe2.pk})
        self.titulaire.refresh_from_db()
        self.assertEqual(self.titulaire.equipe, self.equipe)
        # GET interdit (POST uniquement)
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_entraineur_ne_change_pas_son_equipe_via_le_formulaire(self):
        self.titulaire.set_password("CoachPassword123!")
        self.titulaire.save()
        self.client.force_login(self.titulaire)
        url = reverse("entraineur:editer", args=[self.titulaire.pk])
        r = self.client.get(url)
        self.assertNotIn("equipe", r.context["form"].fields)
        self.client.post(url, {
            "prenom": "Mounir", "nom": "Farhat", "email": "titulaire@shootapp.tn",
            "type": Entraineur.TypeEntraineur.PRINCIPAL, "equipe": self.equipe2.pk,
        })
        self.titulaire.refresh_from_db()
        self.assertEqual(self.titulaire.equipe, self.equipe)


class StaffRattacheEtRecrutementTests(TestCase):
    """Staff rattaché à un coach principal, vivier de profils libres et formulaire pré-rempli."""

    def setUp(self):
        self.equipe = Equipe.objects.create(nom="OCK Staff", ville="Kerkennah")
        self.equipe2 = Equipe.objects.create(nom="CA Staff", ville="Tunis")
        self.principal = Entraineur.objects.create(
            email="principal-staff@shootapp.tn", nom="Farhat", prenom="Mounir",
            type=Entraineur.TypeEntraineur.PRINCIPAL, equipe=self.equipe,
        )
        self.rival = Entraineur.objects.create(
            email="rival-staff@shootapp.tn", nom="Rival", prenom="Kamel",
            type=Entraineur.TypeEntraineur.PRINCIPAL, equipe=self.equipe2,
        )
        self.libre = Entraineur.objects.create(
            email="analyste-libre@shootapp.tn", nom="Chaabane", prenom="Lina",
            type=Entraineur.TypeEntraineur.ANALYSTE, specialite=Entraineur.Specialite.ANALYSE_VIDEO,
        )
        self.adjoint_rival = Entraineur.objects.create(
            email="adjoint-rival@shootapp.tn", nom="Saidi", prenom="Omar",
            type=Entraineur.TypeEntraineur.ADJOINT, staff_de=self.rival,
        )

    def test_migration_cree_un_vivier_de_profils_libres(self):
        vivier = Entraineur.objects.filter(email__endswith="@staff.yalla.tn")
        self.assertGreaterEqual(vivier.count(), 7)
        self.assertTrue(all(c.est_libre for c in vivier))
        self.assertTrue(vivier.filter(type=Entraineur.TypeEntraineur.GARDIENS).exists())

    def test_visibilite_staff_rattache(self):
        from .stats import adjoints_et_equipe_visibles

        visibles = adjoints_et_equipe_visibles(self.principal)
        self.assertIn(self.libre, visibles)               # vivier libre : visible pour recruter
        self.assertNotIn(self.adjoint_rival, visibles)    # staff d'un autre club : invisible
        self.assertIn(self.adjoint_rival, adjoints_et_equipe_visibles(self.rival))

    def test_principal_recrute_puis_retire_un_profil_libre(self):
        self.client.force_login(self.principal)
        r = self.client.post(reverse("entraineur:recruter", args=[self.libre.pk]),
                             {"next": reverse("comptes:dashboard")})
        self.assertRedirects(r, reverse("comptes:dashboard"), fetch_redirect_response=False)
        # La demande seule ne rattache personne : il faut l'accord du président puis du candidat
        self.libre.refresh_from_db()
        self.assertIsNone(self.libre.staff_de)
        admin = Utilisateur.objects.create_user(email="admin-staff@shootapp.tn", password="Test2026!", role="ADMIN")
        demande = self.principal.demandes_envoyees.get()
        for membre in (admin, self.libre):
            self.client.force_login(membre)
            self.client.post(reverse("entraineur:recrutement_repondre", args=[demande.pk]), {"decision": "accepter"})
        self.libre.refresh_from_db()
        self.assertEqual(self.libre.staff_de, self.principal)

        # Déjà rattaché : un autre coach ne peut plus le recruter
        self.client.force_login(self.rival)
        self.client.post(reverse("entraineur:recruter", args=[self.libre.pk]))
        self.libre.refresh_from_db()
        self.assertEqual(self.libre.staff_de, self.principal)
        # … ni le retirer du staff d'un autre
        self.client.post(reverse("entraineur:retirer_du_staff", args=[self.libre.pk]))
        self.libre.refresh_from_db()
        self.assertEqual(self.libre.staff_de, self.principal)

        self.client.force_login(self.principal)
        self.client.post(reverse("entraineur:retirer_du_staff", args=[self.libre.pk]))
        self.libre.refresh_from_db()
        self.assertIsNone(self.libre.staff_de)

    def test_non_principal_ne_peut_pas_recruter(self):
        self.client.force_login(self.adjoint_rival)
        self.client.post(reverse("entraineur:recruter", args=[self.libre.pk]))
        self.libre.refresh_from_db()
        self.assertIsNone(self.libre.staff_de)

    def test_formulaire_prerempli_et_rattachement_automatique(self):
        self.client.force_login(self.principal)
        url = reverse("entraineur:creer") + "?type=GARDIENS&specialite=GARDIENS&fonction=PREPARATEUR"
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["form"].initial["type"], "GARDIENS")
        self.assertEqual(r.context["form"].initial["specialite"], "GARDIENS")
        self.assertNotIn("staff_de", r.context["form"].fields)
        self.assertContains(r, "Formulaire pré-rempli")

        r = self.client.post(reverse("entraineur:creer"), {
            "prenom": "Aymen", "nom": "Gardien", "email": "aymen.gardien@shootapp.tn",
            "type": "GARDIENS", "fonction": "PREPARATEUR", "specialite": "GARDIENS",
            "password1": "SecurePass123!", "password2": "SecurePass123!",
        })
        nouveau = Entraineur.objects.get(email="aymen.gardien@shootapp.tn")
        self.assertEqual(nouveau.staff_de, self.principal)
        self.assertIsNone(nouveau.equipe)

        # Un type PRINCIPAL dans l'URL est ignoré pour un coach
        r = self.client.get(reverse("entraineur:creer") + "?type=PRINCIPAL")
        self.assertNotIn("type", r.context["form"].initial)

    def test_suggestion_affiche_le_profil_libre_avec_bouton_recruter(self):
        Entraineur.objects.filter(email__endswith="@staff.yalla.tn").delete()
        self.client.force_login(self.principal)
        r = self.client.get(reverse("comptes:dashboard"))
        self.assertContains(r, "Profil suggéré : Analyste Vidéo &amp; Données")
        self.assertContains(r, "Lina Chaabane")
        self.assertContains(r, reverse("entraineur:recruter", args=[self.libre.pk]))


class RappelSeanceEmailTests(TestCase):
    """Rappel e-mail (API Brevo) envoyé aux joueurs convoqués 1 h avant une séance du planning (training)."""

    def setUp(self):
        from datetime import datetime
        from joueurApp.models import Joueur

        self.jour = timezone.localdate() + timedelta(days=2)
        self.maintenant = timezone.make_aware(datetime.combine(self.jour, datetime.min.time().replace(hour=17)))
        self.equipe = Equipe.objects.create(nom="OCK Mail", ville="Kerkennah")
        self.j1 = Joueur.objects.create(email="amine@shootapp.tn", nom="Dridi", prenom="Amine",
                                        poste="MIL", equipe=self.equipe, numero_maillot=8)
        self.j2 = Joueur.objects.create(email="yassine@shootapp.tn", nom="Khenissi", prenom="Yassine",
                                        poste="ATT", equipe=self.equipe, numero_maillot=9, statut="BLESSE")
        self.non_convoque = Joueur.objects.create(email="omar@shootapp.tn", nom="Saidi", prenom="Omar",
                                                  poste="DEF", equipe=self.equipe, numero_maillot=4)
        self.admin = Utilisateur.objects.create_superuser(
            email="admin-mail@shootapp.tn", password="AdminPassword123!", nom="Admin", prenom="Mail",
        )
        self.envois = []

    def _seance(self, heure, minute=0, joueurs=None, **extra):
        from datetime import time as t
        from training.models import Seance

        donnees = dict(date=self.jour, heure_debut=t(heure, minute), heure_fin=t(heure + 1, minute),
                       titre="Pressing haut", type_seance="ENTRAINEMENT", objectif="TACTIQUE",
                       terrain="Annexe", description="Bloc équipe + transitions",
                       joueurs_ids=[self.j1.pk, self.j2.pk] if joueurs is None else joueurs)
        donnees.update(extra)
        return Seance.objects.create(**donnees)

    def _faux_envoi(self, email, nom, sujet, html, texte):
        self.envois.append({"email": email, "nom": nom, "sujet": sujet, "html": html, "texte": texte})

    def test_fenetre_d_une_heure(self):
        from .notifications import seances_a_notifier

        dans_45 = self._seance(17, 45)
        self._seance(19, 0)                     # trop tard (2 h)
        self._seance(16, 30)                    # déjà commencée
        self._seance(17, 30, heure_debut=None, heure_fin=None)  # sans heure : ignorée
        self.assertEqual(seances_a_notifier(self.maintenant), [dans_45])

    def test_envoi_aux_joueurs_convoques_sans_doublon(self):
        from .models import RappelSeance
        from .notifications import envoyer_rappels

        seance = self._seance(17, 45)
        resultats = envoyer_rappels(maintenant=self.maintenant, envoyeur=self._faux_envoi)
        self.assertEqual(len(resultats), 1)
        self.assertEqual(resultats[0].envoyes, 2)
        # Seuls les convoqués reçoivent le mail (pas Omar, pourtant dans l'équipe)
        self.assertEqual(sorted(e["email"] for e in self.envois), ["amine@shootapp.tn", "yassine@shootapp.tn"])
        rappel = RappelSeance.objects.get(seance=seance)
        self.assertEqual(rappel.destinataires, 2)

        envoyer_rappels(maintenant=self.maintenant + timedelta(minutes=1), envoyeur=self._faux_envoi)
        self.assertEqual(len(self.envois), 2)

    def test_nouvel_envoi_si_l_heure_change(self):
        from datetime import time as t
        from .notifications import envoyer_rappels

        seance = self._seance(17, 45)
        envoyer_rappels(maintenant=self.maintenant, envoyeur=self._faux_envoi)
        seance.heure_debut, seance.heure_fin = t(17, 50), t(18, 50)
        seance.save()
        envoyer_rappels(maintenant=self.maintenant + timedelta(minutes=2), envoyeur=self._faux_envoi)
        self.assertEqual(len(self.envois), 4)

    def test_email_personnalise_et_theme(self):
        from .notifications import envoyer_rappels

        self._seance(17, 45)
        envoyer_rappels(maintenant=self.maintenant, envoyeur=self._faux_envoi)
        mail = next(e for e in self.envois if e["email"] == "amine@shootapp.tn")
        self.assertIn("Amine, on se retrouve", mail["html"])
        self.assertIn("Pressing haut", mail["sujet"])
        self.assertIn("dans 45 min", mail["html"])
        for marqueur in ("#064326", "#d4ff3a", "Barlow Condensed", "Terrain Annexe", "Tactique", "2 convoqués"):
            self.assertIn(marqueur, mail["html"])
        self.assertIn("/seances/seance/", mail["html"])
        blesse = next(e for e in self.envois if e["email"] == "yassine@shootapp.tn")
        self.assertIn("Blessé", blesse["html"])
        self.assertNotIn("Blessé", mail["html"])

    def test_echec_brevo_non_journalise(self):
        from .models import RappelSeance
        from .notifications import ErreurEnvoi, envoyer_rappels

        def en_panne(*args):
            raise ErreurEnvoi("HTTP 401")

        seance = self._seance(17, 45)
        resultat = envoyer_rappels(maintenant=self.maintenant, envoyeur=en_panne)[0]
        self.assertEqual((resultat.envoyes, len(resultat.erreurs)), (0, 2))
        self.assertFalse(RappelSeance.objects.filter(seance=seance).exists())

    def test_simulation_dry_run(self):
        from .models import RappelSeance
        from .notifications import envoyer_rappels

        seance = self._seance(17, 45)
        resultat = envoyer_rappels(maintenant=self.maintenant, dry_run=True, envoyeur=self._faux_envoi)[0]
        self.assertEqual(resultat.envoyes, 2)
        self.assertEqual(self.envois, [])
        self.assertFalse(RappelSeance.objects.filter(seance=seance).exists())

    def test_appel_api_brevo(self):
        import json
        from unittest import mock
        from django.test import override_settings
        from .notifications import BREVO_URL, ErreurEnvoi, envoyer_via_brevo

        with override_settings(BREVO_API_KEY="", BREVO_SENDER_EMAIL=""), mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(ErreurEnvoi):
                envoyer_via_brevo("a@b.tn", "A", "Sujet", "<p>x</p>", "x")

        reponse = mock.MagicMock()
        reponse.__enter__.return_value.read.return_value = b'{"messageId": "abc"}'
        with override_settings(BREVO_API_KEY="cle-test", BREVO_SENDER_EMAIL="staff@yalla.tn"), \
                mock.patch("urllib.request.urlopen", return_value=reponse) as urlopen:
            retour = envoyer_via_brevo("amine@shootapp.tn", "Amine Dridi", "Sujet", "<p>html</p>", "texte")
        self.assertEqual(retour, {"messageId": "abc"})
        requete = urlopen.call_args[0][0]
        self.assertEqual(requete.full_url, BREVO_URL)
        self.assertEqual(requete.get_header("Api-key"), "cle-test")
        corps = json.loads(requete.data)
        self.assertEqual(corps["to"], [{"email": "amine@shootapp.tn", "name": "Amine Dridi"}])
        self.assertEqual(corps["sender"]["email"], "staff@yalla.tn")

    def test_commande_planifiee(self):
        from io import StringIO
        from unittest import mock
        from django.core.management import call_command

        self._seance(17, 45)
        sortie = StringIO()
        with mock.patch("django.utils.timezone.now", return_value=self.maintenant):
            call_command("envoyer_rappels_seances", "--dry-run", stdout=sortie)
        self.assertIn("[SIMULATION] Pressing haut", sortie.getvalue())
        self.assertIn("2/2 joueur(s)", sortie.getvalue())

    def test_apercu_et_etat_sur_le_dashboard(self):
        seance = self._seance(17, 45)
        self.client.force_login(self.admin)
        r = self.client.get(reverse("entraineur:apercu_rappel", args=[seance.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "on se retrouve")

        r = self.client.get(reverse("comptes:dashboard"))
        self.assertContains(r, "Rappels e-mail des séances")
        self.assertContains(r, "Pressing haut")
        self.assertContains(r, reverse("entraineur:apercu_rappel", args=[seance.pk]))
