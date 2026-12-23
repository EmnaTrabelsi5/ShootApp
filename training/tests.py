import json

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class IntegrationShootAppTests(TestCase):
    """Le module Séances est bien branché dans ShootApp."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="coach@yalla.tn", password="motdepasse123", nom="Test", prenom="Coach", role="ENTRAINEUR")

    def test_connexion_obligatoire(self):
        r = self.client.get(reverse("seances:planning"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("comptes:connexion"), r["Location"])

    def test_page_dans_le_gabarit_shootapp(self):
        self.client.force_login(self.user)
        r = self.client.get(reverse("seances:planning"))
        self.assertEqual(r.status_code, 200)
        self.assertTemplateUsed(r, "base.html")
        html = r.content.decode()
        self.assertIn('class="seances"', html)
        # l'entrée « Séances » du rail est un vrai lien, active, sans badge « Bientôt »
        self.assertIn(f'href="{reverse("seances:planning")}" class="rail-link active"', html)
        self.assertNotIn("<span>Séances</span><em>Bientôt</em>", html)
        self.assertRegex(
            html,
            rf'<a\b(?=[^>]*href="{reverse("scoutApp:scout-list")}")(?=[^>]*class="rail-link(?: active)?\s*")[^>]*>',
        )
        self.assertNotIn('data-tip="Scouts : bientôt"', html)

    def test_tableau_tactique_enregistre(self):
        self.client.force_login(self.user)
        r = self.client.post(reverse("seances:tableau"), json.dumps({"positions": {"p1": [10, 50]}}),
                             content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["positions"], {"p1": [10.0, 50.0]})

    def test_planifier_refuse_donnees_invalides(self):
        self.client.force_login(self.user)
        r = self.client.post(reverse("seances:planifier"), {})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.json()["ok"])

    def test_repos_titre_date_description(self):
        from datetime import date, time, timedelta
        from .models import Seance
        self.client.force_login(self.user)
        jour = date.today() + timedelta(days=3)
        infos = {"type_seance": "REPOS", "titre": "Repos actif", "date": jour.isoformat(), "description": "Marche"}
        self.assertEqual(self.client.post(reverse("seances:planifier"), infos).status_code, 200)
        s = Seance.objects.get()
        self.assertEqual((s.objectif, s.heure_debut, s.terrain, s.rpe, s.joueurs_ids), ("RECUPERATION", None, "", 2.0, []))
        url = reverse("seances:seance_detail", args=[s.pk])
        self.assertEqual(self.client.post(url, {**infos, "titre": "Jour off"}).status_code, 200)
        s.refresh_from_db()
        self.assertEqual(s.titre, "Jour off")
        # une séance avec des joueurs ne se transforme pas en repos
        e = Seance.objects.create(date=jour, heure_debut=time(10), heure_fin=time(11), titre="Pressing")
        r = self.client.post(reverse("seances:seance_detail", args=[e.pk]), {**infos, "titre": "Autre"})
        self.assertEqual(list(r.json()["errors"]), ["type_seance"])


class JoueursReelsTests(TestCase):
    """La convocation lit les joueurs du module joueurApp (lecture seule)."""

    def test_get_joueurs_lit_joueurApp(self):
        from joueurApp.models import Joueur as JoueurModel
        from .joueurs import get_joueurs

        avant = JoueurModel.objects.count()
        avant_actifs = JoueurModel.objects.filter(is_active=True).count()
        JoueurModel.objects.create(email="g@yalla.tn", nom="Haddad", prenom="Karim", poste="GB",
                                   numero_maillot=1, statut="BLESSE")
        JoueurModel.objects.create(email="a@yalla.tn", nom="Sassi", prenom="Ali", poste="ATT",
                                   numero_maillot=9, is_active=False)
        joueurs = get_joueurs()
        self.assertEqual(len(joueurs), avant_actifs + 1)   # le joueur inactif est ignoré
        self.assertNotIn("Sassi", [x.nom for x in joueurs])
        j = next(x for x in joueurs if x.nom == "Haddad")
        self.assertEqual((j.prenom, j.nom, j.numero, j.poste, j.statut), ("Karim", "Haddad", 1, "GARDIEN", "BLESSE"))
        self.assertEqual(JoueurModel.objects.count(), avant + 2)   # rien n'a été modifié


class MatchsReelsTests(TestCase):
    """Le planning lit les matchs du module competitionApp (lecture seule)."""

    def setUp(self):
        from datetime import datetime, timezone as tz
        from competitionApp.models import Competition, Match as MatchModel
        from equipeApp.models import Equipe

        self.est = Equipe.objects.create(nom="Espérance ST", ville="Tunis")
        self.ca = Equipe.objects.create(nom="Club Africain", ville="Tunis")
        self.css = Equipe.objects.create(nom="CS Sfaxien", ville="Sfax")
        ligue = Competition.objects.create(nom="Ligue 1", type="championnat",
                                           date_debut="2026-07-01", date_fin="2027-06-30")
        MatchModel.objects.create(competition=ligue, equipe_domicile=self.est, equipe_exterieur=self.ca,
                                  date_heure=datetime(2026, 11, 26, 15, tzinfo=tz.utc), lieu="Radès")
        MatchModel.objects.create(competition=ligue, equipe_domicile=self.ca, equipe_exterieur=self.css,
                                  date_heure=datetime(2026, 11, 28, 15, tzinfo=tz.utc), statut="ANNULE")

    def test_tous_les_matchs(self):
        from datetime import date
        from .matchs import get_matchs
        matchs = get_matchs(date(2026, 11, 23), date(2026, 11, 29))
        self.assertEqual([m.adversaire for m in matchs], ["Espérance ST vs Club Africain"])  # l'annulé est ignoré
        self.assertEqual((matchs[0].date, matchs[0].lieu, matchs[0].competition), (date(2026, 11, 26), "Radès", "Ligue 1"))

    def test_equipe_du_club(self):
        from unittest import mock
        from . import matchs as module
        with mock.patch.object(module, "EQUIPE_CLUB", "Club Africain"):
            self.assertEqual([m.adversaire for m in module.get_matchs()], ["Espérance ST"])


class TableauProchaineSeanceTests(TestCase):
    """Les pions du tableau tactique = joueurs convoqués au prochain entraînement."""

    def test_pions_selon_les_postes(self):
        from .joueurs import Joueur
        from .views import _pions
        convoques = [
            Joueur(id=1, prenom="Ali", nom="Gardien", numero=1, poste="GARDIEN"),
            Joueur(id=2, prenom="Bilel", nom="Def", numero=4, poste="DEFENSE"),
            Joueur(id=3, prenom="Chedi", nom="Mil", numero=8, poste="MILIEU"),
            Joueur(id=4, prenom="Dali", nom="Att", numero=9, poste="ATTAQUE"),
            Joueur(id=5, prenom="Elyes", nom="Blesse", numero=5, poste="DEFENSE", statut="BLESSE"),
        ]
        pions, banc = _pions(convoques)
        par_id = {p["id"]: p for p in pions}
        self.assertEqual(par_id["p1"]["nom"], "A. Gardien")
        self.assertEqual(par_id["p2"]["nom"], "B. Def")
        self.assertEqual(par_id["p6"]["nom"], "C. Mil")
        self.assertEqual(par_id["p7"]["nom"], "D. Att")
        self.assertNotIn("E. Blesse", [p["nom"] for p in pions])     # un blessé n'est pas placé
        self.assertEqual(banc, [])
        self.assertEqual(len(pions), 11)


class RemplirSeancesTests(TestCase):
    """La commande de démonstration crée des séances valides, sans doublon."""

    def test_commande(self):
        from io import StringIO
        from django.core.management import call_command
        from joueurApp.models import Joueur as JoueurModel
        from .models import Seance

        for i, poste in enumerate(["GB", "DEF", "DEF", "MIL", "MIL", "ATT", "ATT", "DEF"], start=1):
            JoueurModel.objects.create(email=f"j{i}@yalla.tn", nom=f"Nom{i}", prenom="Test", poste=poste,
                                       numero_maillot=i)
        call_command("remplir_seances", "--semaines", "1", stdout=StringIO())
        n = Seance.objects.count()
        self.assertGreater(n, 0)
        self.assertTrue(Seance.objects.filter(ateliers__isnull=False).exists())
        call_command("remplir_seances", "--semaines", "1", stdout=StringIO())
        self.assertEqual(Seance.objects.count(), n)            # pas de doublon


class DetailsSeanceTests(TestCase):
    """Clic sur une séance du calendrier : la popup « Détails » reçoit toutes les infos."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="coach2@yalla.tn", password="motdepasse123", nom="Test", prenom="Coach", role="ENTRAINEUR")
        self.client.force_login(self.user)

    def test_details_complets(self):
        from datetime import date, time, timedelta
        from joueurApp.models import Joueur as JoueurModel
        from .exercices import EXERCICES
        from .models import Atelier, Seance

        j = JoueurModel.objects.create(email="j@yalla.tn", nom="Ben Ali", prenom="Sami", poste="MIL",
                                       numero_maillot=8)
        ex = EXERCICES[0]
        jour = date.today() + timedelta(days=2)
        s = Seance.objects.create(date=jour, heure_debut=time(10), heure_fin=time(11, 30), titre="Pressing haut",
                                  description="Travail du bloc", objectif=ex["objectif"], joueurs_ids=[j.pk],
                                  exercices=[ex["id"]], materiel={"ballon": 12})
        Atelier.objects.create(seance=s, numero=1, titre="Rondo", duree_minutes=20)
        Seance.objects.create(date=jour, heure_debut=time(16), heure_fin=time(17), titre="Séance du soir")

        r = self.client.get(reverse("seances:seance_detail", args=[s.pk]))
        self.assertEqual(r.status_code, 200)
        d = r.json()["details"]
        self.assertEqual(d["horaire"], "10:00 - 11:30")
        self.assertEqual(d["duree"], "1h 30m")
        self.assertEqual(d["joueurs"][0]["nom"], "Sami Ben Ali")
        self.assertEqual(d["exercices"][0]["nom"], ex["nom"])
        self.assertEqual(d["materiel"][0]["quantite"], 12)
        self.assertEqual(d["ateliers"][0]["titre"], "Rondo")
        self.assertEqual(len(d["meme_jour"]), 2)       # les 2 séances du jour sont proposées

    def test_carte_cliquable(self):
        from datetime import date, time
        from .models import Seance
        s = Seance.objects.create(date=date.today(), heure_debut=time(10), heure_fin=time(11), titre="Séance test")
        html = self.client.get(reverse("seances:planning")).content.decode()
        self.assertIn(f'data-details="{s.pk}"', html)
        self.assertIn('id="modal-details"', html)


