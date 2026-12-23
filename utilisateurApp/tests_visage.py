"""Tests de la connexion par visage. Les visages sont simulés, sauf dans MoteurReelTests."""
import io
import tempfile
import time
from pathlib import Path
from unittest import mock, skipUnless

import numpy as np
from django.conf import settings
from django.core import mail
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from . import alertes, visage
from .models import AlerteVisage, EmpreinteVisage, Utilisateur
from .visage import Analyse, ErreurVisage

MOI, AUTRE = np.eye(128, dtype=np.float32)[:2]
FACE, GAUCHE, DROITE = Analyse(MOI, 0.0), Analyse(MOI, 0.5), Analyse(MOI, -0.5)
MDP = "Test2026!"


class CleTemporaire:
    """Les tests n'utilisent jamais la vraie clé, les vraies photos ni la vraie adresse mail."""

    reglages = {}

    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        for cible in (mock.patch.object(visage, "FICHIER_CLE", Path(dossier.name) / "cle"),
                      mock.patch.object(alertes, "DOSSIER", Path(dossier.name) / "photos"),
                      mock.patch.object(alertes, "config", side_effect=lambda nom, defaut="": self.reglages.get(nom, defaut)),
                      mock.patch.object(alertes, "en_arriere_plan", side_effect=lambda f, *a: f(*a)),
                      mock.patch.object(visage, "disponible", return_value=True)):
            cible.start()
            self.addCleanup(cible.stop)


