import io
from datetime import date, timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from competitionApp.models import Competition, Match
from entraineurApp.models import Entraineur
from equipeApp.models import Equipe
from equipeApp.outils import age_a_la_date
from joueurApp.models import Joueur
from scoutApp.models import Scout
from staffApp.models import Staff
from utilisateurApp.models import Utilisateur
from .forms import PresidentForm
from .ml import executer_classement_presidents
from .models import President


def creer_image(nom="photo.png"):
    img = Image.new("RGB", (50, 50), color=(200, 100, 50))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return SimpleUploadedFile(nom, buf.read(), content_type="image/png")


class PresidentAppTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Utilisateur.objects.create_superuser("adm@club.tn", "SuperPass!1", nom="Admin", prenom="Club")
        cls.pres = President.objects.create(
            email="pres@club.tn", nom="Ben Ahmed", prenom="Mohamed",
            nationalite="Tunisienne", date_naissance=date(1975, 4, 15),
            date_debut_presidence=date(2018, 6, 1), telephone="+216 20 111 222",
        )
        cls.equipe = Equipe.objects.create(
            nom="Club Test", ville="Tunis", pays="Tunisie", president=cls.pres,
        )

    def test_duree_presidence(self):
        duree = self.pres.duree_presidence
        self.assertTrue(len(duree) > 0)
        self.assertIn("an", duree)

    def test_formulaire_validation_strict(self):
        # Valide avec indicatif + numéro local et équipe associée
        form = PresidentForm(data={
            "prenom": "Ali", "nom": "Trabelsi", "email": "ali@club.tn",
            "indicatif": "+33", "telephone_numero": "612345678",
            "nationalite": "Tunisienne", "date_naissance": "1980-01-01",
            "date_debut_presidence": "2020-01-01", "password1": "Secur!123", "password2": "Secur!123",
            "equipes": [self.equipe.pk],
        }, files={"photo": creer_image()})
        self.assertTrue(form.is_valid(), form.errors)
        p = form.save()
        self.assertTrue(p.telephone.startswith("+33"))
        self.equipe.refresh_from_db()
        self.assertEqual(self.equipe.president_id, p.pk)

        # Invalide : âge < 18 ans
        form_jeune = PresidentForm(data={
            "prenom": "Ali", "nom": "Jeune", "email": "j@club.tn", "indicatif": "+216", "telephone_numero": "22334455",
            "nationalite": "Tunisienne", "date_naissance": str(date.today().replace(year=date.today().year - 16)),
            "date_debut_presidence": "2024-01-01", "password1": "Secur!123", "password2": "Secur!123",
        }, files={"photo": creer_image()})
        self.assertFalse(form_jeune.is_valid())
        self.assertIn("date_naissance", form_jeune.errors)

        # Invalide : nationalité inventée
        form_nat = PresidentForm(data={
            "prenom": "Ali", "nom": "Test", "email": "t@club.tn", "indicatif": "+216", "telephone_numero": "22334455",
            "nationalite": "Inventee123", "date_naissance": "1980-01-01",
            "date_debut_presidence": "2020-01-01", "password1": "Secur!123", "password2": "Secur!123",
        }, files={"photo": creer_image()})
        self.assertFalse(form_nat.is_valid())
        self.assertIn("nationalite", form_nat.errors)

    def test_vues_et_suppression_sans_blocage(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("presidents:liste"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Ben Ahmed")
        self.assertContains(r, "eq-kpi-board")
        self.assertContains(r, "Gouvernance clubs")
        self.assertContains(r, "eq-kpi-gauge")
        self.assertContains(r, "eq-gauge-needle")
        self.assertContains(r, 'id="btn-presidents-vue"')
        html_pres = r.content.decode("utf-8")
        self.assertLess(html_pres.index('id="btn-presidents-vue"'), html_pres.index("Ajouter un président"))

        r_create = self.client.get(reverse("presidents:creer"))
        self.assertContains(r_create, "ID Président")
        self.assertNotContains(r_create, "Indicatif par défaut")
        self.assertNotContains(r_create, "(18 ans minimum)")
        self.assertNotContains(r_create, "pwd-strength")
        self.assertNotContains(r_create, "id_adresse")
        self.assertContains(r_create, "3. Équipes dirigées")

        r_detail = self.client.get(reverse("presidents:detail", args=[self.pres.pk]))
        self.assertEqual(r_detail.status_code, 200)
        self.assertContains(r_detail, "Durée de présidence calculée")

        # Suppression avec arrière-plan flou et équipe conservée sans président
        r_del_get = self.client.get(reverse("presidents:supprimer", args=[self.pres.pk]))
        self.assertContains(r_del_get, "is-blurred")
        r_del_post = self.client.post(reverse("presidents:supprimer", args=[self.pres.pk]))
        self.assertRedirects(r_del_post, reverse("presidents:liste"))
        self.assertFalse(President.objects.filter(pk=self.pres.pk).exists())
        self.equipe.refresh_from_db()
        self.assertIsNone(self.equipe.president)

    def test_affichage_age_dynamique_grille_et_detail_sans_ia(self):
        self.client.force_login(self.admin)
        age_attendu = age_a_la_date(self.pres.date_naissance)
        self.assertEqual(self.pres.age, age_attendu)

        r_liste = self.client.get(reverse("presidents:liste"))
        self.assertContains(r_liste, f"{age_attendu} ans")
        self.assertNotContains(r_liste, "Analyser la meilleure équipe")
        self.assertNotContains(r_liste, "K-Means")

        r_detail = self.client.get(reverse("presidents:detail", args=[self.pres.pk]))
        self.assertContains(r_detail, f"{age_attendu} ans")

    def test_recherche_et_filtres_equipe_sans_equipe_ajax_sans_filtre_age(self):
        # Créer un second président dirigeant 2 équipes et un président sans équipe
        eq2 = Equipe.objects.create(
            nom="Deuxième Club", ville="Sousse", pays="Tunisie", president=self.pres,
        )
        pres_libre = President.objects.create(
            email="libre@club.tn", nom="Khelil", prenom="Nabil",
            nationalite="Tunisienne", date_naissance=date(1996, 2, 29),
            date_debut_presidence=date(2022, 1, 1),
        )
        eq_autre = Equipe.objects.create(nom="Club Orphelin", ville="Sfax", pays="Tunisie")
        pres_jeune = President.objects.create(
            email="jeune@club.tn", nom="Zouari", prenom="Karim",
            nationalite="Tunisienne", date_naissance=date(2000, 1, 15),
            date_debut_presidence=date(2023, 1, 1),
        )
        eq_autre.president = pres_jeune
        eq_autre.save()

        self.client.force_login(self.admin)
        url = reverse("presidents:liste")
        headers = {"x-requested-with": "XMLHttpRequest"}

        # Vérifier absence du filtre âge dans la barre, mais présence de l'âge calculé sur les cartes
        r_page = self.client.get(url)
        self.assertNotContains(r_page, 'name="age"')
        self.assertContains(r_page, 'name="equipe"')
        self.assertContains(r_page, f"{pres_libre.age} ans")

        # Recherche par prénom puis nom (ordre inversé)
        r_q = self.client.get(url, {"q": "Mohamed Ben Ahmed"}, headers=headers)
        self.assertContains(r_q, "Mohamed Ben Ahmed")
        self.assertNotContains(r_q, "Nabil Khelil")

        # Filtre par équipe : doit retourner self.pres et conserver nb_equipes = 2
        r_eq = self.client.get(url, {"equipe": str(eq2.pk)}, headers=headers)
        self.assertContains(r_eq, "Mohamed Ben Ahmed")
        self.assertNotContains(r_eq, "Nabil Khelil")
        self.assertContains(r_eq, "Équipes :</strong> 2")

        # Filtre « Sans équipe »
        r_sans = self.client.get(url, {"equipe": "sans"}, headers=headers)
        self.assertContains(r_sans, "Nabil Khelil")
        self.assertNotContains(r_sans, "Mohamed Ben Ahmed")
        self.assertNotContains(r_sans, "Karim Zouari")

        # Combinaison q + equipe
        r_combo = self.client.get(url, {"q": "nabil", "equipe": "sans"}, headers=headers)
        self.assertContains(r_combo, "Nabil Khelil")

    def test_exports_csv_et_pdf_liste_et_detail_filtres_et_permissions(self):
        pres_libre = President.objects.create(
            email="export_libre@club.tn", nom="Khelil", prenom="Nabil",
            nationalite="Tunisienne", date_naissance=date(1990, 2, 10),
            date_debut_presidence=date(2022, 3, 1),
        )

        # Non-admin (Président, Joueur, Entraîneur, Staff, Scout) bloqué sur tous les exports
        for acteur in [
            self.pres,
            Joueur.objects.create(email="j_exp@club.tn", password="x", nom="J", prenom="E", poste="MIL", numero_maillot=10),
            Entraineur.objects.create(email="c_exp@club.tn", password="x", nom="C", prenom="E"),
            Staff.objects.create(email="s_exp@club.tn", password="x", nom="S", prenom="E"),
            Scout.objects.create(email="sc_exp@club.tn", password="x", nom="Sc", prenom="E"),
        ]:
            self.client.force_login(acteur)
            for route in [
                reverse("presidents:exporter_liste_excel"),
                reverse("presidents:exporter_liste_csv"),
                reverse("presidents:exporter_liste_pdf"),
                reverse("presidents:exporter_detail_excel", args=[self.pres.pk]),
                reverse("presidents:exporter_detail_csv", args=[self.pres.pk]),
                reverse("presidents:exporter_detail_pdf", args=[self.pres.pk]),
            ]:
                self.assertRedirects(self.client.get(route), reverse("equipes:mon_equipe"))

        self.client.force_login(self.admin)

        # Cadre unique compact (Exporter Excel + menu CSV/PDF) visible sur la liste et sur la fiche détail
        r_liste = self.client.get(reverse("presidents:liste"))
        self.assertContains(r_liste, "pres-export-split")
        self.assertContains(r_liste, "Exporter Excel")
        self.assertContains(r_liste, "Exporter CSV")
        self.assertContains(r_liste, "Exporter PDF")
        r_detail = self.client.get(reverse("presidents:detail", args=[self.pres.pk]))
        self.assertContains(r_detail, "pres-export-split")
        self.assertContains(r_detail, "Exporter Excel")
        self.assertContains(r_detail, "Exporter CSV")
        self.assertContains(r_detail, "Exporter PDF")

        # Export Excel (.xlsx) liste avec filtre q="Ben Ahmed"
        from openpyxl import load_workbook

        r_xlsx_liste = self.client.get(reverse("presidents:exporter_liste_excel"), {"q": "Ben Ahmed"})
        self.assertEqual(r_xlsx_liste.status_code, 200)
        self.assertIn("spreadsheetml.sheet", r_xlsx_liste["Content-Type"])
        self.assertTrue(r_xlsx_liste.content.startswith(b"PK"))
        wb_liste = load_workbook(io.BytesIO(r_xlsx_liste.content))
        valeurs_liste = " ".join(
            str(c.value) for row in wb_liste.active.iter_rows() for c in row if c.value is not None
        )
        self.assertIn("Ben Ahmed", valeurs_liste)
        self.assertIn("Club Test", valeurs_liste)
        self.assertNotIn("Khelil", valeurs_liste)

        # Export Excel (.xlsx) détail président
        r_xlsx_det = self.client.get(reverse("presidents:exporter_detail_excel", args=[self.pres.pk]))
        self.assertEqual(r_xlsx_det.status_code, 200)
        self.assertTrue(r_xlsx_det.content.startswith(b"PK"))
        wb_det = load_workbook(io.BytesIO(r_xlsx_det.content))
        valeurs_det = " ".join(
            str(c.value) for row in wb_det.active.iter_rows() for c in row if c.value is not None
        )
        self.assertIn("Ben Ahmed", valeurs_det)
        self.assertIn(f"{self.pres.age} ans", valeurs_det)
        self.assertIn("Club Test", valeurs_det)

        # Export CSV liste avec filtre actif (equipe="sans") : BOM unique + séparateur ';' pour Excel
        r_csv_sans = self.client.get(reverse("presidents:exporter_liste_csv"), {"equipe": "sans"})
        self.assertEqual(r_csv_sans.status_code, 200)
        self.assertIn("text/csv", r_csv_sans["Content-Type"])
        self.assertTrue(r_csv_sans.content.startswith(b"\xef\xbb\xbf"))
        self.assertFalse(r_csv_sans.content.startswith(b"\xef\xbb\xbf\xef\xbb\xbf"))
        csv_sans_txt = r_csv_sans.content.decode("utf-8-sig")
        self.assertIn(";", csv_sans_txt)
        self.assertIn("Khelil", csv_sans_txt)
        self.assertNotIn("Ben Ahmed", csv_sans_txt)

        # Export CSV liste avec recherche q="Ben Ahmed"
        r_csv_q = self.client.get(reverse("presidents:exporter_liste_csv"), {"q": "Ben Ahmed"})
        csv_q_txt = r_csv_q.content.decode("utf-8-sig")
        self.assertIn("Ben Ahmed", csv_q_txt)
        self.assertIn("Club Test", csv_q_txt)
        self.assertNotIn("Khelil", csv_q_txt)

        # Export PDF liste avec filtre
        r_pdf_liste = self.client.get(reverse("presidents:exporter_liste_pdf"), {"q": "Ben Ahmed"})
        self.assertEqual(r_pdf_liste.status_code, 200)
        self.assertEqual(r_pdf_liste["Content-Type"], "application/pdf")
        self.assertTrue(r_pdf_liste.content.startswith(b"%PDF"))

        # Export CSV détail président (infos, âge, durée, équipes)
        r_det_csv = self.client.get(reverse("presidents:exporter_detail_csv", args=[self.pres.pk]))
        self.assertEqual(r_det_csv.status_code, 200)
        det_csv_txt = r_det_csv.content.decode("utf-8-sig")
        self.assertIn("Ben Ahmed", det_csv_txt)
        self.assertIn(f"{self.pres.age} ans", det_csv_txt)
        self.assertIn(self.pres.duree_presidence, det_csv_txt)
        self.assertIn("Club Test", det_csv_txt)

        # Export PDF détail président
        r_det_pdf = self.client.get(reverse("presidents:exporter_detail_pdf", args=[self.pres.pk]))
        self.assertEqual(r_det_pdf.status_code, 200)
        self.assertEqual(r_det_pdf["Content-Type"], "application/pdf")
        self.assertTrue(r_det_pdf.content.startswith(b"%PDF"))

    def test_meilleur_president_ml_ridge_et_permissions(self):
        # Construire un second président avec une équipe moins performante + un troisième sans équipe
        pres2 = President.objects.create(
            email="p2_ml@club.tn", nom="Mansouri", prenom="Youssef",
            nationalite="Tunisienne", date_naissance=date(1982, 5, 20),
            date_debut_presidence=date(2023, 1, 1),
        )
        eq2 = Equipe.objects.create(nom="Club Deux", ville="Sfax", pays="Tunisie", president=pres2)
        pres3 = President.objects.create(
            email="p3_ml@club.tn", nom="Sassi", prenom="Hichem",
            nationalite="Tunisienne", date_naissance=date(1979, 8, 12),
            date_debut_presidence=date(2021, 5, 1),
        )

        # Encadrement + joueurs + match pour self.equipe (pres1)
        coach1 = Entraineur.objects.create(email="c1_ml@club.tn", password="x", nom="C1", prenom="T", equipe=self.equipe)
        staff1 = Staff.objects.create(email="s1_ml@club.tn", password="x", nom="S1", prenom="T")
        scout1 = Scout.objects.create(email="sc1_ml@club.tn", password="x", nom="Sc1", prenom="T")
        self.equipe.staff.add(staff1)
        self.equipe.scouts.add(scout1)
        Joueur.objects.create(email="j1_ml@club.tn", password="x", nom="J1", prenom="T", poste="ATT", numero_maillot=9, equipe=self.equipe)

        comp = Competition.objects.create(
            nom="Coupe ML", type="Championnat",
            date_debut=date.today() - timedelta(days=20),
            date_fin=date.today() + timedelta(days=20),
        )
        Match.objects.create(
            competition=comp, equipe_domicile=self.equipe, equipe_exterieur=eq2,
            date_heure=timezone.now() - timedelta(days=3),
            score_domicile=3, score_exterieur=0, statut=Match.Statut.TERMINE,
        )

        url_ml = reverse("presidents:meilleur_president")

        # Strictement réservé à l'Administrateur : bloqué pour Président et autres rôles
        for acteur in [
            self.pres,
            coach1,
            staff1,
            scout1,
            Joueur.objects.create(email="j_blk@club.tn", password="x", nom="J", prenom="B", poste="DEF", numero_maillot=4),
        ]:
            self.client.force_login(acteur)
            self.assertEqual(
                self.client.get(url_ml, headers={"x-requested-with": "XMLHttpRequest"}).status_code,
                403,
            )
            self.assertRedirects(self.client.get(url_ml), reverse("equipes:mon_equipe"))

        # Administrateur : bouton visible sur /presidents/ + prédiction Ridge + LeaveOneOut MAE
        self.client.force_login(self.admin)
        r_liste = self.client.get(reverse("presidents:liste"))
        self.assertContains(r_liste, "btn-meilleur-president")
        self.assertContains(r_liste, "Meilleur président de l'année")
        self.assertContains(r_liste, "pres-ml-panel")
        self.assertNotContains(r_liste, "Analyser la meilleure équipe")
        self.assertNotContains(r_liste, "K-Means")

        r_ml = self.client.get(url_ml, headers={"x-requested-with": "XMLHttpRequest"})
        self.assertEqual(r_ml.status_code, 200)
        data = r_ml.json()

        total_pres = President.objects.count()
        self.assertEqual(data["presidents_count"], total_pres)
        self.assertEqual(data["ml_info"]["algorithme"], "StandardScaler + Ridge (scikit-learn)")
        self.assertEqual(data["ml_info"]["validation"], "LeaveOneOut")
        self.assertEqual(data["ml_info"]["nb_variables"], 5)
        self.assertIsNotNone(data["ml_info"]["mae"])

        meilleur = data["meilleur_president"]
        self.assertIsNotNone(meilleur)
        self.assertEqual(meilleur["id"], self.pres.pk)
        self.assertGreaterEqual(meilleur["score_predit"], 0.0)
        self.assertLessEqual(meilleur["score_predit"], 100.0)
        self.assertTrue(len(meilleur["points_forts"]) >= 2)

        classement = data["classement"]
        self.assertEqual(len(classement), total_pres)
        self.assertEqual([c["rang"] for c in classement], list(range(1, total_pres + 1)))
        for c in classement:
            self.assertIn("score_actuel", c)
            self.assertIn("score_predit", c)
            self.assertGreaterEqual(c["score_predit"], 0.0)
            self.assertLessEqual(c["score_predit"], 100.0)

        # Appel direct en cas limite (sans erreur)
        res_direct = executer_classement_presidents()
        self.assertEqual(res_direct["presidents_count"], total_pres)
        self.assertIn(pres3.pk, [c["id"] for c in classement if c["nb_equipes"] == 0])