class JourPasseTests(TestCase):
    """Un jour passé sans séance n'offre plus de bouton Ajouter / + Repos."""

    def test_pas_d_ajout_dans_le_passe(self):
        from datetime import date, timedelta
        user = get_user_model().objects.create_user(
            email="coach3@yalla.tn", password="motdepasse123", nom="Test", prenom="Coach", role="ENTRAINEUR")
        self.client.force_login(user)
        hier = date.today() - timedelta(days=1)
        demain = date.today() + timedelta(days=1)
        html = self.client.get(reverse("seances:planning"), {"semaine": hier.isoformat()}).content.decode()
        self.assertNotIn(f'data-date="{hier.isoformat()}"', html)
        self.assertNotIn(f'?date={hier.isoformat()}&amp;type_seance=REPOS', html)
        html = self.client.get(reverse("seances:planning"), {"semaine": demain.isoformat()}).content.decode()
        self.assertIn(f'data-date="{demain.isoformat()}"', html)


class FiltreObjectifTests(TestCase):
    """Panneau « Répartition de la semaine » : compte par objectif + filtre côté navigateur."""

    def test_repartition_et_filtre(self):
        from datetime import date, time
        from .models import Seance
        user = get_user_model().objects.create_user(
            email="coach4@yalla.tn", password="motdepasse123", nom="Test", prenom="Coach", role="ENTRAINEUR")
        self.client.force_login(user)
        jour = date.today()
        Seance.objects.create(date=jour, heure_debut=time(10), heure_fin=time(11), titre="Physique", objectif="PHYSIQUE")
        r = self.client.get(reverse("seances:planning"), {"objectif": "TACTIQUE"})
        rep = {o["code"]: o for o in r.context["repartition"]["objectifs"]}
        self.assertEqual(rep["PHYSIQUE"]["nb"], 1)
        self.assertEqual(rep["PHYSIQUE"]["pct"], 100)
        html = r.content.decode()
        self.assertIn('id="se-filtres" data-actif="TACTIQUE"', html)
        self.assertIn('data-objectifs="PHYSIQUE"', html)     # la séance reste affichée, le filtre la grise
        self.assertIn("filtres.js", html)


