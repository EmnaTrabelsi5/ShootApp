import io
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from equipeApp.models import Equipe

from .models import Joueur


def image_png(taille_octets=0):
    """Petite image PNG valide, éventuellement grossie jusqu'à taille_octets."""
    tampon = io.BytesIO()
    Image.new("RGB", (4, 4), "green").save(tampon, "PNG")
    contenu = tampon.getvalue()
    if taille_octets > len(contenu):
        contenu += b"\0" * (taille_octets - len(contenu))
    return SimpleUploadedFile("photo.png", contenu, content_type="image/png")


def il_y_a(ans, jours=0):
    aujourdhui = date.today()
    try:
        d = aujourdhui.replace(year=aujourdhui.year - ans)
    except ValueError:  # 29 février
        d = aujourdhui.replace(year=aujourdhui.year - ans, day=28)
    return d - timedelta(days=jours)


class VestiaireTests(TestCase):
    def setUp(self):
        self.president = get_user_model().objects.create_user(
            email="pres.test@yalla.tn", password="motdepasse", prenom="Hédi", nom="Test", role="PRESIDENT"
        )
        self.client.force_login(self.president)
        self.equipe = Equipe.objects.create(nom="YALLA FC", ville="Tunis")
        self.joueur = Joueur.objects.create(
            nom="Ben Ali", prenom="Sami", email="sami@club.tn", poste=Joueur.Poste.MILIEU,
            numero_maillot=8, equipe=self.equipe, date_naissance=date(2000, 1, 1),
        )

    def donnees(self, **extra):
        data = {
            "poste": "ATT", "statut": "DISPONIBLE", "prenom": "Youssef", "nom": "Msakni",
            "email": "youssef@club.tn", "numero_maillot": 7, "equipe": self.equipe.pk,
        }
        data.update(extra)
        return {k: v for k, v in data.items() if v is not None}

    def ajouter(self, **extra):
        return self.client.post(reverse("joueurs:ajouter"), self.donnees(**extra))

    def assertRefuse(self, reponse, champ, extrait):
        self.assertEqual(reponse.status_code, 400)
        erreurs = reponse.context["form"].errors
        self.assertIn(champ, erreurs, erreurs)
        self.assertIn(extrait, " ".join(erreurs[champ]))

    # ------------------------------------------------------------ pages existantes
    def test_liste_affiche_les_joueurs(self):
        r = self.client.get(reverse("joueurs:liste"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Ben Ali")
        self.assertContains(r, "Vestiaire")
        self.assertContains(r, 'id="numeros-pris"')

    def test_connexion_requise(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("joueurs:liste")).status_code, 302)
        self.assertEqual(self.ajouter().status_code, 302)
        self.assertFalse(Joueur.objects.filter(email="youssef@club.tn").exists())

    def test_filtre_poste_et_recherche(self):
        r = self.client.get(reverse("joueurs:liste"), {"poste": "ATT"})
        self.assertFalse([j for j in r.context["joueurs"] if j.visible and j.equipe_id == self.equipe.pk])
        r = self.client.get(reverse("joueurs:liste"), {"q": "sami ben"})
        self.assertEqual([j.pk for j in r.context["joueurs"] if j.visible], [self.joueur.pk])

    def test_ajout(self):
        r = self.ajouter(telephone="22 123 456")
        self.assertEqual(r.status_code, 302)
        j = Joueur.objects.get(email="youssef@club.tn")
        self.assertEqual(j.role, "JOUEUR")
        self.assertFalse(j.has_usable_password())
        self.assertEqual(j.telephone, "+216 22 123 456")

    def test_modification(self):
        url = reverse("joueurs:modifier", args=[self.joueur.pk])
        self.assertContains(self.client.get(url), "Modifier Sami Ben Ali")
        r = self.client.post(url, self.donnees(
            email="sami@club.tn", prenom="Sami", nom="Ben Ali", numero_maillot=8, statut="BLESSE", poste="MIL"))
        self.assertEqual(r.status_code, 302)
        self.joueur.refresh_from_db()
        self.assertEqual(self.joueur.statut, "BLESSE")

    def test_suppression(self):
        url = reverse("joueurs:supprimer", args=[self.joueur.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        r = self.client.post(url)
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Joueur.objects.filter(pk=self.joueur.pk).exists())

    def test_role_joueur_ne_peut_pas_ajouter(self):
        self.client.force_login(self.joueur)
        self.assertEqual(self.ajouter().status_code, 302)
        self.assertFalse(Joueur.objects.filter(email="youssef@club.tn").exists())

    # ------------------------------------------------------------ liste « Effectif »
    def test_liste_effectif_rendu(self):
        r = self.client.get(reverse("joueurs:liste"))
        self.assertContains(r, 'id="ef-table"')
        self.assertContains(r, 'id="joueur-%d"' % self.joueur.pk)
        self.assertContains(r, 'data-open-locker="%d"' % self.joueur.pk)  # bouton « i » -> fiche
        self.assertContains(r, 'class="ef-sel"')  # cases à cocher pour le président
        self.assertContains(r, 'id="confirm-multi"')
        self.assertContains(r, reverse("joueurs:supprimer_selection"))
        self.assertContains(r, "<option value=\"%d\">YALLA FC</option>" % self.equipe.pk, html=True)

    def test_liste_effectif_sans_cases_pour_un_joueur(self):
        self.client.force_login(self.joueur)
        r = self.client.get(reverse("joueurs:liste"))
        self.assertContains(r, 'id="ef-table"')
        self.assertNotContains(r, 'class="ef-sel"')
        self.assertNotContains(r, 'id="ef-bar"')
        self.assertNotContains(r, 'id="confirm-multi"')

    def test_liste_effectif_filtres_et_tri_serveur(self):
        autre = Equipe.objects.create(nom="Autre FC", ville="Sfax")
        zed = Joueur.objects.create(nom="Zed", prenom="Ali", email="zed@club.tn", poste="ATT", numero_maillot=9, equipe=autre)
        abid = Joueur.objects.create(nom="Abid", prenom="Omar", email="abid@club.tn", poste="DEF", numero_maillot=4, equipe=self.equipe)
        libre = Joueur.objects.create(nom="Libre", prenom="Sans", email="libre@club.tn", poste="MIL", numero_maillot=77)
        miens = {self.joueur.pk, zed.pk, abid.pk, libre.pk}  # la base de test contient aussi des joueurs de démo

        def liste(**params):
            return [j for j in self.client.get(reverse("joueurs:liste"), params).context["effectif"] if j.pk in miens]

        self.assertEqual([j.nom for j in liste(equipe=autre.pk) if j.visible], ["Zed"])
        self.assertEqual([j.nom for j in liste(equipe="aucune") if j.visible], ["Libre"])
        self.assertEqual([j.nom for j in liste(tri="nom")], ["Abid", "Ben Ali", "Libre", "Zed"])
        self.assertEqual([j.numero_maillot for j in liste(tri="-numero")], [77, 9, 8, 4])
        r = self.client.get(reverse("joueurs:liste"), {"tri": "nimporte"})
        self.assertEqual(r.context["tri_actif"], "")

    # ------------------------------------------------------------ suppression multiple
    def creer_joueurs(self, n):
        return [Joueur.objects.create(nom=f"Lot{i}", prenom="Test", email=f"lot{i}@club.tn", poste="DEF",
                                      numero_maillot=20 + i, equipe=self.equipe) for i in range(n)]

    def test_suppression_multiple(self):
        lot = self.creer_joueurs(3)
        url = reverse("joueurs:supprimer_selection")
        r = self.client.post(url, {"ids": [j.pk for j in lot], "retour": "?poste=DEF&tri=-nom"})
        self.assertRedirects(r, reverse("joueurs:liste") + "?poste=DEF&tri=-nom#effectif", fetch_redirect_response=False)
        self.assertFalse(Joueur.objects.filter(pk__in=[j.pk for j in lot]).exists())
        self.assertFalse(get_user_model().objects.filter(pk__in=[j.pk for j in lot]).exists())
        self.assertTrue(Joueur.objects.filter(pk=self.joueur.pk).exists())
        suivante = self.client.get(r.url)
        self.assertContains(suivante, "3 joueurs supprimés")

    def test_suppression_multiple_ignore_les_ids_invalides(self):
        lot = self.creer_joueurs(2)
        r = self.client.post(reverse("joueurs:supprimer_selection"),
                             {"ids": [lot[0].pk, 999999, "abc", "", "-3", self.president.pk]})
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Joueur.objects.filter(pk=lot[0].pk).exists())
        self.assertTrue(Joueur.objects.filter(pk=lot[1].pk).exists())
        # l'identifiant du président n'est pas un joueur : il n'est pas supprimé
        self.assertTrue(get_user_model().objects.filter(pk=self.president.pk).exists())
        self.assertContains(self.client.get(r.url), "1 joueur supprimé")

    def test_suppression_multiple_vide(self):
        r = self.client.post(reverse("joueurs:supprimer_selection"), {"ids": []})
        self.assertEqual(r.status_code, 302)
        self.assertContains(self.client.get(r.url), "Aucun joueur supprimé")

    def test_suppression_multiple_retour_vers_autre_site_refuse(self):
        lot = self.creer_joueurs(1)
        for retour in ("//evil.example/", "https://evil.example/", "?q=a\r\nLocation: x", "/admin/"):
            r = self.client.post(reverse("joueurs:supprimer_selection"), {"ids": [lot[0].pk], "retour": retour})
            self.assertEqual(r.url, reverse("joueurs:liste") + "#effectif")

    def test_suppression_multiple_get_refuse(self):
        lot = self.creer_joueurs(1)
        r = self.client.get(reverse("joueurs:supprimer_selection"), {"ids": [lot[0].pk]})
        self.assertEqual(r.status_code, 405)
        self.assertTrue(Joueur.objects.filter(pk=lot[0].pk).exists())

    def test_suppression_multiple_connexion_requise(self):
        lot = self.creer_joueurs(1)
        self.client.logout()
        r = self.client.post(reverse("joueurs:supprimer_selection"), {"ids": [lot[0].pk]})
        self.assertEqual(r.status_code, 302)
        self.assertIn("next=", r.url)
        self.assertTrue(Joueur.objects.filter(pk=lot[0].pk).exists())

    def test_suppression_multiple_refusee_au_role_joueur(self):
        lot = self.creer_joueurs(2)
        self.client.force_login(self.joueur)
        r = self.client.post(reverse("joueurs:supprimer_selection"), {"ids": [j.pk for j in lot]})
        self.assertRedirects(r, reverse("joueurs:liste"), fetch_redirect_response=False)
        self.assertEqual(Joueur.objects.filter(pk__in=[j.pk for j in lot]).count(), 2)

    def test_suppression_multiple_csrf(self):
        from django.test import Client
        lot = self.creer_joueurs(1)
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.president)
        r = c.post(reverse("joueurs:supprimer_selection"), {"ids": [lot[0].pk]})
        self.assertEqual(r.status_code, 403)
        self.assertTrue(Joueur.objects.filter(pk=lot[0].pk).exists())

    # ------------------------------------------------------------ numéro de maillot
    def test_ajout_numero_deja_pris(self):
        r = self.ajouter(numero_maillot=8)
        self.assertEqual(r.status_code, 400)
        self.assertContains(r, "Le numéro 8 est déjà porté par Sami Ben Ali", status_code=400)
        self.assertContains(r, "Numéros libres : 1, 2, 3, 4, 5, 6, 7, 9", status_code=400)
        self.assertFalse(Joueur.objects.filter(email="youssef@club.tn").exists())

    def test_formulaire_reste_ouvert_avec_les_valeurs(self):
        r = self.ajouter(numero_maillot=8, nationalite="Tunisienne")
        self.assertTrue(r.context["form_ouvert"])
        self.assertContains(r, 'value="Youssef"', status_code=400)
        self.assertContains(r, 'value="Tunisienne"', status_code=400)
        self.assertContains(r, "has-error", status_code=400)

    def test_meme_numero_dans_une_autre_equipe_accepte(self):
        autre = Equipe.objects.create(nom="Autre FC", ville="Sfax")
        self.assertEqual(self.ajouter(numero_maillot=8, equipe=autre.pk).status_code, 302)

    def test_numero_unique_parmi_les_joueurs_sans_equipe(self):
        Joueur.objects.create(nom="Libre", prenom="Karim", email="karim@club.tn", poste="DEF", numero_maillot=23)
        r = self.ajouter(numero_maillot=23, equipe="")
        self.assertRefuse(r, "numero_maillot", "déjà porté par Karim Libre (joueurs sans équipe)")
        # La base refuse aussi le doublon (contrainte numero_maillot_unique_sans_equipe)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Joueur.objects.create(nom="Double", prenom="Ali", email="ali@club.tn", poste="DEF", numero_maillot=23)

    def test_modification_garde_son_numero(self):
        url = reverse("joueurs:modifier", args=[self.joueur.pk])
        r = self.client.post(url, self.donnees(email="sami@club.tn", prenom="Sami", nom="Ben Ali", numero_maillot=8))
        self.assertEqual(r.status_code, 302)

    def test_modification_vers_un_numero_pris_refusee(self):
        Joueur.objects.create(nom="Msakni", prenom="Youssef", email="y@club.tn", poste="ATT", numero_maillot=10, equipe=self.equipe)
        url = reverse("joueurs:modifier", args=[self.joueur.pk])
        r = self.client.post(url, self.donnees(email="sami@club.tn", prenom="Sami", nom="Ben Ali", numero_maillot=10))
        self.assertRefuse(r, "numero_maillot", "Le numéro 10 est déjà porté par Youssef Msakni")
        self.joueur.refresh_from_db()
        self.assertEqual(self.joueur.numero_maillot, 8)

    def test_numero_obligatoire_et_entre_1_et_99(self):
        self.assertRefuse(self.ajouter(numero_maillot=""), "numero_maillot", "obligatoire")
        self.assertRefuse(self.ajouter(numero_maillot=0), "numero_maillot", "entre 1 et 99")
        self.assertRefuse(self.ajouter(numero_maillot=100), "numero_maillot", "entre 1 et 99")
        self.assertRefuse(self.ajouter(numero_maillot="7.5"), "numero_maillot", "nombre entier")

    # ------------------------------------------------------------ identité
    def test_prenom_et_nom(self):
        self.assertRefuse(self.ajouter(prenom=""), "prenom", "obligatoire")
        self.assertRefuse(self.ajouter(prenom="Y"), "prenom", "entre 2 et 50")
        self.assertRefuse(self.ajouter(nom="M" * 51), "nom", "entre 2 et 50")
        self.assertRefuse(self.ajouter(prenom="Y0ussef"), "prenom", "que des lettres")
        self.assertRefuse(self.ajouter(nom="Msakni!"), "nom", "que des lettres")
        r = self.ajouter(prenom="  Jean-Éric ", nom="d'Almeida  Ben  Ali")
        self.assertEqual(r.status_code, 302)
        j = Joueur.objects.get(email="youssef@club.tn")
        self.assertEqual((j.prenom, j.nom), ("Jean-Éric", "d'Almeida Ben Ali"))

    def test_email(self):
        self.assertRefuse(self.ajouter(email=""), "email", "obligatoire")
        self.assertRefuse(self.ajouter(email="pas-un-mail"), "email", "adresse e-mail valide")
        self.assertRefuse(self.ajouter(email="SAMI@club.tn"), "email", "déjà utilisé par Sami Ben Ali")
        # Aussi contre les autres comptes (président, staff…)
        self.assertRefuse(self.ajouter(email="pres.test@yalla.tn"), "email", "déjà utilisé par Hédi Test")

    def test_telephone(self):
        self.assertRefuse(self.ajouter(telephone="1234"), "telephone", "8 chiffres")
        self.assertRefuse(self.ajouter(telephone="+33 6 12 34 56 78"), "telephone", "8 chiffres")
        self.assertEqual(self.ajouter(telephone="+21698765432").status_code, 302)
        self.assertEqual(Joueur.objects.get(email="youssef@club.tn").telephone, "+216 98 765 432")

    def test_date_de_naissance(self):
        demain = date.today() + timedelta(days=1)
        self.assertRefuse(self.ajouter(date_naissance=demain.isoformat()), "date_naissance", "dans le futur")
        self.assertRefuse(self.ajouter(date_naissance=il_y_a(14).isoformat()), "date_naissance", "entre 15 et 45 ans")
        self.assertRefuse(self.ajouter(date_naissance=il_y_a(46).isoformat()), "date_naissance", "entre 15 et 45 ans")
        self.assertEqual(self.ajouter(date_naissance=il_y_a(15).isoformat()).status_code, 302)

    # ------------------------------------------------------------ profil sportif
    def test_taille_et_poids(self):
        self.assertRefuse(self.ajouter(taille_cm=139), "taille_cm", "entre 140 et 220")
        self.assertRefuse(self.ajouter(taille_cm=221), "taille_cm", "entre 140 et 220")
        self.assertRefuse(self.ajouter(poids_kg=39.9), "poids_kg", "entre 40 et 130")
        self.assertRefuse(self.ajouter(poids_kg=131), "poids_kg", "entre 40 et 130")
        self.assertEqual(self.ajouter(taille_cm=182, poids_kg=76.5).status_code, 302)

    def test_choix_poste_statut_pied(self):
        self.assertRefuse(self.ajouter(poste="GOAL"), "poste", "Poste inconnu")
        self.assertRefuse(self.ajouter(statut="EN_FORME"), "statut", "Statut inconnu")
        self.assertRefuse(self.ajouter(pied_fort="TETE"), "pied_fort", "Pied fort inconnu")

    def test_photo(self):
        self.assertRefuse(self.ajouter(photo=SimpleUploadedFile("cv.pdf", b"%PDF-1.4", content_type="application/pdf")),
                          "photo", "image valide")
        self.assertRefuse(self.ajouter(photo=image_png(5 * 1024 * 1024 + 1)), "photo", "5 Mo")
