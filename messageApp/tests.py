"""Tests de la messagerie interne (accès, envoi, réponses, réactions, vus, non-lus, groupes)."""
import io
import json
import shutil
import tempfile
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Conversation, Message, ParticipantConversation, Presence, Reaction
from .services import creer_conversation, nb_conversations_non_lues

U = get_user_model()
MEDIA_TEST = tempfile.mkdtemp(prefix="yalla-messages-")


def creer(email, prenom, role="JOUEUR"):
    # Certains comptes (admin, president1…) sont déjà créés par les migrations de données
    existant = U.objects.filter(email=email).first()
    if existant:
        return existant
    return U.objects.create_user(email=email, password="motdepasse", prenom=prenom, nom="Test", role=role)


@override_settings(MEDIA_ROOT=MEDIA_TEST)
class MessagerieTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_TEST, ignore_errors=True)

    def setUp(self):
        cache.clear()  # le middleware de présence mémorise sa dernière écriture
        self.ali = creer("ali@yalla.tn", "Ali", "PRESIDENT")
        self.bea = creer("bea@yalla.tn", "Béa", "ENTRAINEUR")
        self.chris = creer("chris@yalla.tn", "Chris", "SCOUT")
        self.conv, _ = creer_conversation(self.ali, [self.bea])
        self.client.force_login(self.ali)

    # ------------------------------------------------------------ helpers
    def envoyer(self, conv, texte="Salut", **extra):
        return self.client.post(reverse("messagerie:api_envoyer", args=[conv.pk]), {"texte": texte, **extra})

    def detail(self, conv, **params):
        return self.client.get(reverse("messagerie:api_detail", args=[conv.pk]), params)

    # ------------------------------------------------------------ connexion et accès
    def test_connexion_requise(self):
        self.client.logout()
        r = self.client.get(reverse("messagerie:boite"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("comptes:connexion"), r["Location"])
        self.assertEqual(self.client.get(reverse("messagerie:api_conversations")).status_code, 401)
        self.assertEqual(self.envoyer(self.conv).status_code, 401)
        self.assertFalse(Message.objects.exists())

    def test_page_messages(self):
        r = self.client.get(reverse("messagerie:boite"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "config-messagerie")
        self.assertEqual(self.client.get(reverse("messagerie:conversation", args=[self.conv.pk])).status_code, 200)

    def test_acces_refuse_hors_membre(self):
        self.envoyer(self.conv, "Privé")
        self.client.force_login(self.chris)
        self.assertEqual(self.client.get(reverse("messagerie:conversation", args=[self.conv.pk])).status_code, 404)
        self.assertEqual(self.detail(self.conv).status_code, 404)
        self.assertEqual(self.envoyer(self.conv, "Intrus").status_code, 404)
        m = Message.objects.get()
        self.assertEqual(self.client.post(reverse("messagerie:api_reagir", args=[m.pk]), {"emoji": "👍"}).status_code, 404)
        self.assertEqual(self.client.post(reverse("messagerie:api_supprimer", args=[m.pk])).status_code, 404)
        liste = self.client.get(reverse("messagerie:api_conversations")).json()["conversations"]
        self.assertEqual(liste, [])
        self.assertEqual(Message.objects.count(), 1)

    def test_csrf_obligatoire(self):
        client = self.client_class(enforce_csrf_checks=True)
        client.force_login(self.ali)
        r = client.post(reverse("messagerie:api_envoyer", args=[self.conv.pk]), {"texte": "Sans jeton"})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Message.objects.exists())

    # ------------------------------------------------------------ envoi
    def test_envoi_message(self):
        r = self.envoyer(self.conv, "  Bonjour coach  ")
        self.assertEqual(r.status_code, 201)
        m = Message.objects.get()
        self.assertEqual((m.auteur, m.texte, m.conversation), (self.ali, "Bonjour coach", self.conv))
        self.assertTrue(r.json()["message"]["moi"])
        self.conv.refresh_from_db()
        self.assertEqual(self.conv.dernier_message_le, m.cree_le)

    def test_message_vide_refuse(self):
        self.assertEqual(self.envoyer(self.conv, "   ").status_code, 400)
        self.assertFalse(Message.objects.exists())

    def test_piece_jointe_protegee(self):
        image = SimpleUploadedFile("photo.png", b"\x89PNG\r\n\x1a\n" + b"0" * 64, content_type="image/png")
        r = self.client.post(reverse("messagerie:api_envoyer", args=[self.conv.pk]), {"texte": "", "fichier": image})
        self.assertEqual(r.status_code, 201)
        pj = r.json()["message"]["piece_jointe"]
        self.assertTrue(pj["image"])
        self.assertEqual(self.client.get(pj["url"]).status_code, 200)
        self.client.force_login(self.chris)
        self.assertEqual(self.client.get(pj["url"]).status_code, 404)

    # ------------------------------------------------------------ réponse, réaction, suppression
    def test_reponse_a_un_message(self):
        self.envoyer(self.conv, "Question ?")
        q = Message.objects.get()
        self.client.force_login(self.bea)
        r = self.envoyer(self.conv, "Réponse !", reponse_a=q.pk)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["message"]["reponse_a"]["id"], q.pk)
        self.assertEqual(Message.objects.get(texte="Réponse !").reponse_a, q)
        # Citer un message d'une autre conversation est refusé
        autre, _ = creer_conversation(self.bea, [self.chris])
        self.envoyer(autre, "Ailleurs")
        ailleurs = Message.objects.get(texte="Ailleurs")
        self.assertEqual(self.envoyer(self.conv, "Triche", reponse_a=ailleurs.pk).status_code, 400)

    def test_reaction_ajout_changement_retrait(self):
        self.envoyer(self.conv, "But !")
        m = Message.objects.get()
        url = reverse("messagerie:api_reagir", args=[m.pk])
        self.client.force_login(self.bea)
        r = self.client.post(url, {"emoji": "🔥"})
        self.assertEqual(r.json()["message"]["reactions"], [{"emoji": "🔥", "n": 1, "moi": True, "noms": ["Vous"]}])
        self.client.post(url, {"emoji": "❤️"})
        self.assertEqual(Reaction.objects.get().emoji, "❤️")  # une seule réaction par personne
        self.client.post(url, {"emoji": "❤️"})
        self.assertFalse(Reaction.objects.exists())  # même emoji : retirée
        self.assertEqual(self.client.post(url, {"emoji": "🍕"}).status_code, 400)

    def test_suppression_de_son_message_seulement(self):
        self.envoyer(self.conv, "Oups")
        m = Message.objects.get()
        url = reverse("messagerie:api_supprimer", args=[m.pk])
        self.client.force_login(self.bea)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.ali)
        r = self.client.post(url)
        self.assertTrue(r.json()["message"]["supprime"])
        m.refresh_from_db()
        self.assertTrue(m.supprime)
        self.assertEqual(m.texte, "")
        self.assertEqual(m.apercu(), "Message supprimé")

    # ------------------------------------------------------------ vus et non-lus
    def test_non_lus_et_vu(self):
        self.envoyer(self.conv, "Tu es dispo ?")
        self.envoyer(self.conv, "Pour la séance")
        self.assertEqual(nb_conversations_non_lues(self.bea), 1)
        self.client.force_login(self.bea)
        liste = self.client.get(reverse("messagerie:api_conversations")).json()
        self.assertEqual(liste["non_lus"], 1)
        self.assertEqual(liste["conversations"][0]["non_lus"], 2)
        # Ouvrir la conversation (fenêtre visible) la marque comme lue
        self.detail(self.conv, actif=1)
        self.assertEqual(nb_conversations_non_lues(self.bea), 0)
        # Ali voit que Béa a lu
        self.client.force_login(self.ali)
        lectures = self.detail(self.conv).json()["conversation"]["lectures"]
        dernier = Message.objects.order_by("-cree_le").first()
        self.assertGreaterEqual(lectures[0]["lu_le"], dernier.cree_le.isoformat())

    def test_sourdine_retire_du_badge(self):
        self.envoyer(self.conv, "Hello")
        self.client.force_login(self.bea)
        self.assertEqual(self.client.post(reverse("messagerie:api_sourdine", args=[self.conv.pk])).json(), {"sourdine": True})
        self.assertEqual(nb_conversations_non_lues(self.bea), 0)
        r = self.client.get(reverse("joueurs:liste"))
        self.assertContains(r, "data-badge-messages")

    def test_polling_depuis(self):
        self.envoyer(self.conv, "Un")
        depuis = self.detail(self.conv).json()["maintenant"]
        Message.objects.update(modifie_le=timezone.now() - timedelta(minutes=5))
        self.envoyer(self.conv, "Deux")
        messages = self.detail(self.conv, depuis=depuis).json()["messages"]
        self.assertEqual([m["texte"] for m in messages], ["Deux"])

    def test_ecrit_et_presence(self):
        self.client.post(reverse("messagerie:api_ecrit", args=[self.conv.pk]))
        self.client.force_login(self.bea)
        etat = self.detail(self.conv).json()["conversation"]
        self.assertEqual(etat["ecrit"], ["Ali"])
        self.assertTrue(Presence.objects.filter(utilisateur=self.bea).exists())
        ali = next(m for m in etat["membres"] if m["id"] == self.ali.pk)
        self.assertTrue(ali["en_ligne"])

    # ------------------------------------------------------------ nouvelles conversations et groupes
    def _nouvelle(self, membres, nom=""):
        return self.client.post(
            reverse("messagerie:api_nouvelle"), json.dumps({"membres": membres, "nom": nom}), content_type="application/json"
        )

    def test_conversation_privee_reutilisee(self):
        r = self._nouvelle([self.bea.pk])
        self.assertEqual(r.json()["id"], self.conv.pk)
        self.assertFalse(r.json()["cree"])
        self.assertEqual(Conversation.objects.count(), 1)

    def test_groupe(self):
        r = self._nouvelle([self.bea.pk, self.chris.pk], "Staff technique")
        self.assertTrue(r.json()["cree"])
        groupe = Conversation.objects.get(pk=r.json()["id"])
        self.assertTrue(groupe.est_groupe)
        self.assertEqual(groupe.nom, "Staff technique")
        self.assertEqual(groupe.participants.count(), 3)
        self.envoyer(groupe, "Réunion à 18h")
        for u in (self.bea, self.chris):
            self.client.force_login(u)
            conv = next(c for c in self.client.get(reverse("messagerie:api_conversations")).json()["conversations"] if c["id"] == groupe.pk)
            self.assertEqual(conv["titre"], "Staff technique")
            self.assertEqual(conv["non_lus"], 1)
        # Vu par : Béa et Chris lisent
        for u in (self.bea, self.chris):
            self.client.force_login(u)
            self.detail(groupe, actif=1)
        self.client.force_login(self.ali)
        lectures = self.detail(groupe).json()["conversation"]["lectures"]
        self.assertTrue(all(l["lu_le"] for l in lectures))

    def test_nouvelle_conversation_invalide(self):
        self.assertEqual(self._nouvelle([]).status_code, 400)
        self.assertEqual(self._nouvelle([self.ali.pk]).status_code, 400)
        self.assertEqual(self._nouvelle([999999]).status_code, 400)

    def test_recherche_utilisateurs(self):
        trouves = self.client.get(reverse("messagerie:api_utilisateurs"), {"q": "scout"}).json()["utilisateurs"]
        self.assertIn(self.chris.pk, [u["id"] for u in trouves])
        self.assertTrue(all(u["role"] == "Scout" for u in trouves))
        par_nom = self.client.get(reverse("messagerie:api_utilisateurs"), {"q": "Chris Test"}).json()["utilisateurs"]
        self.assertEqual([u["id"] for u in par_nom], [self.chris.pk])
        tous = [u["id"] for u in self.client.get(reverse("messagerie:api_utilisateurs")).json()["utilisateurs"]]
        self.assertNotIn(self.ali.pk, tous)

    # ------------------------------------------------------------ commande de démo
    def test_commande_remplir_messages(self):
        for email, prenom, role in [
            ("admin@yalla.tn", "Admin", "ADMIN"), ("president1@yalla.tn", "Hédi", "PRESIDENT"),
            ("entraineur1@yalla.tn", "Mehdi", "ENTRAINEUR"), ("staff1@yalla.tn", "Ines", "STAFF"),
            ("entraineur@devai.tn", "Nabil", "ENTRAINEUR"),
        ]:
            creer(email, prenom, role)
        call_command("remplir_messages", stdout=io.StringIO())
        self.assertTrue(Conversation.objects.filter(est_groupe=True, nom="Staff technique").exists())
        avant = Message.objects.count()
        call_command("remplir_messages", stdout=io.StringIO())
        self.assertEqual(Message.objects.count(), avant)  # relançable sans doublon
        self.assertTrue(ParticipantConversation.objects.filter(utilisateur__email="admin@yalla.tn").exists())