class ConnexionVisageTests(CleTemporaire, TestCase):
    def setUp(self):
        super().setUp()
        self.user = self.compte("coach", "ENTRAINEUR")
        self.empreinte = EmpreinteVisage.objects.create(utilisateur=self.user, donnees=visage.chiffrer(MOI))

    def compte(self, nom, role, **extra):
        return Utilisateur.objects.create_user(f"{nom}@yalla.tn", MDP, prenom=nom, nom="Test", role=role, **extra)

    def debut(self, identifiant="coach", **extra):
        return self.client.post(reverse("comptes:visage_debut"), {"identifiant": identifiant, **extra}).json()

    def image(self, analyse):
        effet = {"side_effect": analyse} if isinstance(analyse, Exception) else {"return_value": analyse}
        with mock.patch.object(visage, "analyser", **effet):
            return self.client.post(reverse("comptes:visage_image"), {"image": SimpleUploadedFile("i.jpg", b"x")}).json()

    def gestes(self):
        return self.client.session["epreuve_visage"]["etapes"]

    def reussir(self):
        for etape in self.gestes():
            for analyse in ([FACE, FACE] if etape == "face" else [GAUCHE if etape == "gauche" else DROITE]):
                rep = self.image(analyse)
        return rep

    def connecte(self):
        return "_auth_user_id" in self.client.session

    def test_connexion_reussie(self):
        self.debut(next="/joueurs/")
        self.assertEqual(self.reussir(), {"etat": "ok", "url": "/joueurs/"})
        self.assertEqual(self.client.get("/joueurs/").wsgi_request.user.pk, self.user.pk)
        self.empreinte.refresh_from_db()
        self.assertEqual(self.empreinte.echecs, 0)

    def test_redirection_externe_ignoree(self):
        self.debut(next="https://pirate.tn/")
        self.assertNotIn("pirate", self.reussir()["url"])

    def test_autre_personne_refusee(self):
        self.debut()
        for _ in range(visage.ERREURS_MAX):
            rep = self.image(Analyse(AUTRE, 0.0))
        self.assertEqual(rep["etat"], "echec")
        self.assertFalse(self.connecte())
        self.assertEqual(self.image(FACE)["etat"], "echec")     # l'épreuve est fermée

    def intrus(self):
        self.debut()
        for _ in range(visage.ERREURS_MAX):
            self.image(Analyse(AUTRE, 0.0))

    def test_alerte_photo_et_mail(self):
        self.reglages = {"ALERTE_MAIL_EXPEDITEUR": "yalla@exemple.tn", "ALERTE_MAIL_MOT_DE_PASSE": "ab cd", "ALERTE_MAIL_DESTINATAIRE": "chef@exemple.tn"}
        self.intrus()
        alerte = AlerteVisage.objects.get()
        self.assertEqual((alerte.utilisateur, alerte.mail), (self.user, "ENVOYE"))
        self.assertNotEqual((alertes.DOSSIER / alerte.photo).read_bytes(), b"x")            # chiffrée sur le disque
        self.assertEqual(mail.outbox[0].to, ["chef@exemple.tn"])
        html = mail.outbox[0].alternatives[0][0]
        self.assertIn("cid:photo-alerte", html)
        self.assertIn("coach@yalla.tn", html)
        self.assertEqual(mail.outbox[0].attachments[0].get_payload(decode=True), b"x")
        self.assertIn("multipart/related", mail.outbox[0].message().as_string())
        self.assertIn("coach@yalla.tn", mail.outbox[0].body)

        photo, liste = reverse("comptes:alerte_photo", args=[alerte.pk]), reverse("comptes:alertes")
        for role in ("PRESIDENT", "ENTRAINEUR"):
            self.client.force_login(self.compte(role.lower(), role))
            self.assertEqual({self.client.get(u).status_code for u in (photo, liste)}, {302})
        self.client.force_login(self.compte("chef", "ADMIN"))
        self.assertContains(self.client.get(reverse("comptes:gestion")), "Alertes de visage")
        self.assertContains(self.client.get(liste), "Nouveau")
        self.assertNotContains(self.client.get(liste), "Nouveau")
        self.assertEqual(self.client.get(photo).content, b"x")
        self.client.post(reverse("comptes:alerte_effacer", args=[alerte.pk]))
        self.assertEqual((AlerteVisage.objects.count(), list(alertes.DOSSIER.iterdir())), (0, []))

    def test_popup_de_l_admin(self):
        url = reverse("comptes:alerte_nouvelle")
        with self.settings(DEBUG=True):
            call_command("alerte_visage_exemple", "coach@yalla.tn", stdout=io.StringIO())
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self.client.get(url).json(), {})                     # visiteur
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url).json(), {})
        self.assertNotContains(self.client.get(reverse("comptes:visage")), url)
        self.client.force_login(self.compte("chef", "ADMIN"))
        self.assertContains(self.client.get(reverse("comptes:gestion")), url)
        rep = self.client.get(url).json()
        self.assertIn("coach Test", rep["html"])
        self.assertIn("/photo/", rep["html"])
        self.assertContains(self.client.get(reverse("comptes:alertes")), "Alerte d'exemple")
        self.assertEqual(self.client.get(url).json(), {})                     # déjà lue

    def test_alerte_sans_mail_ou_mail_en_panne(self):
        self.intrus()
        self.reglages = {"ALERTE_MAIL_EXPEDITEUR": "a@b.tn", "ALERTE_MAIL_MOT_DE_PASSE": "x"}
        with mock.patch.object(alertes, "envoyer_mail", side_effect=OSError("panne")), self.assertLogs(alertes.logger):
            self.intrus()
        self.assertEqual(sorted(AlerteVisage.objects.values_list("mail", flat=True)), ["ECHEC", "NON_CONFIGURE"])

    def test_vieille_photo_effacee(self):
        self.intrus()
        with mock.patch.object(alertes.time, "time", return_value=time.time() + 8 * 86400):
            alertes.supprimer_vieilles_photos()
        self.assertIsNone(alertes.lire_photo(AlerteVisage.objects.get()))

    def test_photo_immobile_et_changement_de_personne(self):
        self.debut()
        for _ in range(12):
            self.assertEqual(self.image(FACE)["etat"], "encours")
        self.image(Analyse(AUTRE, 0.5 if self.gestes()[1] == "gauche" else -0.5))
        self.assertEqual(self.client.session["epreuve_visage"]["n"], 1)
        self.assertFalse(self.connecte())

    def test_mauvais_geste_refuse(self):
        self.debut()
        self.image(FACE), self.image(FACE)
        rep = self.image(DROITE if self.gestes()[1] == "gauche" else GAUCHE)
        self.assertEqual(rep["etat"], "echec")
        self.assertIn("mauvais côté", rep["message"])
        self.assertFalse(self.connecte())
        self.assertFalse(AlerteVisage.objects.exists())

    def test_trois_essais_puis_mot_de_passe(self):
        for _ in range(3):
            self.client.cookies.clear()                          # changer de navigateur ne redonne pas d'essai
            self.assertEqual(self.debut()["etat"], "encours")
        self.client.cookies.clear()
        self.assertEqual(self.debut()["etat"], "echec")
        self.client.post(reverse("comptes:connexion"), {"username": "coach", "password": MDP})
        self.client.post(reverse("comptes:deconnexion"))
        self.assertEqual(self.debut()["etat"], "encours")

    def test_temps_ecoule_et_image_inutilisable(self):
        self.debut()
        self.assertEqual(self.image(ErreurVisage("Approche-toi."))["consigne"], "Approche-toi.")
        self.image(FACE), self.image(FACE)
        self.assertIn("Tourne la tête", self.image(ErreurVisage("Approche-toi."))["consigne"])
        with mock.patch.object(visage.time, "time", return_value=time.time() + visage.DUREE_MAX + 1):
            self.assertEqual(self.image(FACE)["etat"], "echec")

    def test_comptes_exclus_meme_message(self):
        for nom, role, extra in (("chef", "ADMIN", {}), ("technicien", "STAFF", {"is_staff": True}), ("parti", "JOUEUR", {"is_active": False})):
            EmpreinteVisage.objects.create(utilisateur=self.compte(nom, role, **extra), donnees=visage.chiffrer(MOI))
        self.compte("sansvisage", "JOUEUR")
        reponses = {str(self.debut(n)) for n in ("chef", "technicien", "parti", "sansvisage", "inconnu", "")}
        self.assertEqual(len(reponses), 1)
        self.assertIn("mot de passe", reponses.pop())

    def test_suspendu_pendant_l_epreuve(self):
        self.debut()
        Utilisateur.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertEqual(self.image(FACE)["etat"], "echec")

    def test_cle_perdue(self):
        visage.FICHIER_CLE.unlink()
        self.assertEqual(self.debut()["etat"], "echec")

    def test_bouton_masque_si_non_installe(self):
        self.assertContains(self.client.get(reverse("comptes:connexion")), 'id="vs-ouvrir"')
        with mock.patch.object(visage, "disponible", return_value=False):
            self.assertNotContains(self.client.get(reverse("comptes:connexion")), 'id="vs-ouvrir"')