class VuesMoisAnneeTests(TestCase):
    """Boutons Semaine / Mois / Année du calendrier."""

    def setUp(self):
        self.client.force_login(get_user_model().objects.create_user(
            email="coach5@yalla.tn", password="motdepasse123", nom="Test", prenom="Coach", role="ENTRAINEUR"))

    def test_vue_mois(self):
        from datetime import date, time, timedelta
        from .models import Seance
        jour = date.today() + timedelta(days=1)
        s = Seance.objects.create(date=jour, heure_debut=time(10), heure_fin=time(11), titre="Rondo", objectif="TECHNIQUE")
        r = self.client.get(reverse("seances:planning"), {"vue": "mois", "mois": jour.strftime("%Y-%m")})
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('class="card cal-mois"', html)
        self.assertIn(f'data-details="{s.pk}" data-objectifs="TECHNIQUE"', html)
        self.assertEqual(r.context["repartition"]["nb"], 1)
        self.assertIn("&objectif=TECHNIQUE", html)            # filtres gardés dans la vue mois

    def test_vue_annee(self):
        from datetime import date
        r = self.client.get(reverse("seances:planning"), {"vue": "annee", "annee": "2027"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.context["calendrier"]["mois"]), 12)
        self.assertIn("SAISON CALENDAIRE 2027", r.content.decode())
        self.assertIn('href="?vue=mois&mois=2027-02"', r.content.decode())

    def test_vue_inconnue(self):
        r = self.client.get(reverse("seances:planning"), {"vue": "xxx", "mois": "abc"})
        self.assertEqual(r.context["vue"], "semaine")


