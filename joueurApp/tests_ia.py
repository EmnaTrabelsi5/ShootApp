"""Tests de la fiche IA du joueur (joueurApp/ia.py et la route joueurs:fiche_ia)."""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from competitionApp.models import Competition, Match
from equipeApp.models import Equipe
from training.models import Seance

from . import ia
from .models import Joueur, Performance

TUNIS = ZoneInfo("Africa/Tunis")
AUJOURDHUI = date(2026, 12, 20)


def le(jour):
    return datetime.combine(jour, time(16, 0), tzinfo=TUNIS)


class FicheIATests(TestCase):
    def setUp(self):
        self.nous = Equipe.objects.create(nom="YALLA FC", ville="Tunis")
        self.eux = Equipe.objects.create(nom="Autre FC", ville="Sfax")
        self.loin = Equipe.objects.create(nom="Loin FC", ville="Gabès")
        self.ligue = Competition.objects.create(
            nom="Ligue test", type="Championnat", date_debut=date(2026, 8, 1), date_fin=date(2027, 5, 31),
        )
        n = iter(range(1, 99))

        def joueur(prenom, poste, statut=Joueur.Statut.DISPONIBLE, equipe=None):
            return Joueur.objects.create(
                prenom=prenom, nom="Test", email=f"{prenom.lower()}@club.tn", poste=poste,
                statut=statut, numero_maillot=next(n), equipe=equipe or self.nous,
            )

        self.buteur = joueur("Buteur", Joueur.Poste.ATTAQUANT, Joueur.Statut.BLESSE)
        self.jumeau = joueur("Jumeau", Joueur.Poste.ATTAQUANT)        # même profil, même poste
        self.autre_att = joueur("Lent", Joueur.Poste.ATTAQUANT)       # même poste, peu décisif
        self.milieu = joueur("Milieu", Joueur.Poste.MILIEU)           # hors poste
        self.blesse2 = joueur("Absent", Joueur.Poste.ATTAQUANT, Joueur.Statut.DISPENSE)
        self.etranger = joueur("Etranger", Joueur.Poste.ATTAQUANT, equipe=self.loin)

        # 5 matchs joués, un par semaine avant AUJOURDHUI
        self.matchs = []
        for k in range(5):
            jour = AUJOURDHUI - timedelta(days=7 * (5 - k))
            m = Match.objects.create(
                competition=self.ligue, equipe_domicile=self.nous, equipe_exterieur=self.eux,
                date_heure=le(jour), lieu="Radès", score_domicile=2, score_exterieur=0,
                statut=Match.Statut.TERMINE,
            )
            self.matchs.append(m)
            Performance.objects.create(joueur=self.buteur, match=m, titulaire=True, minutes_jouees=90,
                                       buts=1, tirs=4)
            Performance.objects.create(joueur=self.jumeau, match=m, titulaire=True, minutes_jouees=85,
                                       buts=1 if k % 2 else 0, tirs=4)
            Performance.objects.create(joueur=self.autre_att, match=m, minutes_jouees=20, tirs=0,
                                       cartons_jaunes=1)
            Performance.objects.create(joueur=self.milieu, match=m, titulaire=True, minutes_jouees=90,
                                       passes_decisives=1, tirs=1)

    # --- forme -------------------------------------------------------------

    def test_note_d_un_match(self):
        perf = Performance.objects.get(joueur=self.buteur, match=self.matchs[0])
        # 6 + 0,25 (90 min) + 1,2 (but d'attaquant) + 0,4 (4 tirs) + 0,4 (victoire)
        self.assertEqual(ia.note_match(perf, Joueur.Poste.ATTAQUANT, self.nous.pk), 8.2)

    def test_match_sans_minute_non_note(self):
        perf = Performance(joueur=self.buteur, match=self.matchs[0], minutes_jouees=0)
        self.assertIsNone(ia.note_match(perf, Joueur.Poste.ATTAQUANT, self.nous.pk))

    def test_gardien_recompense_par_le_clean_sheet(self):
        perf = Performance(joueur=self.buteur, match=self.matchs[0], minutes_jouees=90)
        gardien = ia.note_match(perf, Joueur.Poste.GARDIEN, self.nous.pk)
        attaquant = ia.note_match(perf, Joueur.Poste.ATTAQUANT, self.nous.pk)
        self.assertAlmostEqual(gardien - attaquant, 1.0)

    def test_tendance(self):
        self.assertAlmostEqual(ia._tendance([5, 6, 7]), 1.0)
        self.assertEqual(ia._tendance([7, 6]), 0.0)          # moins de 3 matchs : pas de tendance

    def test_forme_du_joueur(self):
        d = ia.fiche_ia(self.buteur, aujourd_hui=AUJOURDHUI)
        self.assertEqual(d["forme"]["note"], 8.2)
        self.assertEqual(d["forme"]["matchs"], 5)
        self.assertEqual(d["forme"]["tendance"], "STABLE")
        self.assertEqual(len(d["forme"]["derniers"]), 5)
        self.assertTrue(d["forme"]["fiable"])

    def test_joueur_sans_match(self):
        d = ia.fiche_ia(self.blesse2, aujourd_hui=AUJOURDHUI)
        self.assertIsNone(d["forme"]["note"])
        self.assertEqual(d["fatigue"]["zone"], "AUCUNE")

    def test_les_matchs_futurs_sont_ignores(self):
        m = Match.objects.create(competition=self.ligue, equipe_domicile=self.nous, equipe_exterieur=self.eux,
                                 date_heure=le(AUJOURDHUI + timedelta(days=3)), lieu="Radès")
        Performance.objects.create(joueur=self.buteur, match=m, minutes_jouees=90, buts=3)
        self.assertEqual(ia.fiche_ia(self.buteur, aujourd_hui=AUJOURDHUI)["forme"]["matchs"], 5)

    # --- fatigue -----------------------------------------------------------

    def test_zones_de_fatigue(self):
        ref = AUJOURDHUI
        semaine = lambda charge: {ref - timedelta(days=j * 7): charge for j in range(4)}
        self.assertEqual(ia.fatigue(semaine(500), ref)["zone"], "OPTIMAL")        # ratio 1
        charges = semaine(300)
        charges[ref] = 1500                                                        # grosse semaine
        self.assertEqual(ia.fatigue(charges, ref)["zone"], "RISQUE")
        charges = semaine(500)
        charges[ref] = 50
        self.assertEqual(ia.fatigue(charges, ref)["zone"], "SOUS_CHARGE")
        self.assertEqual(ia.fatigue({}, ref)["zone"], "AUCUNE")

    def test_seances_convoquees_comptent(self):
        veille = AUJOURDHUI - timedelta(days=1)
        Seance.objects.bulk_create([Seance(                 # bulk_create : date passée autorisée en test
            date=veille, heure_debut=time(10), heure_fin=time(11, 30), type_seance="ENTRAINEMENT",
            titre="Séance test", rpe=6, joueurs_ids=[self.jumeau.pk],
        )])
        avec = ia.fiche_ia(self.jumeau, aujourd_hui=AUJOURDHUI)["fatigue"]
        sans = ia.fiche_ia(self.milieu, aujourd_hui=AUJOURDHUI)["fatigue"]
        # Le dernier match (J-7) sort de la fenêtre de 7 jours : reste la séance, 90 min × RPE 6
        self.assertEqual(avec["aigue"], 540)
        self.assertEqual(sans["aigue"], 0)
        # Charge chronique : 3 matchs dans les 28 jours (J-7, J-14, J-21) (85 × 8 chacun) + la séance, divisés par 4
        self.assertEqual(avec["chronique"], round((3 * 680 + 540) / 4))

    def test_date_de_reference_pendant_une_treve(self):
        plus_tard = AUJOURDHUI + timedelta(days=30)
        f = ia.fiche_ia(self.jumeau, aujourd_hui=plus_tard)["fatigue"]
        self.assertTrue(f["decale"])
        self.assertEqual(f["reference"], self.matchs[-1].date_heure.date().isoformat())

    # --- remplaçants -------------------------------------------------------

    def test_remplacants_d_un_blesse(self):
        r = ia.fiche_ia(self.buteur, aujourd_hui=AUJOURDHUI)["remplacants"]
        ids = [x["id"] for x in r]
        self.assertEqual(len(r), 3)
        self.assertEqual(ids[0], self.jumeau.pk)                  # même poste, profil proche, en forme
        self.assertNotIn(self.blesse2.pk, ids)                    # pas disponible
        self.assertNotIn(self.etranger.pk, ids)                   # autre club
        self.assertNotIn(self.buteur.pk, ids)
        self.assertTrue(all(0 <= x["score"] <= 100 for x in r))
        self.assertIn("Même poste", r[0]["raisons"])
        hors = next(x for x in r if x["id"] == self.milieu.pk)
        self.assertFalse(hors["meme_poste"])

    def test_ressemblance_reprise_du_scouting(self):
        # Sans match validé, le module « Joueurs similaires » n'a pas de profil : pas de raison « Profil proche »
        r = ia.fiche_ia(self.buteur, aujourd_hui=AUJOURDHUI)["remplacants"]
        self.assertIsNone(r[0]["similarite"])

        valideur = get_user_model().objects.create_user(
            email="valideur@yalla.tn", password="motdepasse", prenom="V", nom="Test", role="ADMIN")
        Match.objects.filter(pk__in=[m.pk for m in self.matchs]).update(valide_par=valideur)
        r = ia.fiche_ia(self.buteur, aujourd_hui=AUJOURDHUI)["remplacants"]
        jumeau = next(x for x in r if x["id"] == self.jumeau.pk)
        lent = next(x for x in r if x["id"] == self.autre_att.pk)
        self.assertGreater(jumeau["similarite"], lent["similarite"])
        self.assertTrue(any(t.startswith("Profil proche") for t in jumeau["raisons"]))
        self.assertIsNone(next(x for x in r if x["id"] == self.milieu.pk)["similarite"])   # autre poste

    def test_pas_de_remplacants_pour_un_joueur_disponible(self):
        self.assertEqual(ia.fiche_ia(self.jumeau, aujourd_hui=AUJOURDHUI)["remplacants"], [])

    def test_ne_modifie_pas_la_base(self):
        avant = (Joueur.objects.count(), Performance.objects.count(), Seance.objects.count())
        ia.fiche_ia(self.buteur, aujourd_hui=AUJOURDHUI)
        self.assertEqual(avant, (Joueur.objects.count(), Performance.objects.count(), Seance.objects.count()))

    # --- route JSON et droits ---------------------------------------------

    def test_route_json_et_droits(self):
        url = reverse("joueurs:fiche_ia", args=[self.buteur.pk])
        self.assertEqual(self.client.get(url).status_code, 302)              # connexion obligatoire

        president = get_user_model().objects.create_user(
            email="pres.ia@yalla.tn", password="motdepasse", prenom="P", nom="Test", role="PRESIDENT")
        self.client.force_login(president)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(set(r.json()), {"joueur", "forme", "fatigue", "absent", "statut", "remplacants", "methode"})
        self.assertEqual(self.client.post(url).status_code, 405)

        # un joueur sans équipe ne voit pas les joueurs des autres clubs
        seul = get_user_model().objects.create_user(
            email="seul@yalla.tn", password="motdepasse", prenom="S", nom="Test", role="JOUEUR")
        self.client.force_login(seul)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_la_fiche_contient_l_adresse_ia(self):
        president = get_user_model().objects.create_user(
            email="pres.ia2@yalla.tn", password="motdepasse", prenom="P", nom="Test", role="PRESIDENT")
        self.client.force_login(president)
        r = self.client.get(reverse("joueurs:liste"))
        self.assertContains(r, 'id="cs-ia"')
        self.assertContains(r, reverse("joueurs:fiche_ia", args=[self.buteur.pk]))

    # --- analyse de tout l'effectif ----------------------------------------
    def test_analyse_effectif_identique_aux_fiches(self):
        a = ia.analyse_effectif(Joueur.objects.filter(equipe=self.nous), AUJOURDHUI)
        self.assertEqual(a["total"], 5)
        for ligne in a["joueurs"]:
            fiche = ia.fiche_ia(Joueur.objects.get(pk=ligne["id"]), AUJOURDHUI)
            self.assertEqual(ligne["note"], fiche["forme"]["note"])
            self.assertEqual(ligne["tendance"], fiche["forme"].get("tendance"))
            self.assertEqual(ligne["zone"], fiche["fatigue"]["zone"])
            self.assertEqual(ligne["acwr"], fiche["fatigue"]["acwr"])
        self.assertEqual(a["resume"]["indisponibles"], 2)
        self.assertEqual(a["resume"]["avec_note"], 4)
        self.assertNotIn(self.buteur.pk, a["en_forme"])          # blessé : pas dans « les plus en forme »

    def test_analyse_effectif_joueurs_visibles_seulement(self):
        # seul le joueur visible est renvoyé, mais calculé avec toute son équipe (même date de référence)
        a = ia.analyse_effectif(Joueur.objects.filter(pk=self.jumeau.pk), AUJOURDHUI)
        self.assertEqual([l["id"] for l in a["joueurs"]], [self.jumeau.pk])
        fiche = ia.fiche_ia(self.jumeau, AUJOURDHUI)
        self.assertEqual(a["joueurs"][0]["zone"], fiche["fatigue"]["zone"])

    def test_analyse_trie_du_plus_expose(self):
        a = ia.analyse_effectif(Joueur.objects.filter(equipe=self.nous), AUJOURDHUI)
        rangs = [ia.ORDRE_RISQUE[l["zone"]] for l in a["joueurs"]]
        self.assertEqual(rangs, sorted(rangs))

    def test_route_analyse_et_droits(self):
        url = reverse("joueurs:analyse_ia")
        self.assertEqual(self.client.get(url).status_code, 302)
        president = get_user_model().objects.create_user(
            email="pres.ia3@yalla.tn", password="motdepasse", prenom="P", nom="Test", role="PRESIDENT")
        self.client.force_login(president)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertIn(self.etranger.pk, {l["id"] for l in r.json()["joueurs"]})
        self.assertEqual(self.client.post(url).status_code, 405)

        seul = get_user_model().objects.create_user(
            email="seul2@yalla.tn", password="motdepasse", prenom="S", nom="Test", role="JOUEUR")
        self.client.force_login(seul)
        self.assertEqual(self.client.get(url).json()["total"], 0)

    def test_la_page_propose_le_bouton_d_analyse(self):
        president = get_user_model().objects.create_user(
            email="pres.ia4@yalla.tn", password="motdepasse", prenom="P", nom="Test", role="PRESIDENT")
        self.client.force_login(president)
        r = self.client.get(reverse("joueurs:liste"))
        self.assertContains(r, 'id="ai-open"')
        self.assertContains(r, reverse("joueurs:analyse_ia"))
        self.assertNotContains(r, "jr-card")
