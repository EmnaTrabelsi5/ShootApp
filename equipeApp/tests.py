import io
from datetime import date, time, timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from competitionApp.models import Competition, EvenementMatch, Match, StatistiqueMatch
from entraineurApp.models import Entrainement, Entraineur
from joueurApp.models import Joueur, Performance
from presidentApp.models import President
from scoutApp.models import RapportScouting, Recommandation, Scout
from staffApp.models import Staff
from training.models import Seance
from utilisateurApp.models import Utilisateur

from .ia import _appliquer_kmeans, executer_analyse_equipes
from .models import Equipe
from .outils import normalize_text


def creer_image(nom="test.png"):
    img = Image.new("RGB", (50, 50), color=(31, 122, 58))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return SimpleUploadedFile(nom, buf.read(), content_type="image/png")


def compte(modele, email, **extra):
    return modele.objects.create(email=email, password="x", nom="Test", prenom="Compte", **extra)


class EquipesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Utilisateur.objects.create_superuser("adm@t.tn", "Adm1n!pass", nom="A", prenom="B")
        cls.pres = compte(
            President, "p@t.tn", nationalite="Tunisienne",
            date_debut_presidence=date(2020, 1, 1), date_naissance=date(1980, 1, 1),
        )
        cls.pres2 = compte(
            President, "p2@t.tn", nationalite="Française",
            date_debut_presidence=date(2021, 1, 1), date_naissance=date(1985, 1, 1),
        )
        cls.equipe = Equipe.objects.create(
            nom="Étoile Test", ville="Sousse", pays="Tunisie", president=cls.pres,
            niveau="Pro", date_creation=date(1990, 5, 1),
        )
        cls.autre = Equipe.objects.create(
            nom="Autre", ville="Tunis", pays="Tunisie", president=cls.pres2,
            niveau="Pro", date_creation=date(1995, 1, 1),
        )
        cls.joueur = compte(Joueur, "j@t.tn", poste="MIL", numero_maillot=7, equipe=cls.equipe)
        cls.joueur2 = compte(Joueur, "j2@t.tn", poste="ATT", numero_maillot=7)
        cls.joueur3 = compte(Joueur, "j3@t.tn", poste="DEF", numero_maillot=7, equipe=cls.autre)
        cls.coach = compte(Entraineur, "c@t.tn", equipe=cls.equipe)
        cls.coach_libre = compte(Entraineur, "c_libre@t.tn")
        cls.staff = compte(Staff, "s@t.tn")
        cls.scout = compte(Scout, "sc@t.tn")
        cls.equipe.staff.add(cls.staff)
        cls.equipe.scouts.add(cls.scout)

    def completer_joueurs(self, base_pks, total=11, prefix="extra"):
        pks = list(base_pks)
        idx = 1
        while len(pks) < total:
            j = compte(
                Joueur,
                f"{prefix}_{idx}_{len(pks)}@t.tn",
                poste="MIL",
                numero_maillot=20 + idx,
            )
            pks.append(j.pk)
            idx += 1
        return pks

    def donnees(self, **kw):
        d = {
            "nom": "Nouveau FC",
            "ville": "Tunis",
            "pays": "Tunisie",
            "niveau": "Pro",
            "date_creation": "2000-01-01",
            "president": self.pres.pk,
            "entraineur": self.coach_libre.pk,
            "description": "Club de test",
            "logo": creer_image("logo_equipe.png"),
            "staff": [self.staff.pk],
            "scouts": [self.scout.pk],
            "joueurs": [self.joueur2.pk],
        }
        d.update(kw)
        return d

    def test_recherche_par_nom(self):
        self.assertEqual(normalize_text("Étoile"), "etoile")
        self.client.force_login(self.admin)
        r = self.client.get(reverse("equipes:liste"), {"q": "etoile"}, headers={"x-requested-with": "XMLHttpRequest"})
        self.assertContains(r, "Étoile Test")
        self.assertNotContains(r, "Autre")

    def test_pages_admin_et_navigation_retour(self):
        self.client.force_login(self.admin)
        for nom, args in [("liste", []), ("creer", []), ("detail", [self.equipe.pk]),
                          ("modifier", [self.equipe.pk]), ("supprimer", [self.equipe.pk])]:
            resp = self.client.get(reverse(f"equipes:{nom}", args=args))
            self.assertEqual(resp.status_code, 200, nom)
            if nom == "liste":
                self.assertContains(resp, "eq-kpi-board")
                self.assertContains(resp, "Pays")
                self.assertContains(resp, "eq-kpi-bars")
                self.assertContains(resp, "Effectif &amp; Santé")
                self.assertContains(resp, "eq-kpi-gauge")
                self.assertContains(resp, "eq-gauge-needle")
        for nom, args in [("liste", []), ("creer", []), ("detail", [self.pres.pk]),
                          ("modifier", [self.pres.pk]), ("supprimer", [self.pres.pk])]:
            self.assertEqual(self.client.get(reverse(f"presidents:{nom}", args=args)).status_code, 200, nom)

        # Vérifier que site_web, * (Obligatoire) sur entraîneur, (Principal) et () ne sont plus présents
        url_eq_creer = reverse("equipes:creer")
        r_create = self.client.get(url_eq_creer)
        self.assertNotContains(r_create, "id_site_web")
        self.assertNotContains(r_create, "Entraîneur principal")
        self.assertNotContains(r_create, "(Principal)")
        self.assertNotContains(r_create, "Mehdi Gharbi ()")
        self.assertContains(r_create, "2. Encadrement de l'équipe")
        self.assertContains(r_create, f"retour={url_eq_creer}")

        # Ajouter un président depuis Ajouter une équipe -> Retour revient vers Ajouter une équipe
        r_pres_create = self.client.get(reverse("presidents:creer"), {"retour": url_eq_creer})
        self.assertContains(r_pres_create, f'href="{url_eq_creer}"')
        self.assertContains(r_pres_create, "Retour à l&#x27;ajout d&#x27;équipe")

        # Navigation Fiche Président -> Fiche Équipe -> Retour vers Fiche Président
        url_pres = reverse("presidents:detail", args=[self.pres.pk])
        r_pres = self.client.get(url_pres)
        self.assertContains(r_pres, f"retour={url_pres}")
        r_eq_from_pres = self.client.get(reverse("equipes:detail", args=[self.equipe.pk]), {"retour": url_pres})
        self.assertContains(r_eq_from_pres, f'href="{url_pres}"')

    def test_creation_modification_collision_maillot_et_suppression_matchs(self):
        self.client.force_login(self.admin)
        # Sélectionner 11 joueurs dont deux qui ont tous les deux le n°7 (aucune IntegrityError)
        joueurs_11 = self.completer_joueurs([self.joueur2.pk, self.joueur3.pk], total=11, prefix="creer")
        r = self.client.post(reverse("equipes:creer"), self.donnees(joueurs=joueurs_11))
        e = Equipe.objects.get(nom="Nouveau FC")
        self.assertRedirects(r, reverse("equipes:detail", args=[e.pk]))
        self.coach_libre.refresh_from_db()
        self.assertEqual(self.coach_libre.equipe, e)
        self.joueur2.refresh_from_db()
        self.joueur3.refresh_from_db()
        self.assertEqual(self.joueur2.equipe, e)
        self.assertEqual(self.joueur3.equipe, e)
        self.assertNotEqual(self.joueur2.numero_maillot, self.joueur3.numero_maillot)

        # Modification (avec les 11 joueurs)
        self.client.post(
            reverse("equipes:modifier", args=[e.pk]),
            self.donnees(ville="Sfax", entraineur=self.coach_libre.pk, joueurs=joueurs_11),
        )
        e.refresh_from_db()
        self.assertEqual(e.ville, "Sfax")

        # Créer un match impliquant cette équipe et vérifier la suppression en cascade du match
        comp = Competition.objects.create(
            nom="Coupe Test", type="Coupe",
            date_debut=date.today() - timedelta(days=5),
            date_fin=date.today() + timedelta(days=30),
        )
        comp.equipes.add(e, self.autre)
        match = Match.objects.create(
            competition=comp, equipe_domicile=e, equipe_exterieur=self.autre,
            date_heure=timezone.now() + timedelta(days=2),
        )
        self.client.post(reverse("equipes:supprimer", args=[e.pk]))
        self.assertFalse(Equipe.objects.filter(pk=e.pk).exists())
        self.assertFalse(Match.objects.filter(pk=match.pk).exists())

    def test_validations_obligatoires_et_geo(self):
        self.client.force_login(self.admin)
        # Pays inexistant
        r = self.client.post(reverse("equipes:creer"), self.donnees(pays="PaysInvente", ville="Paris"))
        self.assertContains(r, "n&#x27;existe pas")
        # Ville n'appartenant pas au pays
        r = self.client.post(reverse("equipes:creer"), self.donnees(pays="Tunisie", ville="Marseille"))
        self.assertContains(r, "n&#x27;appartient pas")
        # Entraîneur obligatoire
        r = self.client.post(reverse("equipes:creer"), self.donnees(entraineur=""))
        self.assertContains(r, "obligatoire")
        # Staff, Scout et Joueurs obligatoires (au moins 11 joueurs)
        r = self.client.post(reverse("equipes:creer"), self.donnees(staff=[]))
        self.assertContains(r, "au moins un membre du staff")
        r = self.client.post(reverse("equipes:creer"), self.donnees(scouts=[]))
        self.assertContains(r, "au moins un scout")
        r = self.client.post(reverse("equipes:creer"), self.donnees(joueurs=[]))
        self.assertContains(r, "au moins 11 joueurs")
        r = self.client.post(reverse("equipes:creer"), self.donnees(joueurs=[self.joueur2.pk]))
        self.assertContains(r, "au moins 11 joueurs")
        joueurs_10 = self.completer_joueurs([self.joueur2.pk], total=10, prefix="val10")
        r = self.client.post(reverse("equipes:creer"), self.donnees(joueurs=joueurs_10))
        self.assertContains(r, "au moins 11 joueurs")

    def test_mon_equipe_tous_acteurs_sans_boutons(self):
        for acteur in (self.pres, self.coach, self.staff, self.scout, self.joueur):
            self.client.force_login(acteur)
            r = self.client.get(reverse("equipes:mon_equipe"))
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, "Étoile Test")
            self.assertNotContains(r, "Voir la fiche complète")
            self.assertNotContains(r, ">Fiche<")
            self.assertNotContains(r, "Cette action est réservée")

    def test_president_crud_et_calcul_duree(self):
        self.client.force_login(self.admin)
        r = self.client.post(reverse("presidents:creer"), {
            "prenom": "Sami",
            "nom": "Mabrouk",
            "email": "sami@club.tn",
            "indicatif": "+216",
            "telephone_numero": "20123456",
            "photo": creer_image("photo_pres.png"),
            "date_naissance": "1980-05-10",
            "nationalite": "Tunisienne",
            "date_debut_presidence": "2020-01-01",
            "password1": "Abcd!234",
            "password2": "Abcd!234",
            "equipes": [self.autre.pk],
        })
        p = President.objects.get(email="sami@club.tn")
        self.assertRedirects(r, reverse("presidents:detail", args=[p.pk]))
        self.assertEqual(p.role, "PRESIDENT")
        self.assertTrue(p.check_password("Abcd!234"))
        self.assertTrue(p.telephone.startswith("+216"))
        self.assertIn("an", p.duree_presidence)
        self.autre.refresh_from_db()
        self.assertEqual(self.autre.president_id, p.pk)

        # Suppression du président : l'équipe reste conservée sans président
        self.client.post(reverse("presidents:supprimer", args=[p.pk]))
        self.assertFalse(President.objects.filter(pk=p.pk).exists())
        self.autre.refresh_from_db()
        self.assertIsNone(self.autre.president)

        # Test contrainte 18 ans
        r = self.client.post(reverse("presidents:creer"), {
            "prenom": "Jeune",
            "nom": "Mineur",
            "email": "j@c.tn",
            "photo": creer_image("p.png"),
            "date_naissance": str(date.today().replace(year=date.today().year - 15)),
            "nationalite": "Tunisienne",
            "date_debut_presidence": "2024-01-01",
            "password1": "Abcd!234",
            "password2": "Abcd!234",
        })
        self.assertContains(r, "18 ans")

        # Fiche du président
        r = self.client.get(reverse("presidents:detail", args=[self.pres.pk]))
        self.assertContains(r, self.pres.duree_presidence)
        self.assertNotContains(r, "Adresse")

    def test_recherche_et_filtre_niveau_combines_ajax(self):
        eq_amateur = Equipe.objects.create(
            nom="Club Amateur", ville="Gabès", pays="Tunisie", niveau="Amateur",
            date_creation=date(2012, 1, 1),
        )
        self.client.force_login(self.admin)
        url = reverse("equipes:liste")
        headers = {"x-requested-with": "XMLHttpRequest"}

        # Vérifier la présence du select niveau et l'absence du filtre année
        r_page = self.client.get(url)
        self.assertContains(r_page, 'name="niveau"')
        self.assertNotContains(r_page, 'name="annee"')

        # Filtrage seul par niveau
        r_niv = self.client.get(url, {"niveau": "Amateur"}, headers=headers)
        self.assertEqual(r_niv.status_code, 200)
        self.assertContains(r_niv, "Club Amateur")
        self.assertNotContains(r_niv, "Étoile Test")
        self.assertNotContains(r_niv, "Autre")

        # Recherche seule par nom
        r_nom = self.client.get(url, {"q": "autre"}, headers=headers)
        self.assertContains(r_nom, "Autre")
        self.assertNotContains(r_nom, "Étoile Test")

        # Combinaison nom + niveau concordants
        r_combo_ok = self.client.get(url, {"q": "etoile", "niveau": "Pro"}, headers=headers)
        self.assertContains(r_combo_ok, "Étoile Test")
        self.assertNotContains(r_combo_ok, "Club Amateur")

        # Combinaison nom + niveau discordants
        r_combo_vide = self.client.get(url, {"q": "etoile", "niveau": "Amateur"}, headers=headers)
        self.assertContains(r_combo_vide, "Aucune équipe trouvée")
        eq_amateur.delete()

    def test_president_acces_lecture_seule_mon_ou_mes_equipes_et_blocage_autres_roles(self):
        url_liste = reverse("equipes:liste")

        # 1) Président dirigeant 1 équipe : bouton dynamique « Mon équipe », lecture seule
        self.client.force_login(self.pres)
        r_pres = self.client.get(url_liste)
        self.assertEqual(r_pres.status_code, 200)
        self.assertContains(r_pres, "Mon équipe")
        self.assertNotContains(r_pres, "Mes équipes")
        self.assertNotContains(r_pres, "Créer une équipe")
        self.assertNotContains(r_pres, "data-delete-trigger")
        self.assertContains(r_pres, "Analyser la meilleure équipe")
        self.assertContains(r_pres, "Étoile Test")
        self.assertContains(r_pres, "Autre")
        # Lien Équipes présent dans base.html pour le Président
        self.assertContains(r_pres, f'href="{url_liste}"')

        # Le Président peut consulter n'importe quelle fiche équipe en lecture seule avec retour vers /equipes/
        r_det = self.client.get(reverse("equipes:detail", args=[self.autre.pk]))
        self.assertEqual(r_det.status_code, 200)
        self.assertContains(r_det, "Autre")
        self.assertContains(r_det, "Retour aux équipes")
        self.assertContains(r_det, f'href="{url_liste}"')
        self.assertNotContains(r_det, "Modifier l&#x27;équipe")
        self.assertNotContains(r_det, "Modifier l'équipe")

        # Toute tentative de création / suppression ou modification d'une AUTRE équipe est bloquée côté backend
        for nom, args in [("creer", []), ("modifier", [self.autre.pk]), ("supprimer", [self.equipe.pk])]:
            r_block = self.client.post(reverse(f"equipes:{nom}", args=args), {})
            self.assertRedirects(r_block, reverse("equipes:mon_equipe"))

        # 2) Président dirigeant 0 équipe -> « Mes équipes »
        pres_zero = compte(
            President, "p_zero@t.tn", nationalite="Tunisienne",
            date_debut_presidence=date(2022, 1, 1), date_naissance=date(1982, 3, 10),
        )
        self.client.force_login(pres_zero)
        r_zero = self.client.get(url_liste)
        self.assertContains(r_zero, "Mes équipes")

        # 3) Président dirigeant 2 équipes -> « Mes équipes »
        eq3 = Equipe.objects.create(
            nom="Troisième FC", ville="Sfax", pays="Tunisie", president=self.pres,
            niveau="Pro", date_creation=date(2005, 1, 1),
        )
        self.client.force_login(self.pres)
        r_multi = self.client.get(url_liste)
        self.assertContains(r_multi, "Mes équipes")
        eq3.delete()

        # 4) Joueur, Entraîneur, Staff, Scout restent bloqués hors de /equipes/
        for acteur in (self.joueur, self.coach, self.staff, self.scout):
            self.client.force_login(acteur)
            r_list_block = self.client.get(url_liste)
            self.assertRedirects(r_list_block, reverse("equipes:mon_equipe"))
            self.assertContains(self.client.get(reverse("equipes:mon_equipe")), 'href="/equipes/mon-equipe/"')

    def test_analyse_ia_kmeans_score_classement_alertes_et_droits(self):
        # Construire un scénario complet avec 3 équipes distinctes, matchs, performances, séances, scouting
        gb_libre = compte(Joueur, "gb_libre@t.tn", poste="GB", numero_maillot=1, statut="DISPONIBLE")
        gb_eq1 = compte(Joueur, "gb_eq1@t.tn", poste="GB", numero_maillot=1, equipe=self.equipe, statut="DISPONIBLE")
        def_eq1 = compte(Joueur, "def_eq1@t.tn", poste="DEF", numero_maillot=4, equipe=self.equipe, statut="DISPONIBLE")
        att_eq1 = compte(Joueur, "att_eq1@t.tn", poste="ATT", numero_maillot=9, equipe=self.equipe, statut="DISPONIBLE")

        # Équipe faible : sans président, sans entraîneur, sans gardien, joueur blessé
        equipe_fragile = Equipe.objects.create(
            nom="Fragile FC", ville="Gabès", pays="Tunisie", niveau="Amateur", date_creation=date(2015, 6, 1),
        )
        compte(Joueur, "j_bl@t.tn", poste="ATT", numero_maillot=11, equipe=equipe_fragile, statut="BLESSE")

        # Matchs terminés + Performances + Cartons
        comp = Competition.objects.create(
            nom="Ligue IA", type="Championnat",
            date_debut=date.today() - timedelta(days=30),
            date_fin=date.today() + timedelta(days=30),
        )
        comp.equipes.add(self.equipe, self.autre, equipe_fragile)
        m1 = Match.objects.create(
            competition=comp, equipe_domicile=self.equipe, equipe_exterieur=equipe_fragile,
            date_heure=timezone.now() - timedelta(days=10),
            score_domicile=4, score_exterieur=0, statut=Match.Statut.TERMINE,
        )
        m2 = Match.objects.create(
            competition=comp, equipe_domicile=self.equipe, equipe_exterieur=self.autre,
            date_heure=timezone.now() - timedelta(days=5),
            score_domicile=2, score_exterieur=1, statut=Match.Statut.TERMINE,
        )
        Performance.objects.create(
            joueur=att_eq1, match=m1, titulaire=True, minutes_jouees=90, buts=3, passes_decisives=1,
        )
        Performance.objects.create(
            joueur=def_eq1, match=m2, titulaire=True, minutes_jouees=90, cartons_jaunes=1,
        )
        EvenementMatch.objects.create(
            match=m1, equipe=equipe_fragile, type_evenement=EvenementMatch.TypeEvenement.CARTON_ROUGE, minute=70,
        )

        # Entraînement + Séance (training.Seance via joueurs_ids) + RapportScouting + Recommandation
        Entrainement.objects.create(
            entraineur=self.coach, titre="Tactique IA", date=date.today(),
            heure_debut=time(9, 0), heure_fin=time(11, 0),
            type=Entrainement.Type.ATTAQUE, statut=Entrainement.Statut.TERMINE,
        )
        Seance.objects.create(
            date=date.today() + timedelta(days=1),
            heure_debut=time(10, 0), heure_fin=time(11, 30),
            titre="Prépa match IA",
            joueurs_ids=[gb_eq1.pk, def_eq1.pk, att_eq1.pk],
        )
        RapportScouting.objects.create(
            scout=self.scout, joueur=att_eq1,
            evaluation_technique=9.0, evaluation_physique=8.5,
            evaluation_tactique=8.5, evaluation_mentale=9.0,
        )
        Recommandation.objects.create(
            joueur=gb_libre, score_compatibilite=94.0,
            justification="Gardien fiable pour renforcer le poste GB.",
        )

        # Accès refusé aux autres rôles sur l'API IA
        url_ia = reverse("equipes:analyse_ia")
        self.client.force_login(self.joueur)
        self.assertEqual(
            self.client.get(url_ia, headers={"x-requested-with": "XMLHttpRequest"}).status_code,
            403,
        )
        self.assertRedirects(self.client.get(url_ia), reverse("equipes:mon_equipe"))

        # Accès autorisé au Président (sans edit_url)
        self.client.force_login(self.pres)
        r_pres_ia = self.client.get(url_ia, headers={"x-requested-with": "XMLHttpRequest"})
        self.assertEqual(r_pres_ia.status_code, 200)
        data_pres = r_pres_ia.json()
        self.assertTrue(all(a["edit_url"] is None for a in data_pres["alertes"]))

        # Accès autorisé à l'Admin (avec edit_url + structure complète)
        self.client.force_login(self.admin)
        r_adm_ia = self.client.get(url_ia, headers={"x-requested-with": "XMLHttpRequest"})
        self.assertEqual(r_adm_ia.status_code, 200)
        data = r_adm_ia.json()

        self.assertEqual(data["equipes_count"], 3)
        self.assertEqual(data["kmeans_info"]["k"], 3)
        self.assertEqual(data["meilleure_equipe"]["nom"], "Étoile Test")
        self.assertEqual(data["meilleure_equipe"]["cluster_label"], "Élite structurée")
        self.assertEqual(data["classement"][0]["rang"], 1)
        self.assertEqual(
            len(data["classement_elite"]) + len(data["classement_autres"]),
            data["equipes_count"],
        )
        # Clusters affichés sans scores
        for c in data["clusters_resume"]:
            self.assertNotIn("score_moyen", c)
            self.assertIn("equipes", c)

        # Vérifier classement strictement décroissant au sein d'Élite et bornes des piliers (/100)
        scores_elite = [eq["score_global"] for eq in data["classement_elite"]]
        self.assertEqual(scores_elite, sorted(scores_elite, reverse=True))
        for eq in data["classement"]:
            self.assertGreaterEqual(eq["score_global"], 0)
            self.assertLessEqual(eq["score_global"], 100)
            self.assertLessEqual(eq["piliers"]["encadrement"], 25)
            self.assertLessEqual(eq["piliers"]["effectif"], 25)
            self.assertLessEqual(eq["piliers"]["performance"], 30)
            self.assertLessEqual(eq["piliers"]["preparation"], 20)
            self.assertIn(eq["cluster_label"], {"Élite structurée", "En progression", "Sous-encadrée / Fragile"})

        # Alertes Critiques (Sous-encadrée / Fragile) & Moyennes (En progression) + Recommandations concrètes
        alertes_fragile = [a for a in data["alertes"] if a["equipe_nom"] == "Fragile FC"]
        titres_fragile = [a["titre"] for a in alertes_fragile]
        self.assertIn("Absence de président", titres_fragile)
        self.assertIn("Absence d'entraîneur", titres_fragile)
        self.assertIn("Aucun gardien (GB) disponible", titres_fragile)
        self.assertTrue(alertes_fragile and all(a["priorite"] == "CRITIQUE" for a in alertes_fragile))

        alertes_autre = [a for a in data["alertes"] if a["equipe_nom"] == "Autre"]
        self.assertTrue(any(a["priorite"] == "MOYENNE" for a in alertes_autre))

        alerte_gb = next(a for a in alertes_fragile if a["titre"] == "Aucun gardien (GB) disponible")
        self.assertTrue(any("Test" in r["titre"] and r["score"] == 94.0 for r in alerte_gb["recommandations"]))

        # Bouton fixe gris (icône bouclier) avant Créer/Analyser + bouton flottant d'alertes + modale 2 onglets
        r_liste = self.client.get(reverse("equipes:liste"))
        self.assertContains(r_liste, "btn-analyser-equipes")
        self.assertContains(r_liste, "data-sw-url=")
        self.assertContains(r_liste, 'id="btn-equipes-vue"')
        self.assertNotContains(r_liste, "eq-ia-topbar")
        self.assertNotContains(r_liste, 'btn-enable-browser-notif')
        self.assertNotContains(r_liste, 'eq-notif-stack')
        self.assertContains(r_liste, "eq-ia-alert-fab")
        self.assertContains(r_liste, "eq-alerte-modal")
        self.assertContains(r_liste, 'data-prio-tab="CRITIQUE"')
        self.assertContains(r_liste, 'data-prio-tab="MOYENNE"')
        self.assertNotContains(r_liste, 'data-prio-filter="TOUTES"')
        html_liste = r_liste.content.decode("utf-8")
        self.assertLess(html_liste.index('id="btn-equipes-vue"'), html_liste.index("Créer une équipe"))
        self.assertLess(html_liste.index('id="btn-equipes-vue"'), html_liste.index('id="btn-analyser-equipes"'))
        r_detail = self.client.get(reverse("equipes:detail", args=[self.equipe.pk]))
        self.assertNotContains(r_detail, "btn-analyser-equipes")
        self.assertNotContains(r_detail, "eq-ia-alert-fab")

        # Cas limite KMeans avec 1 équipe et 2 équipes
        items_mock = [{"score_global": 75.0, "vecteur_kmeans": [1.0] * 13}]
        info_1 = _appliquer_kmeans(items_mock)
        self.assertEqual(info_1["k"], 1)
        self.assertEqual(items_mock[0]["cluster_label"], "Élite structurée")

        items_2 = [
            {"score_global": 80.0, "vecteur_kmeans": [1.0] * 13},
            {"score_global": 30.0, "vecteur_kmeans": [0.0] * 13},
        ]
        info_2 = _appliquer_kmeans(items_2)
        self.assertEqual(info_2["k"], 2)
        self.assertEqual(len({it["cluster_label"] for it in items_2}), 2)

        # Vérifier exécution directe avec est_admin=False
        res_direct = executer_analyse_equipes(est_admin=False)
        self.assertEqual(res_direct["meilleure_equipe"]["nom"], "Étoile Test")

    def test_retour_alerte_et_service_worker(self):
        # Service Worker accessible sous /equipes/sw.js avec portée /equipes/
        r_sw = self.client.get(reverse("equipes:sw_js"))
        self.assertEqual(r_sw.status_code, 200)
        self.assertIn("javascript", r_sw["Content-Type"])
        self.assertEqual(r_sw.get("Service-Worker-Allowed"), "/equipes/")

        self.client.force_login(self.admin)
        alerte_id = f"eq-{self.equipe.pk}-sans-gardien"
        retour_alerte = f"/equipes/?ia=1&alerte_tab=CRITIQUE&alerte_id={alerte_id}"

        # Fiche détail depuis une alerte -> bouton "Retour à l'alerte", sans bouton "Modifier l'équipe"
        r_detail = self.client.get(
            reverse("equipes:detail", args=[self.equipe.pk]),
            {"retour": retour_alerte},
        )
        self.assertEqual(r_detail.status_code, 200)
        self.assertContains(r_detail, "Retour à l&#x27;alerte")
        self.assertContains(r_detail, "ia=1")
        self.assertNotContains(r_detail, "Modifier l'équipe")

        # Fiche détail normale admin -> "Modifier l'équipe" reste visible
        r_detail_normal = self.client.get(reverse("equipes:detail", args=[self.equipe.pk]))
        self.assertContains(r_detail_normal, "Modifier l'équipe")

        # Les recommandations excluent l'effectif de l'équipe analysée.
        gb_blesse = Joueur.objects.create(
            email="gb_bl@t.tn", password="x", prenom="GardienEquipe", nom="Blesse",
            poste="GB", numero_maillot=99, statut="BLESSE", equipe=self.equipe,
        )
        gb_autre_club = Joueur.objects.create(
            email="gb_autre@t.tn", password="x", prenom="ClubAutre", nom="GardienClub",
            poste="GB", numero_maillot=22, statut="DISPONIBLE", equipe=self.autre,
        )
        res_sans_gb = executer_analyse_equipes(est_admin=True)
        al_gb_self = next(a for a in res_sans_gb["alertes"] if a["id"] == alerte_id)
        self.assertIsNone(al_gb_self["edit_url"])
        for rec in al_gb_self["recommandations"]:
            self.assertNotIn("Actuellement à", rec["detail"])
            self.assertNotIn("Étoile Test", rec["detail"])
            self.assertNotIn("GardienEquipe Blesse", rec["titre"])
        self.assertTrue(any(
            "GardienClub" in rec["titre"]
            and self.autre.nom in rec["detail"]
            and "transfert inconnue" in rec["detail"]
            for rec in al_gb_self["recommandations"]
        ))

        # Les joueurs sans équipe sont aussi proposés, sans présumer de leur statut contractuel.
        gb = Joueur.objects.create(
            email="gb_fix@t.tn", password="x", prenom="GardienLibre", nom="SansEquipe",
            poste="GB", numero_maillot=1, statut="DISPONIBLE",
        )
        res_avec_gb_libre = executer_analyse_equipes(est_admin=True)
        al_gb_libre = next(a for a in res_avec_gb_libre["alertes"] if a["id"] == alerte_id)
        self.assertTrue(
            any(
                "GardienLibre SansEquipe" in r["titre"]
                and "statut contractuel à confirmer" in r["detail"]
                for r in al_gb_libre["recommandations"]
            )
        )
        self.assertTrue(any("GardienClub" in r["titre"] for r in al_gb_libre["recommandations"]))
        gb_autre_club.delete()

        # Route /remplacer/ désactivée -> redirige vers retour sans modifier l'effectif
        url_corriger = reverse("equipes:corriger", args=[self.equipe.pk])
        r_corr_redir = self.client.get(url_corriger, {"retour": retour_alerte, "alerte_id": alerte_id})
        self.assertRedirects(r_corr_redir, retour_alerte, fetch_redirect_response=False)
        gb_blesse.refresh_from_db()
        self.assertEqual(gb_blesse.equipe_id, self.equipe.pk)

        # Tester qu'un attaquant dispensé/malade déclenche l'alerte même sans cliquer Analyser (via executer_analyse_equipes)
        att_malade = compte(Joueur, "att_mal@t.tn", poste="ATT", numero_maillot=19, statut="DISPENSE", equipe=self.equipe)
        res_maladie = executer_analyse_equipes(est_admin=True)
        al_att = [a for a in res_maladie["alertes"] if a["equipe_id"] == self.equipe.pk and a["code"] == "desequilibre-postes"]
        self.assertTrue(al_att)
        self.assertIn("blessé(s)/dispensé(s) sur cette période", al_att[0]["diagnostic"])
        att_malade.delete()
        gb_blesse.delete()

        # Président bloqué sur equipes:corriger
        self.client.force_login(self.pres)
        self.assertRedirects(
            self.client.get(url_corriger, {"retour": retour_alerte, "alerte_id": alerte_id}),
            reverse("equipes:mon_equipe"),
        )
        self.client.force_login(self.admin)

        # Formulaire complet modifier : soumettre sans aucune modification -> message rouge "Aucune modification détectée"
        joueurs_mod_11 = self.completer_joueurs([self.joueur.pk, gb.pk], total=11, prefix="ia_mod")
        self.client.post(
            reverse("equipes:modifier", args=[self.equipe.pk]),
            self.donnees(
                nom="Étoile Test",
                ville="Monastir",
                entraineur=self.coach.pk,
                staff=[self.staff.pk],
                scouts=[self.scout.pk],
                joueurs=joueurs_mod_11,
                logo=creer_image("logo_retour.png"),
            ),
        )
        self.equipe.refresh_from_db()
        self.assertEqual(self.equipe.ville, "Monastir")
        r_aucun_changement = self.client.post(
            reverse("equipes:modifier", args=[self.equipe.pk]),
            {
                "nom": self.equipe.nom,
                "ville": self.equipe.ville,
                "pays": self.equipe.pays,
                "niveau": self.equipe.niveau,
                "date_creation": str(self.equipe.date_creation),
                "description": self.equipe.description,
                "president": self.equipe.president_id,
                "entraineur": self.coach.pk,
                "staff": [self.staff.pk],
                "scouts": [self.scout.pk],
                "joueurs": joueurs_mod_11,
            },
        )
        self.assertEqual(r_aucun_changement.status_code, 200)
        self.assertContains(r_aucun_changement, "Aucune modification détectée")

        from .outils import valider_ville
        self.assertEqual(valider_ville("Tunisie", "Ben Guerdane"), "Ben Guerdane")
        self.assertEqual(valider_ville("Tunisie", "Le Bardo"), "Le Bardo")

    def test_api_villes_et_carte_formulaire(self):
        self.client.force_login(self.admin)
        url_api = reverse("equipes:api_villes")

        r_tn = self.client.get(url_api, {"pays": "tunisie"})
        self.assertEqual(r_tn.status_code, 200)
        data_tn = r_tn.json()
        self.assertEqual(data_tn["pays"], "Tunisie")
        self.assertIn("Tunis", data_tn["villes"])
        self.assertEqual(data_tn["villes"], sorted(data_tn["villes"]))

        r_vide = self.client.get(url_api, {"pays": "PaysInconnu"})
        self.assertEqual(r_vide.status_code, 200)
        self.assertEqual(r_vide.json()["villes"], [])

        for route in [reverse("equipes:creer"), reverse("equipes:modifier", args=[self.equipe.pk])]:
            r_form = self.client.get(route)
            self.assertEqual(r_form.status_code, 200)
            self.assertContains(r_form, "data-api-villes-url")
            self.assertContains(r_form, "eq-geo-map")
            self.assertContains(r_form, "leaflet")
            self.assertContains(r_form, "PAYS_VILLES_DATA")
            self.assertContains(r_form, 'data-min-select="11"')
            html = r_form.content.decode("utf-8")
            self.assertLess(html.index("eq-date-desc-row"), html.index('id="id_pays"'))
            self.assertLess(html.index('id="id_pays"'), html.index("eq-geo-map-wrap"))

    def test_president_isolation_alertes_notifications_recommandations(self):
        # Créer des alertes potentielles sur l'équipe du président ET sur une autre équipe + équipe fragile
        eq_fragile = Equipe.objects.create(
            nom="Fragile Isolation FC", ville="Gabès", pays="Tunisie", niveau="Amateur",
            date_creation=date(2016, 1, 1),
        )
        compte(Joueur, "att_bless@t.tn", poste="ATT", numero_maillot=29, equipe=self.equipe, statut="BLESSE")
        compte(Joueur, "def_bless@t.tn", poste="DEF", numero_maillot=28, equipe=self.equipe, statut="DISPENSE")
        compte(Joueur, "gb_autre_bless@t.tn", poste="GB", numero_maillot=31, equipe=self.autre, statut="BLESSE")

        # 1) Sur /equipes/ (liste générale), le Président ne doit déclencher AUCUNE alerte/notif/modale
        self.client.force_login(self.pres)
        r_liste = self.client.get(reverse("equipes:liste"))
        self.assertEqual(r_liste.status_code, 200)
        self.assertContains(r_liste, 'data-auto-alertes="false"')
        self.assertNotContains(r_liste, "eq-ia-alert-fab")
        self.assertNotContains(r_liste, "eq-alerte-modal")
        self.assertNotContains(r_liste, "eq-pres-alertes-root")

        r_ia_liste = self.client.get(
            reverse("equipes:analyse_ia"),
            {"mode": "liste"},
            headers={"x-requested-with": "XMLHttpRequest"},
        )
        self.assertEqual(r_ia_liste.status_code, 200)
        self.assertEqual(r_ia_liste.json()["alertes"], [])
        self.assertEqual(r_ia_liste.json()["stats_alertes"]["total"], 0)

        # 2) Appel direct à l'API analyse_ia par le Président : uniquement ses équipes (sans plafond à 3 sur ses alertes)
        r_ia_pres = self.client.get(reverse("equipes:analyse_ia"), headers={"x-requested-with": "XMLHttpRequest"})
        self.assertEqual(r_ia_pres.status_code, 200)
        data_pres = r_ia_pres.json()
        self.assertGreater(len(data_pres["alertes"]), 3)
        for al in data_pres["alertes"]:
            self.assertEqual(al["equipe_id"], self.equipe.pk)
            self.assertNotEqual(al["equipe_id"], self.autre.pk)
            self.assertNotEqual(al["equipe_id"], eq_fragile.pk)
            self.assertIsNone(al["edit_url"])

        # 3) Sur /equipes/mon-equipe/, pas de carte en ligne ni de mention "(3 max)", uniquement bouton Alertes + modale
        r_mon = self.client.get(reverse("equipes:mon_equipe"))
        self.assertEqual(r_mon.status_code, 200)
        self.assertContains(r_mon, "eq-pres-alertes-root")
        self.assertContains(r_mon, "eq-ia-alert-fab")
        self.assertContains(r_mon, "eq-alerte-modal")
        self.assertNotContains(r_mon, "eq-pres-alertes-card")
        self.assertNotContains(r_mon, "Plafonné à 3")
        self.assertNotContains(r_mon, "(3 max)")
        self.assertNotContains(r_mon, eq_fragile.nom)
        self.assertNotContains(r_mon, self.autre.nom)

        # 4) Fiche détail de SA propre équipe -> bouton Alertes + modale sans carte en ligne ; fiche AUTRE équipe -> rien
        r_det_self = self.client.get(reverse("equipes:detail", args=[self.equipe.pk]))
        self.assertContains(r_det_self, "eq-pres-alertes-root")
        self.assertContains(r_det_self, f'data-analyse-url="/equipes/api/analyse-ia/?equipe_id={self.equipe.pk}"')
        self.assertContains(r_det_self, "eq-ia-alert-fab")
        self.assertNotContains(r_det_self, "eq-pres-alertes-card")
        self.assertNotContains(r_det_self, "(3 max)")

        r_det_autre = self.client.get(reverse("equipes:detail", args=[self.autre.pk]))
        self.assertNotContains(r_det_autre, "eq-pres-alertes-root")
        self.assertNotContains(r_det_autre, "eq-ia-alert-fab")
        self.assertNotContains(r_det_autre, "eq-alerte-modal")

        # 5) Les 4 autres rôles ne reçoivent jamais d'alertes
        for acteur in (self.joueur, self.coach, self.staff, self.scout):
            self.client.force_login(acteur)
            r_act = self.client.get(reverse("equipes:mon_equipe"))
            self.assertNotContains(r_act, "eq-pres-alertes-root")
            self.assertNotContains(r_act, "eq-ia-alert-fab")
            r_act_det = self.client.get(reverse("equipes:detail", args=[self.equipe.pk]))
            self.assertNotContains(r_act_det, "eq-pres-alertes-root")
            self.assertNotContains(r_act_det, "eq-ia-alert-fab")

    def test_president_modification_son_equipe_uniquement_et_blocage_4_roles(self):
        # Président sur sa propre équipe : bouton visible + GET/POST modification autorisés
        self.client.force_login(self.pres)
        r_det_self = self.client.get(reverse("equipes:detail", args=[self.equipe.pk]))
        self.assertContains(r_det_self, "Modifier l'équipe")
        r_mon = self.client.get(reverse("equipes:mon_equipe"))
        self.assertContains(r_mon, "Modifier l'équipe")

        r_mod_get = self.client.get(reverse("equipes:modifier", args=[self.equipe.pk]))
        self.assertEqual(r_mod_get.status_code, 200)

        # Moins de 11 joueurs en modification -> refusé
        r_mod_ko = self.client.post(
            reverse("equipes:modifier", args=[self.equipe.pk]),
            {
                "nom": self.equipe.nom,
                "niveau": self.equipe.niveau,
                "pays": "Tunisie",
                "ville": "Monastir",
                "date_creation": str(self.equipe.date_creation),
                "description": "Tentative incomplète",
                "president": self.pres.pk,
                "entraineur": self.coach.pk,
                "staff": [self.staff.pk],
                "scouts": [self.scout.pk],
                "joueurs": [self.joueur.pk],
                "logo": creer_image("logo_pres_modif_ko.png"),
            },
        )
        self.assertEqual(r_mod_ko.status_code, 200)
        self.assertContains(r_mod_ko, "au moins 11 joueurs")

        # 11 joueurs en modification -> autorisé
        joueurs_pres_11 = self.completer_joueurs([self.joueur.pk], total=11, prefix="pres_mod")
        r_mod_post = self.client.post(
            reverse("equipes:modifier", args=[self.equipe.pk]),
            {
                "nom": self.equipe.nom,
                "niveau": self.equipe.niveau,
                "pays": "Tunisie",
                "ville": "Monastir",
                "date_creation": str(self.equipe.date_creation),
                "description": "Mise à jour par le président",
                "president": self.pres.pk,
                "entraineur": self.coach.pk,
                "staff": [self.staff.pk],
                "scouts": [self.scout.pk],
                "joueurs": joueurs_pres_11,
                "logo": creer_image("logo_pres_modif.png"),
            },
        )
        self.assertRedirects(r_mod_post, reverse("equipes:detail", args=[self.equipe.pk]))
        self.equipe.refresh_from_db()
        self.assertEqual(self.equipe.ville, "Monastir")

        # Président sur l'équipe d'un AUTRE président : pas de bouton + blocage serveur GET/POST
        r_det_autre = self.client.get(reverse("equipes:detail", args=[self.autre.pk]))
        self.assertNotContains(r_det_autre, "Modifier l&#x27;équipe")
        self.assertNotContains(r_det_autre, "Modifier l'équipe")
        self.assertRedirects(
            self.client.get(reverse("equipes:modifier", args=[self.autre.pk])),
            reverse("equipes:mon_equipe"),
        )
        self.assertRedirects(
            self.client.post(reverse("equipes:modifier", args=[self.autre.pk]), {"ville": "Sfax"}),
            reverse("equipes:mon_equipe"),
        )
        self.autre.refresh_from_db()
        self.assertEqual(self.autre.ville, "Tunis")

        # Les 4 autres rôles (Entraîneur, Joueur, Staff, Scout) restent en lecture seule + bloqués
        for acteur in (self.coach, self.joueur, self.staff, self.scout):
            self.client.force_login(acteur)
            r_m = self.client.get(reverse("equipes:mon_equipe"))
            self.assertNotContains(r_m, "Modifier l&#x27;équipe")
            self.assertNotContains(r_m, "Modifier l'équipe")
            r_d = self.client.get(reverse("equipes:detail", args=[self.equipe.pk]))
            self.assertNotContains(r_d, "Modifier l&#x27;équipe")
            self.assertNotContains(r_d, "Modifier l'équipe")
            self.assertRedirects(
                self.client.get(reverse("equipes:modifier", args=[self.equipe.pk])),
                reverse("equipes:mon_equipe"),
            )
            self.assertRedirects(
                self.client.post(reverse("equipes:modifier", args=[self.equipe.pk]), {"ville": "Sfax"}),
                reverse("equipes:mon_equipe"),
            )
        self.equipe.refresh_from_db()
        self.assertEqual(self.equipe.ville, "Monastir")

    def test_chatbot_ia_priorite_coach_simulation_appliquer_et_droits(self):
        import json

        # Préparer un entraîneur Gardiens (ordre alphabétique avant Principal) et un Principal libre
        coach_gb = compte(
            Entraineur, "coach_gb@t.tn",
            type=Entraineur.TypeEntraineur.GARDIENS,
            specialite=Entraineur.Specialite.GARDIENS,
        )
        coach_gb.prenom, coach_gb.nom = "Karim", "Ayari"
        coach_gb.save()

        coach_princ = compte(
            Entraineur, "coach_princ@t.tn",
            type=Entraineur.TypeEntraineur.PRINCIPAL,
        )
        coach_princ.prenom, coach_princ.nom = "Khaled", "Ben Yahia"
        coach_princ.save()

        pres_libre = compte(
            President, "pres_libre@t.tn", nationalite="Tunisienne",
            date_debut_presidence=date(2023, 1, 1), date_naissance=date(1979, 5, 10),
        )
        pres_libre.prenom, pres_libre.nom = "Moncef", "Kallel"
        pres_libre.save()

        eq_sans = Equipe.objects.create(
            nom="Aston Test", ville="Londres", pays="Angleterre", niveau="Pro", date_creation=date(1900, 1, 1),
        )
        gb_libre = compte(Joueur, "gb_chat@t.tn", poste="GB", numero_maillot=1, statut="DISPONIBLE")

        url_chat = reverse("equipes:chat_ia")
        url_apply = reverse("equipes:chat_ia_appliquer")

        # 1) HTML /equipes/ : Admin voit Alertes en haut + bouton icône IA seul + bouton Équipe + micro + filtre par nom + voix, PAS de PDF
        self.client.force_login(self.admin)
        r_adm = self.client.get(reverse("equipes:liste"))
        self.assertContains(r_adm, 'id="eq-chat-fab"')
        self.assertNotContains(r_adm, 'eq-chat-fab-txt')
        self.assertContains(r_adm, 'id="eq-chat-equipe-btn"')
        self.assertContains(r_adm, 'id="eq-chat-equipe-popover"')
        self.assertContains(r_adm, 'id="eq-chat-mic"')
        self.assertContains(r_adm, 'id="eq-chat-voice-status"')
        self.assertContains(r_adm, 'data-chat-intent="jumeau_tactique"')
        self.assertContains(r_adm, 'data-chat-intent="chemin_optimal"')
        self.assertContains(r_adm, 'id="eq-chat-drawer"')
        self.assertContains(r_adm, 'eq-ia-alert-top')
        self.assertNotContains(r_adm, 'id="eq-chat-equipe-select"')
        self.assertContains(r_adm, 'Rechercher une équipe par son nom')
        self.assertContains(r_adm, 'id="eq-alerte-search"')
        self.assertContains(r_adm, 'id="eq-alerte-voice-btn"')
        self.assertNotContains(r_adm, "Exporter en PDF")
        self.assertNotContains(r_adm, "Recommandations prioritaires")

        # Président et autres rôles : PAS de Chatbot IA ni d'accès API
        for acteur in (self.pres, self.joueur, self.coach, self.staff, self.scout):
            self.client.force_login(acteur)
            if acteur == self.pres:
                r_p = self.client.get(reverse("equipes:liste"))
                self.assertNotContains(r_p, 'id="eq-chat-fab"')
                self.assertNotContains(r_p, 'id="eq-chat-drawer"')
            self.assertEqual(
                self.client.post(
                    url_chat,
                    data=json.dumps({"equipe_id": eq_sans.pk, "message": "qui choisir"}),
                    content_type="application/json",
                    headers={"x-requested-with": "XMLHttpRequest"},
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    url_apply,
                    data=json.dumps({"equipe_id": eq_sans.pk, "action_type": "assign_president", "target_id": pres_libre.pk}),
                    content_type="application/json",
                    headers={"x-requested-with": "XMLHttpRequest"},
                ).status_code,
                403,
            )

        self.client.force_login(self.admin)

        # 2) Priorité d'entraîneur dans ia.py : Principal avant Gardiens
        analyse = executer_analyse_equipes(est_admin=True)
        al_coach = next(a for a in analyse["alertes"] if a["equipe_id"] == eq_sans.pk and a["code"] == "sans-entraineur")
        self.assertEqual(al_coach["recommandations"][0]["titre"], "Khaled Ben Yahia")

        # 3) Salutation simple : ne déverse pas de recommandations
        r_hi = self.client.post(
            url_chat,
            data=json.dumps({"equipe_id": eq_sans.pk, "message": "Bonjour"}),
            content_type="application/json",
        )
        self.assertEqual(r_hi.status_code, 200)
        d_hi = r_hi.json()
        self.assertTrue(d_hi["ok"])
        self.assertEqual(d_hi["actions"], [])

        # 4) Qui choisir (entraîneur) -> Principal en #1
        r_who = self.client.post(
            url_chat,
            data=json.dumps({"equipe_id": eq_sans.pk, "alerte_id": al_coach["id"], "intent": "qui_choisir", "message": "Qui choisir ?"}),
            content_type="application/json",
        )
        self.assertEqual(r_who.status_code, 200)
        d_who = r_who.json()
        self.assertEqual(d_who["actions"][0]["target_id"], coach_princ.pk)
        self.assertEqual(d_who["actions"][0]["delta_score"], 8.0)

        # 5) Autre choix avec exclude_ids -> propose le coach suivant sans modifier la base
        r_other = self.client.post(
            url_chat,
            data=json.dumps({
                "equipe_id": eq_sans.pk,
                "message": "Autre entraîneur ?",
                "exclude_ids": [f"assign_entraineur:{coach_princ.pk}"],
            }),
            content_type="application/json",
        )
        self.assertEqual(r_other.status_code, 200)
        self.assertTrue(all(a["target_id"] != coach_princ.pk for a in r_other.json()["actions"]))

        # 6) Simulation : ne modifie PAS la base et calcule avant -> après
        r_sim = self.client.post(
            url_chat,
            data=json.dumps({"equipe_id": eq_sans.pk, "intent": "simulation", "message": "Combien de points si j'ajoute un président ?"}),
            content_type="application/json",
        )
        d_sim = r_sim.json()
        self.assertEqual(d_sim["simulation"]["delta_score"], 7.0)
        eq_sans.refresh_from_db()
        self.assertIsNone(eq_sans.president_id)

        # 7) Plan d'action complet + Urgences globales
        r_plan = self.client.post(
            url_chat,
            data=json.dumps({"equipe_id": eq_sans.pk, "intent": "plan_action", "message": "Plan d'action complet"}),
            content_type="application/json",
        )
        self.assertGreaterEqual(len(r_plan.json()["actions"]), 3)
        self.assertGreater(r_plan.json()["simulation"]["delta_score"], 0)

        r_urg = self.client.post(
            url_chat,
            data=json.dumps({"intent": "urgences", "message": "Quelle équipe en premier ?"}),
            content_type="application/json",
        )
        self.assertTrue(any(e["equipe_id"] == eq_sans.pk for e in r_urg.json()["equipes_suggerees"]))

        # 7b) Questions générales SANS équipe sélectionnée + détection auto de 1 ou 2 équipes par leur nom
        r_gen_pres = self.client.post(
            url_chat,
            data=json.dumps({"message": "Combien d'équipes sans président ?"}),
            content_type="application/json",
        )
        self.assertEqual(r_gen_pres.status_code, 200)
        self.assertIn("Aston Test", r_gen_pres.json()["reply"])

        r_gen_best = self.client.post(
            url_chat,
            data=json.dumps({"message": "Quelle est la meilleure équipe ?"}),
            content_type="application/json",
        )
        self.assertEqual(r_gen_best.status_code, 200)
        self.assertIn("Top 5", r_gen_best.json()["reply"])

        r_gen_cmp = self.client.post(
            url_chat,
            data=json.dumps({"message": "Compare Étoile Test et Aston Test"}),
            content_type="application/json",
        )
        self.assertEqual(r_gen_cmp.status_code, 200)
        self.assertIn("Comparaison", r_gen_cmp.json()["reply"])
        self.assertIn("Étoile Test", r_gen_cmp.json()["reply"])
        self.assertIn("Aston Test", r_gen_cmp.json()["reply"])

        r_gen_auto = self.client.post(
            url_chat,
            data=json.dumps({"message": "Qui choisir pour Aston Test ?"}),
            content_type="application/json",
        )
        self.assertEqual(r_gen_auto.status_code, 200)
        self.assertTrue(r_gen_auto.json()["actions"])

        # 7c) Les 4 boutons rapides en mode général donnent 4 réponses DISTINCTES
        replies_4 = []
        for label, intent in [
            ("Quelle équipe en premier ?", "urgences"),
            ("Qui choisir ?", "qui_choisir"),
            ("Combien de points je gagne ?", "simulation"),
            ("Plan d'action complet", "plan_action"),
        ]:
            rq = self.client.post(
                url_chat,
                data=json.dumps({"intent": intent, "message": label}),
                content_type="application/json",
            )
            self.assertEqual(rq.status_code, 200)
            replies_4.append(rq.json()["reply"])
        self.assertEqual(len(set(replies_4)), 4)

        # 8) Appliquer les solutions (président, entraîneur, staff, scout, joueur) et vérifier la résolution en direct
        al_pres_id = f"eq-{eq_sans.pk}-sans-president"
        r_ap_pres = self.client.post(
            url_apply,
            data=json.dumps({
                "equipe_id": eq_sans.pk,
                "action_type": "assign_president",
                "target_id": pres_libre.pk,
                "alerte_id": al_pres_id,
            }),
            content_type="application/json",
        )
        self.assertEqual(r_ap_pres.status_code, 200)
        d_ap_pres = r_ap_pres.json()
        self.assertTrue(d_ap_pres["ok"])
        self.assertTrue(d_ap_pres["alerte_resolue"])
        self.assertEqual(d_ap_pres["delta_score"], 7.0)
        eq_sans.refresh_from_db()
        self.assertEqual(eq_sans.president_id, pres_libre.pk)

        r_ap_coach = self.client.post(
            url_apply,
            data=json.dumps({
                "equipe_id": eq_sans.pk,
                "action_type": "assign_entraineur",
                "target_id": coach_princ.pk,
                "alerte_id": al_coach["id"],
            }),
            content_type="application/json",
        )
        self.assertEqual(r_ap_coach.status_code, 200)
        self.assertTrue(r_ap_coach.json()["alerte_resolue"])
        coach_princ.refresh_from_db()
        self.assertEqual(coach_princ.equipe_id, eq_sans.pk)

        for action_type, target_id in [
            ("add_staff", self.staff.pk),
            ("add_scout", self.scout.pk),
            ("add_joueur", gb_libre.pk),
        ]:
            r_ap = self.client.post(
                url_apply,
                data=json.dumps({"equipe_id": eq_sans.pk, "action_type": action_type, "target_id": target_id}),
                content_type="application/json",
            )
            self.assertEqual(r_ap.status_code, 200)
            self.assertTrue(r_ap.json()["ok"])

        self.assertTrue(eq_sans.staff.filter(pk=self.staff.pk).exists())
        self.assertTrue(eq_sans.scouts.filter(pk=self.scout.pk).exists())
        gb_libre.refresh_from_db()
        self.assertEqual(gb_libre.equipe_id, eq_sans.pk)

        # Action invalide refusée
        r_bad = self.client.post(
            url_apply,
            data=json.dumps({"equipe_id": eq_sans.pk, "action_type": "delete_all", "target_id": 1}),
            content_type="application/json",
        )
        self.assertEqual(r_bad.status_code, 400)

    def test_ia_avancee_jumeau_tactique_et_chemin_optimal_milp(self):
        import json

        # Préparer 3 équipes avec des statistiques de match distinctes
        eq_cible = Equipe.objects.create(
            nom="Tactique FC", ville="Londres", pays="Angleterre", niveau="Pro", date_creation=date(1910, 1, 1),
        )
        comp = Competition.objects.create(
            nom="Coupe Tactique", type="Championnat",
            date_debut=date.today() - timedelta(days=20),
            date_fin=date.today() + timedelta(days=20),
        )
        comp.equipes.add(self.equipe, self.autre, eq_cible)
        m1 = Match.objects.create(
            competition=comp, equipe_domicile=self.equipe, equipe_exterieur=self.autre,
            date_heure=timezone.now() - timedelta(days=8),
            score_domicile=2, score_exterieur=1, statut=Match.Statut.TERMINE,
        )
        m2 = Match.objects.create(
            competition=comp, equipe_domicile=eq_cible, equipe_exterieur=self.autre,
            date_heure=timezone.now() - timedelta(days=4),
            score_domicile=1, score_exterieur=0, statut=Match.Statut.TERMINE,
        )
        # Étoile Test et Tactique FC ont un jeu de possession proche ; Autre a un style direct/agressif opposé
        StatistiqueMatch.objects.create(
            match=m1, equipe=self.equipe, possession=62, tirs=18, tirs_cadres=7,
            passes=620, passes_reussies=530, corners=8, fautes=9,
        )
        StatistiqueMatch.objects.create(
            match=m1, equipe=self.autre, possession=38, tirs=7, tirs_cadres=2,
            passes=310, passes_reussies=210, corners=2, fautes=18,
        )
        StatistiqueMatch.objects.create(
            match=m2, equipe=eq_cible, possession=60, tirs=16, tirs_cadres=6,
            passes=590, passes_reussies=500, corners=7, fautes=10,
        )
        StatistiqueMatch.objects.create(
            match=m2, equipe=self.autre, possession=40, tirs=8, tirs_cadres=3,
            passes=330, passes_reussies=220, corners=3, fautes=17,
        )
        EvenementMatch.objects.create(
            match=m1, equipe=self.equipe, type_evenement=EvenementMatch.TypeEvenement.BUT, minute=82,
        )

        # Ressources disponibles pour l'optimiseur MILP
        pres_milp = compte(
            President, "pres_milp@t.tn", nationalite="Tunisienne",
            date_debut_presidence=date(2022, 1, 1), date_naissance=date(1978, 4, 1),
        )
        coach_milp = compte(
            Entraineur, "coach_milp@t.tn", type=Entraineur.TypeEntraineur.PRINCIPAL,
        )
        scout_milp = compte(Scout, "scout_milp@t.tn", type="National")
        staff_milp = compte(Staff, "staff_milp@t.tn")

        self.client.force_login(self.admin)
        url_chat = reverse("equipes:chat_ia")
        url_apply = reverse("equipes:chat_ia_appliquer")

        # 1) Métier #4 Jumeau Tactique en mode équipe (détection auto + bouton intent)
        r_jum_eq = self.client.post(
            url_chat,
            data=json.dumps({"equipe_id": eq_cible.pk, "intent": "jumeau_tactique", "message": "Jumeau tactique"}),
            content_type="application/json",
        )
        self.assertEqual(r_jum_eq.status_code, 200)
        d_jum_eq = r_jum_eq.json()
        self.assertIn("Style tactique de **Tactique FC**", d_jum_eq["reply"])
        self.assertEqual(d_jum_eq["equipes_suggerees"][0]["equipe_id"], self.equipe.pk)

        # 2) Métier #4 en mode général (carte des styles + paire la plus jumelle)
        r_jum_gen = self.client.post(
            url_chat,
            data=json.dumps({"intent": "jumeau_tactique", "message": "Jumeau tactique"}),
            content_type="application/json",
        )
        self.assertEqual(r_jum_gen.status_code, 200)
        self.assertIn("Carte des styles de jeu IA", r_jum_gen.json()["reply"])
        self.assertIn("Paire la plus jumelle", r_jum_gen.json()["reply"])

        # 3) Métier #6 Chemin Optimal MILP en mode général
        r_opt_gen = self.client.post(
            url_chat,
            data=json.dumps({"intent": "chemin_optimal", "message": "Chemin optimal"}),
            content_type="application/json",
        )
        self.assertEqual(r_opt_gen.status_code, 200)
        self.assertIn("MILP", r_opt_gen.json()["reply"])
        self.assertTrue(r_opt_gen.json()["equipes_suggerees"])

        # 4) Métier #6 Chemin Optimal MILP sur Tactique FC + application en lot (Tout appliquer)
        r_opt_eq = self.client.post(
            url_chat,
            data=json.dumps({
                "message": "Donne-moi la meilleure combinaison pour passer en élite pour Tactique FC",
                "equipe_id": eq_cible.pk,
            }),
            content_type="application/json",
        )
        self.assertEqual(r_opt_eq.status_code, 200)
        d_opt = r_opt_eq.json()
        self.assertIn("Chemin optimal IA (**MILP**)", d_opt["reply"])
        self.assertGreaterEqual(len(d_opt["actions"]), 2)
        self.assertIsNotNone(d_opt["batch_actions"])
        self.assertGreater(d_opt["simulation"]["delta_score"], 0)

        # Appliquer tout le chemin optimal en 1 requête atomique
        r_batch = self.client.post(
            url_apply,
            data=json.dumps({
                "equipe_id": eq_cible.pk,
                "actions": d_opt["batch_actions"]["actions"],
            }),
            content_type="application/json",
        )
        self.assertEqual(r_batch.status_code, 200)
        d_batch = r_batch.json()
        self.assertTrue(d_batch["ok"])
        self.assertGreater(d_batch["score_apres"], d_batch["score_avant"])
        eq_cible.refresh_from_db()
        self.assertIsNotNone(eq_cible.president_id)
        self.assertTrue(hasattr(eq_cible, "entraineur") and eq_cible.entraineur is not None)
        self.assertTrue(eq_cible.staff.exists() or eq_cible.scouts.exists())

        # Sécurité : action invalide dans un lot -> 400
        r_batch_bad = self.client.post(
            url_apply,
            data=json.dumps({
                "equipe_id": eq_cible.pk,
                "actions": [{"action_type": "delete_all", "target_id": 1}],
            }),
            content_type="application/json",
        )
        self.assertEqual(r_batch_bad.status_code, 400)

        # Les variables créées restent propres dans le test en mémoire
        _ = (pres_milp, coach_milp, scout_milp, staff_milp)