class AppelsTelegramTests(TestCase):
    """Appels Telegram : file d'attente à l'ajout / modification / annulation d'une séance, textes, carte."""

    def setUp(self):
        import tempfile
        from .telegram_ia import file_attente
        self.dossier = tempfile.TemporaryDirectory()
        file_attente._chemin = f"{self.dossier.name}/appels.sqlite3"

    def tearDown(self):
        from .telegram_ia import file_attente
        file_attente._chemin = None
        self.dossier.cleanup()

    def _infos(self, **kw):
        s = {"titre": "Pressing", "date": "2026-12-03", "heure_debut": "17:00", "heure_fin": "18:30",
             "terrain": "Honneur", "objectif": "Tactique", "rpe": 6, "duree": 90, "consignes": ""}
        s.update(kw)
        return s

    def _seance(self, jours=3, joueurs_ids=None, heure=17):
        from datetime import date, time, timedelta
        from .models import Seance
        return Seance.objects.create(date=date.today() + timedelta(days=jours), heure_debut=time(heure),
                                     heure_fin=time(heure + 1, 30), titre="Pressing haut", rpe=6,
                                     joueurs_ids=joueurs_ids or [])

    def _joueur(self, tel="22 123 456", email="j1@yalla.tn"):
        from joueurApp.models import Joueur
        return Joueur.objects.create_user(email=email, password="motdepasse123", nom="Ben Ali", prenom="Sami",
                                          poste="MIL", telephone=tel)

    def test_carte_yalla(self):
        """La carte est une image PNG aux dimensions prévues, différente selon l'annonce et régénérée si la séance change."""
        from PIL import Image

        from .telegram_ia import carte, textes
        s = self._infos(date="2026-12-29", heure_debut="09:30", heure_fin="11:15", objectif="Physique", rpe=8)
        cartes = {n: carte.generer(s, n, "Sami", dossier=self.dossier.name)
                  for n in (textes.AJOUT, textes.MODIFICATION, textes.ANNULATION)}
        self.assertEqual(len(set(cartes.values())), 3)
        for chemin in cartes.values():
            with Image.open(chemin) as img:
                self.assertEqual(img.size, (carte.L, carte.H))
        self.assertEqual(carte.generer(s, textes.AJOUT, "Sami", dossier=self.dossier.name), cartes[textes.AJOUT])
        avant = dict(s, heure_debut="08:00")
        self.assertNotEqual(carte.generer(s, textes.MODIFICATION, "Sami", avant, dossier=self.dossier.name),
                            cartes[textes.MODIFICATION])
        self.assertEqual(carte._infos(dict(s, heure_debut="10:00"))["horaire"], "10:00 – 11:15")

    def test_numero_normalise(self):
        from .telegram_ia.appel import normaliser_numero
        self.assertEqual(normaliser_numero("22 123 456", "+216"), "+21622123456")
        self.assertEqual(normaliser_numero("0033 6 12 34 56 78", "+216"), "+33612345678")
        self.assertEqual(normaliser_numero("+216 98-765-432", "+33"), "+21698765432")
        self.assertEqual(normaliser_numero("", "+216"), "")

    def test_sans_configuration_rien_en_file(self):
        from unittest import mock
        from .telegram_ia import file_attente
        j = self._joueur()
        with mock.patch("training.telegram_ia.signaux._actif", return_value=False):
            s = self._seance(joueurs_ids=[j.pk])
            pk = s.pk
            s.delete()
        self.assertEqual(file_attente.taches(pk), [])

    def test_ajout_modification_annulation(self):
        import json
        from unittest import mock
        from .telegram_ia import file_attente as fa
        from .telegram_ia import textes
        j = self._joueur()
        sans_tel = self._joueur(tel="", email="j2@yalla.tn")
        with mock.patch("training.telegram_ia.signaux._actif", return_value=True):
            s = self._seance(joueurs_ids=[j.pk, sans_tel.pk])
            t = fa.taches(s.pk)
            self.assertEqual([x["type"] for x in t], [fa.APPEL])   # pas le joueur sans téléphone
            self.assertTrue(all(x["joueur_id"] == j.pk and x["statut"] == fa.EN_ATTENTE for x in t))
            appel = fa.a_traiter()
            self.assertEqual([(x["type"], x["nature"]) for x in appel], [(fa.APPEL, textes.AJOUT)])
            fa.annonce_faite(appel[0]["id"], textes.infos(s))                             # le joueur a été prévenu
            s.rpe = 7
            s.save()                                                                    # rien à annoncer : pas de 2e appel
            self.assertEqual(fa.a_traiter(), [])
            s.description = "Arriver 15 minutes avant"
            s.save()                                                                    # nouvelle consigne : modification
            appel = fa.a_traiter()
            self.assertEqual([(x["type"], x["nature"]) for x in appel], [(fa.APPEL, textes.MODIFICATION)])
            fa.annonce_faite(appel[0]["id"], textes.infos(s))
            s.heure_debut = s.heure_debut.replace(hour=10)
            s.heure_fin = s.heure_fin.replace(hour=11)
            s.save()                                                                    # horaire changé : modification
            appel = fa.a_traiter()
            self.assertEqual([(x["type"], x["nature"]) for x in appel], [(fa.APPEL, textes.MODIFICATION)])
            self.assertEqual(json.loads(appel[0]["infos"])["avant"]["heure_debut"], "17:00")
            fa.annonce_faite(appel[0]["id"], textes.infos(s))
            pk = s.pk
            s.delete()                                                                  # annulation
            t = fa.taches(pk)
            annulations = [x for x in t if x["type"] == fa.ANNULATION]
            self.assertEqual(len(annulations), 1)
            self.assertEqual(json.loads(annulations[0]["infos"])["seance"]["heure_debut"], "10:00")
            self.assertTrue(all(x["statut"] in (fa.ANNULE, fa.FAIT) for x in t if x["type"] != fa.ANNULATION))
            # séance supprimée avant que l'annonce ne parte : on ne dérange pas le joueur
            s2 = self._seance(jours=5, joueurs_ids=[j.pk])
            pk2 = s2.pk
            s2.delete()
            self.assertTrue(all(x["statut"] == fa.ANNULE for x in fa.taches(pk2)))
            # joueur retiré de la convocation : ce qui l'attendait est annulé
            s3 = self._seance(jours=6, joueurs_ids=[j.pk])
            s3.joueurs_ids = []
            s3.save()
            self.assertTrue(all(x["statut"] == fa.ANNULE for x in fa.taches(s3.pk)))

    def test_modification_pendant_l_appel(self):
        """Séance modifiée pendant qu'on appelle : la modification sera annoncée ensuite."""
        from types import SimpleNamespace
        from datetime import date, time, timedelta
        from .telegram_ia import file_attente as fa
        from .telegram_ia import textes
        seance = SimpleNamespace(pk=7, date=date.today() + timedelta(days=4), heure_debut=time(17),
                                 heure_fin=time(18), titre="Pressing", terrain="Honneur", objectif="",
                                 rpe=6, description="")
        j = SimpleNamespace(id=1, telephone="22123456")
        fa.planifier(seance, [j])
        tache = fa.a_traiter()[0]
        fa.marquer(tache["id"], fa.EN_COURS)
        annonce = textes.infos(seance)
        seance.heure_debut = time(10)
        fa.planifier(seance, [j])
        fa.annonce_faite(tache["id"], annonce)
        t = fa.a_traiter()
        self.assertEqual([(x["nature"], x["statut"]) for x in t], [(textes.MODIFICATION, fa.EN_ATTENTE)])

    def test_liaison_audio_impossible_rappelle(self):
        """Telegram n'établit pas l'appel : le message part une fois, puis 3 appels au maximum."""
        import asyncio
        from datetime import date, time, timedelta
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch
        from .telegram_ia import file_attente as fa
        from .telegram_ia import travailleur
        seance = SimpleNamespace(pk=8, date=date.today() + timedelta(days=4), heure_debut=time(17),
                                 heure_fin=time(18), titre="Pressing", terrain="Honneur", objectif="",
                                 rpe=6, description="", joueurs_ids=[1])
        joueur = SimpleNamespace(id=1, prenom="Sami", nom="Ben Ali", telephone="22123456")
        fa.planifier(seance, [joueur])
        standard = SimpleNamespace(utilisateur=AsyncMock(return_value=99), envoyer_message=AsyncMock(), preparer=AsyncMock(),
                                   annoncer=AsyncMock(return_value=("connexion_impossible", "")))
        with patch.object(travailleur, "_charger", lambda tache: (seance, joueur)):
            for _ in range(5):
                for tache in fa.a_traiter(fa._maintenant() + timedelta(minutes=10)):
                    fa.marquer(tache["id"], fa.EN_COURS)
                    asyncio.run(travailleur.traiter(standard, tache, lambda m: None))
        self.assertEqual((standard.annoncer.await_count, standard.envoyer_message.await_count), (3, 1))
        self.assertEqual(fa.taches(8)[0]["statut"], fa.FAIT)

    def test_derja_tunisienne(self):
        import re
        from datetime import date, time
        from unittest import mock
        from .telegram_ia import config, textes, voix
        with mock.patch("training.telegram_ia.config.get", side_effect=lambda c, d="": d):
            self.assertEqual(config.voix(), "ar-TN-ReemNeural")
            self.assertEqual(config.voix_francaise(), "fr-FR-DeniseNeural")
            self.assertEqual(config.moteur_tts(), "microsoft")
        self.assertEqual(textes.heure_parlee(time(17)), "على الخمسة متاع العشية")
        self.assertEqual(textes.heure_parlee(time(9, 30)), "على التسعة و نص متاع الصباح")
        self.assertEqual(textes.heure_parlee(time(17, 45)), "على الستة غير ربع متاع العشية")
        self.assertEqual(textes.date_parlee(date(2026, 12, 3)), "نهار الخميس ثلاثة ديسمبر")
        self.assertEqual([textes.nombre(n) for n in (1, 13, 20, 21, 31)],
                         ["واحد", "ثلطاش", "عشرين", "واحد و عشرين", "واحد و ثلاثين"])
        s = self._infos(exercices=["Passes en triangle (passe et suis)", "Conduite de balle en slalom"],
                        terrain="Synthétique", consignes="Qualité de passe")
        ajout = textes.vocal(textes.AJOUT, "Sami", s)
        self.assertIn("عسلامة Sami", ajout)
        self.assertIn("الكوتش زادلك entraînement جديد، نهار الخميس ثلاثة ديسمبر، على الخمسة متاع العشية", ajout)
        # les détails sont des phrases entièrement françaises, lues en français d'une traite
        self.assertEqual([l for l, _ in voix.passages(ajout)], ["ar", "fr", "ar"])
        details = voix.passages(ajout)[1][1]
        self.assertIn("D'abord : Passes en triangle. Ensuite : Conduite de balle en slalom.", details)
        self.assertIn("Ça se passe au terrain Synthétique. La consigne du coach : Qualité de passe.", details)
        self.assertEqual(textes._a_lire("CPA (bloc), 4v2 sur 20 m, 10 min"),
                         "coups de pied arrêtés, 4 contre 2 sur 20 mètres, 10 minutes")
        self.assertIn("بالسلامة", ajout)
        # voix Microsoft : derja → voix tunisienne, français → voix française
        self.assertEqual(voix.segments("عندك entraînement نهار الخميس، objectif Technique. بالسلامة."),
                         [("ar", "عندك"), ("fr", "entraînement"), ("ar", "نهار الخميس،"),
                          ("fr", "objectif Technique."), ("ar", "بالسلامة.")])
        modif = textes.vocal(textes.MODIFICATION, "Sami", dict(s, heure_debut="10:00"), avant=s)
        self.assertIn("الكوتش بدّل l'entraînement متاع نهار الخميس ثلاثة ديسمبر، على الخمسة متاع العشية. توّا ولّى", modif)
        # on dit exactement ce qui a changé, et seulement ça
        modif = textes.vocal(textes.MODIFICATION, "Sami", dict(s, terrain="Honneur", exercices=s["exercices"][:1]), avant=s)
        self.assertIn("Le terrain change : ce n'est plus Synthétique, c'est Honneur. "
                      "Exercice retiré : Conduite de balle en slalom. Le reste de la séance ne change pas.", modif)
        self.assertNotIn("توّا ولّى", modif)
        self.assertIn("• Le terrain : Synthétique → Honneur",
                      textes.message(textes.MODIFICATION, "Sami", dict(s, terrain="Honneur"), avant=s))
        annulation = textes.vocal(textes.ANNULATION, "Sami", s)
        self.assertIn("الكوتش بطّل l'entraînement متاع نهار الخميس", annulation)
        self.assertIn("La séance annulée : Pressing.", annulation)
        self.assertIn("(كان", textes.message(textes.MODIFICATION, "Sami", dict(s, date="2026-12-04"), avant=s))
        self.assertIn("تبطّل", textes.message(textes.ANNULATION, "Sami", s))
        # Sens unique : aucune question, aucune invitation à répondre ou à signaler un empêchement
        for nature in (textes.AJOUT, textes.MODIFICATION, textes.ANNULATION):
            for texte in (textes.vocal(nature, "Sami", s, s), textes.message(nature, "Sami", s, s)):
                for interdit in ("؟", "?", "جاوب", "مانع", "وجيعة", "باش تجي", "empêchement", "Réponds"):
                    self.assertNotIn(interdit, texte)