class ActivationVisageTests(CleTemporaire, TestCase):
    def setUp(self):
        super().setUp()
        self.user = Utilisateur.objects.create_user("j@yalla.tn", MDP, prenom="J", nom="T", role="JOUEUR")
        self.client.force_login(self.user)

    def activer(self, analyses, **donnees):
        images = [SimpleUploadedFile(f"{i}.jpg", b"x") for i in range(len(analyses))]
        with mock.patch.object(visage, "analyser", side_effect=analyses):
            return self.client.post(reverse("comptes:visage_activer"), {"password": MDP, "accord": "oui", "images": images, **donnees}).json()

    def test_activer_puis_effacer(self):
        self.assertEqual(self.activer([FACE] * 5)["etat"], "ok")
        donnees = bytes(self.user.empreinte_visage.donnees)
        self.assertNotIn(MOI.tobytes(), donnees)
        np.testing.assert_allclose(visage.dechiffrer(donnees), MOI)
        self.assertContains(self.client.get(reverse("comptes:visage")), "Effacer mon empreinte")
        self.client.post(reverse("comptes:visage_desactiver"))
        self.assertFalse(EmpreinteVisage.objects.exists())

    def test_refus(self):
        cas = [({"accord": ""}, [FACE] * 5), ({"password": "faux"}, [FACE] * 5), ({}, [FACE] * 3), ({}, [GAUCHE] * 6),
               ({}, [FACE, FACE, FACE] + [Analyse(-MOI, 0.0)] * 2)]
        for donnees, analyses in cas:
            self.assertEqual(self.activer(analyses, **donnees)["etat"], "echec")
        self.assertFalse(EmpreinteVisage.objects.exists())

    def test_admin_exclu(self):
        self.client.force_login(Utilisateur.objects.create_user("a@yalla.tn", MDP, prenom="A", nom="T", role="ADMIN"))
        self.assertEqual(self.client.get(reverse("comptes:visage")).status_code, 302)
        self.assertEqual(self.activer([FACE] * 5)["etat"], "echec")


@skipUnless(visage.disponible(), "modèles non installés")
class MoteurReelTests(SimpleTestCase):
    def test_visage_trouve_et_images_piegees(self):
        photo = (settings.BASE_DIR / "static/stade/footballeurs/tete1.jpg").read_bytes()
        import cv2

        image = cv2.resize(cv2.imdecode(np.frombuffer(photo, np.uint8), 1), (640, 640))
        jpg = lambda im: SimpleUploadedFile("i.jpg", cv2.imencode(".jpg", im)[1].tobytes())
        a, b = visage.analyser(jpg(image)), visage.analyser(jpg(cv2.convertScaleAbs(image, alpha=0.7)))
        self.assertGreater(float(a.vecteur @ b.vecteur), 0.9)
        fond = np.zeros((640, 960, 3), np.uint8)
        fond[:, :640], fond[:240, 700:940] = image, cv2.resize(image, (240, 240))
        self.assertGreater(float(visage.analyser(jpg(fond)).vecteur @ a.vecteur), 0.9)     # passant au fond
        for mauvais in (SimpleUploadedFile("i.jpg", b"pas une image"), jpg(np.zeros((400, 400, 3), np.uint8)),
                        jpg(np.zeros((2000, 2000, 3), np.uint8)), jpg(np.hstack([image, image]))):
            with self.assertRaises(ErreurVisage):
                visage.analyser(mauvais)