class TactiqueIATests(TestCase):
    """Tactique en 3D : page, droits d'accès et agent (l'appel réseau est toujours simulé)."""

    def setUp(self):
        creer = get_user_model().objects.create_user
        self.coach = creer(email="coach3d@yalla.tn", password="motdepasse123", nom="Test", prenom="Coach", role="ENTRAINEUR")
        self.joueur = creer(email="joueur3d@yalla.tn", password="motdepasse123", nom="Test", prenom="Joueur", role="JOUEUR")
        self.url = reverse("seances:tactique_ia")

    def demander(self, messages):
        return self.client.post(self.url, json.dumps({"messages": messages}), content_type="application/json")

    def test_page_reservee_au_coach(self):
        self.assertEqual(self.client.get(reverse("seances:tactique")).status_code, 302)
        self.client.force_login(self.joueur)
        self.assertRedirects(self.client.get(reverse("seances:tactique")), reverse("seances:planning"))
        self.assertNotContains(self.client.get(reverse("seances:planning")), reverse("seances:tactique"))
        self.assertEqual(self.demander([{"role": "user", "content": "une-deux"}]).status_code, 403)
        self.client.force_login(self.coach)
        self.assertContains(self.client.get(reverse("seances:tactique")), 'id="cadre"')
        self.assertContains(self.client.get(reverse("seances:planning")), reverse("seances:tactique"))

    def test_agent_ajoute_la_consigne_et_garde_la_cle(self):
        from unittest.mock import patch
        from . import agent_tactique
        self.client.force_login(self.coach)
        with patch.object(agent_tactique.config, "openrouter_cles", return_value=["cle-secrete"]), \
                patch.object(agent_tactique, "_appeler", return_value='{"titre": "Une-deux"}') as appel:
            r = self.demander([{"role": "user", "content": "une-deux"}])
        self.assertEqual(r.json(), {"ok": True, "texte": '{"titre": "Une-deux"}'})
        conversation = appel.call_args.args[2]
        self.assertEqual([m["role"] for m in conversation], ["system", "user"])
        self.assertIn("adjoint tactique", conversation[0]["content"])
        self.assertNotIn("cle-secrete", r.content.decode())

    def test_modele_de_secours(self):
        from unittest.mock import patch
        from urllib.error import URLError
        from . import agent_tactique
        self.client.force_login(self.coach)
        with patch.object(agent_tactique.config, "openrouter_cles", return_value=["c"]), \
                patch.object(agent_tactique, "modeles", return_value=["a", "b"]), \
                patch.object(agent_tactique, "_appeler", side_effect=[URLError("panne"), "ok"]) as appel, \
                self.assertLogs(agent_tactique.log, "WARNING"):
            self.assertEqual(self.demander([{"role": "user", "content": "une-deux"}]).json()["texte"], "ok")
        self.assertEqual([c.args[1] for c in appel.call_args_list], ["a", "b"])

    def test_erreurs_claires(self):
        from unittest.mock import patch
        from . import agent_tactique
        self.client.force_login(self.coach)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        for faux in (None, [], [{"role": "system", "content": "x"}], [{"role": "user", "content": "x" * 20000}]):
            self.assertEqual(self.demander(faux).status_code, 400)
        with patch.object(agent_tactique.config, "openrouter_cles", return_value=[]):
            r = self.demander([{"role": "user", "content": "une-deux"}])
        self.assertEqual(r.status_code, 503)
        self.assertIn("clé", r.json()["erreur"])
