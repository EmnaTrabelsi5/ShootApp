"""
Ajoute les VRAIES données StatsBomb aux matchs déjà joués d'une compétition rejouée
(commande preparer_statsbomb, par ex. Bundesliga 2023/2024).

    python manage.py evenements_statsbomb               -> complète les matchs passés
    python manage.py evenements_statsbomb --garder 2    -> les 2 derniers restent sans statistiques, non validés
    python manage.py evenements_statsbomb --simulation  -> affiche ce qui serait fait, sans rien enregistrer

Pour chaque match passé et non validé (une connexion Internet est nécessaire) :
  1. vrai score (si le match était encore « Programmé ») et statut « Terminé » ;
  2. vrais joueurs des deux clubs, d'après la composition StatsBomb (nom, numéro, poste, nationalité) ;
     ce sont des fiches sans mot de passe : personne ne peut se connecter avec ;
  3. vrais événements : buts et penalties (avec la passe décisive), buts contre son camp,
     cartons jaunes et rouges, remplacements, à la bonne minute ;
  4. performances des joueurs : titulaire, minutes jouées, buts, passes décisives, tirs, cartons ;
  5. sauf pour les N derniers (--garder) : statistiques des deux équipes calculées depuis le fichier
     d'événements (comme l'import) puis validation du résultat par un compte Staff.
Les N derniers matchs gardent leurs événements mais restent sans statistiques et non validés :
ils servent à montrer l'import StatsBomb puis la validation.
"""
import json
import re
from datetime import date, timedelta

from django.core.management.base import CommandError
from django.db import transaction
from django.utils import timezone

from competitionApp import importation, sources
from competitionApp.management.commands.preparer_statsbomb import MARQUEUR
from competitionApp.management.commands.remplir_bd import Command as RemplirBd
from competitionApp.models import CorrespondanceEquipe, EvenementMatch, Match, SourceDonnees, StatistiqueMatch
from joueurApp.models import Joueur, Performance

TYPE = EvenementMatch.TypeEvenement
DUREE_MATCH = timedelta(hours=2)
MOTIF_STATSBOMB = re.compile(r"statsbomb:(\d+):(\d+)")
PREFIXE_EMAIL = "statsbomb."          # statsbomb.<id joueur>.<id équipe>@devai.tn
DOMAINE_EMAIL = "@devai.tn"
FIN_PERIODE = {1: 45, 2: 90, 3: 105, 4: 120}
TIRS_AU_BUT = 5
CARTONS = {"Yellow Card": "jaune", "Second Yellow": "deuxieme", "Red Card": "rouge"}


def minute_affichee(evenement):
    """StatsBomb compte les minutes écoulées (45 = 45:xx en 1re période, soit « 45+1 »)."""
    periode = evenement.get("period") or 1
    valeur = int(evenement.get("minute") or 0) + 1
    fin = FIN_PERIODE.get(periode, 120)
    if valeur > fin:
        return fin, min(valeur - fin, 30)
    return valeur, 0


def en_minutes(horloge):
    """« 67:12 » -> 67."""
    try:
        return int(str(horloge).split(":")[0])
    except (TypeError, ValueError):
        return 0


def poste_de(position):
    texte = (position or "").lower()
    if "goalkeeper" in texte:
        return Joueur.Poste.GARDIEN
    if "back" in texte:
        return Joueur.Poste.DEFENSEUR
    if "wing" in texte or "forward" in texte or "striker" in texte:
        return Joueur.Poste.ATTAQUANT
    return Joueur.Poste.MILIEU


def prenom_nom(joueur_sb):
    """« Álex Grimaldo » -> (« Álex », « Grimaldo ») ; un seul mot -> on prend le nom complet."""
    for texte in (joueur_sb.get("player_nickname"), joueur_sb.get("player_name")):
        mots = (texte or "").split()
        if len(mots) >= 2:
            return mots[0][:100], " ".join(mots[1:])[:100]
    nom = (joueur_sb.get("player_nickname") or joueur_sb.get("player_name") or "Joueur").strip()
    return nom[:100], nom[:100]


class Command(RemplirBd):
    help = "Ajoute les vrais événements, joueurs, performances et statistiques StatsBomb aux matchs joués."

    def add_arguments(self, parser):
        parser.add_argument("--garder", type=int, default=2,
                            help="Nombre de derniers matchs laissés sans statistiques, non validés (défaut 2).")
        parser.add_argument("--simulation", action="store_true", help="N'enregistre rien.")

    def handle(self, *args, **options):
        maintenant = timezone.now()
        matchs = list(
            Match.objects.select_related("competition", "equipe_domicile", "equipe_exterieur")
            .filter(competition__description__contains=MARQUEUR, valide_par__isnull=True,
                    date_heure__lte=maintenant - DUREE_MATCH,
                    statut__in=[Match.Statut.PROGRAMME, Match.Statut.EN_COURS, Match.Statut.TERMINE])
            .order_by("date_heure")
        )
        garder = {m.pk for m in matchs[-options["garder"]:]} if options["garder"] > 0 else set()
        self.stdout.write(f"{len(matchs)} match(s) joué(s) à compléter avec les données StatsBomb "
                          f"({len(garder)} laissé(s) sans statistiques pour l'import).")
        if options["simulation"]:
            for m in matchs:
                self.stdout.write(f"  · {m}{'  [gardé pour l’import]' if m.pk in garder else ''}")
            self.stdout.write(self.style.WARNING("Simulation : rien n'a été enregistré."))
            return

        self.staff = self.compte_validation()
        self.listes, self.nb_evenements, self.nb_joueurs, valides = {}, 0, 0, 0
        self.noms = {c.equipe_id: c.nom_externe
                     for c in CorrespondanceEquipe.objects.filter(source=SourceDonnees.STATSBOMB)}
        for match in matchs:
            try:
                with transaction.atomic():
                    if self.completer(match, valider=match.pk not in garder):
                        valides += 1
            except sources.ErreurSource as erreur:
                raise CommandError(f"StatsBomb injoignable ({erreur}) : relancez avec une connexion Internet.")
            self.stdout.write(f"  ✓ {match}")

        self.stdout.write(self.style.SUCCESS(
            f"Terminé : {len(matchs)} match(s) complété(s), {self.nb_evenements} événement(s), "
            f"{self.nb_joueurs} joueur(s) réel(s) créé(s), {valides} match(s) validé(s) par {self.staff.email}."
        ))

    # ------------------------------------------------------------------
    def match_statsbomb(self, match):
        """Le match StatsBomb correspondant : mêmes équipes, date décalée la plus proche."""
        trouve = MOTIF_STATSBOMB.search(match.competition.description or "")
        cle = (int(trouve.group(1)), int(trouve.group(2)))
        if cle not in self.listes:
            self.listes[cle] = sources.matchs_statsbomb(*cle)
        decalage = re.search(r"decalage:(-?\d+)", match.competition.description or "")
        decalage = timedelta(days=int(decalage.group(1))) if decalage else timedelta(0)
        dom, ext = self.noms.get(match.equipe_domicile_id), self.noms.get(match.equipe_exterieur_id)
        jour = timezone.localtime(match.date_heure).date()
        candidats = [m for m in self.listes[cle] if m["domicile"] == dom and m["exterieur"] == ext]
        return min(candidats, key=lambda m: abs((date.fromisoformat(m["date"]) + decalage - jour).days), default=None)

    def completer(self, match, valider):
        reel = self.match_statsbomb(match)
        if reel is None:
            self.stdout.write(self.style.WARNING(f"  Match StatsBomb introuvable pour {match} : ignoré."))
            return False
        contenu = sources.evenements_statsbomb(reel["match_id"])["contenu"]
        evenements = json.loads(contenu.decode("utf-8"))
        compositions = sources.compositions_statsbomb(reel["match_id"])

        if match.statut != Match.Statut.TERMINE or match.score_domicile is None:
            match.score_domicile, match.score_exterieur = reel["score_domicile"], reel["score_exterieur"]
            match.statut = Match.Statut.TERMINE
            match.save()

        equipes = {reel["domicile"]: match.equipe_domicile, reel["exterieur"]: match.equipe_exterieur}
        joueurs = self.creer_joueurs(compositions, equipes)
        if not match.evenements.exists():
            self.ajouter_evenements_reels(match, evenements, equipes, joueurs)
        if not match.performances.exists():
            self.ajouter_performances_reelles(match, evenements, compositions, joueurs)
        if not valider:
            return False

        if not match.statistiques.exists():
            lu = importation.lire_statsbomb(contenu)
            for bloc in lu["equipes"]:
                equipe = equipes.get(bloc["nom"])
                if equipe is None:
                    continue
                stat = StatistiqueMatch(match=match, equipe=equipe, **bloc["stats"])
                stat.full_clean()
                stat.save()
        match.valide_par = self.staff
        match.date_validation = match.date_heure + timedelta(hours=3)
        match.save()
        return True

    # ------------------------------------------------------------------
    def creer_joueurs(self, compositions, equipes):
        """Fiche Joueur pour chaque joueur entré en jeu. Renvoie {id StatsBomb: Joueur}."""
        joueurs = {}
        for bloc in compositions:
            equipe = equipes.get(bloc.get("team_name"))
            if equipe is None:
                continue
            for j in bloc.get("lineup") or []:
                if not j.get("positions"):        # resté sur le banc
                    continue
                email = f"{PREFIXE_EMAIL}{j['player_id']}.{equipe.pk}{DOMAINE_EMAIL}"
                joueur = Joueur.objects.filter(email=email).first()
                if joueur is None:
                    numero = j.get("jersey_number")
                    if not numero or not 1 <= numero <= 99 or Joueur.objects.filter(equipe=equipe, numero_maillot=numero).exists():
                        numero = None
                    prenom, nom = prenom_nom(j)
                    joueur = Joueur.objects.create_user(
                        email=email, password=None, prenom=prenom, nom=nom,
                        nationalite=((j.get("country") or {}).get("name") or "")[:60],
                        poste=poste_de(j["positions"][0].get("position")),
                        numero_maillot=numero, equipe=equipe,
                    )
                    self.nb_joueurs += 1
                joueurs[j["player_id"]] = joueur
        return joueurs

    def ajouter_evenements_reels(self, match, evenements, equipes, joueurs):
        passes_decisives = {e["id"]: e for e in evenements
                            if (e.get("pass") or {}).get("goal_assist") and e.get("id")}
        autre = {match.equipe_domicile_id: match.equipe_exterieur, match.equipe_exterieur_id: match.equipe_domicile}
        for e in evenements:
            if e.get("period") == TIRS_AU_BUT:
                continue
            equipe = equipes.get((e.get("team") or {}).get("name"))
            if equipe is None:
                continue
            type_ = (e.get("type") or {}).get("name")
            joueur = joueurs.get((e.get("player") or {}).get("id"))
            minute, ajout = minute_affichee(e)

            if type_ == "Shot" and ((e.get("shot") or {}).get("outcome") or {}).get("name") == "Goal":
                penalty = ((e["shot"].get("type") or {}).get("name")) == "Penalty"
                passe = passes_decisives.get(e["shot"].get("key_pass_id"))
                description = f"Passe décisive : {passe['player']['name']}" if passe and passe.get("player") else ""
                self.creer(match, equipe, joueur, TYPE.PENALTY if penalty else TYPE.BUT, minute, ajout, description=description)
            elif type_ == "Own Goal Against":
                nom = (e.get("player") or {}).get("name", "")
                self.creer(match, autre[equipe.pk], None, TYPE.AUTRE, minute, ajout,
                           description=f"But contre son camp de {nom} ({equipe.nom})")
            elif type_ in ("Foul Committed", "Bad Behaviour"):
                details = e.get("foul_committed") if type_ == "Foul Committed" else e.get("bad_behaviour")
                carton = CARTONS.get(((details or {}).get("card") or {}).get("name"))
                if carton == "jaune":
                    self.creer(match, equipe, joueur, TYPE.CARTON_JAUNE, minute, ajout)
                elif carton == "deuxieme":
                    self.creer(match, equipe, joueur, TYPE.CARTON_ROUGE, minute, ajout,
                               description="Deuxième carton jaune")
                elif carton == "rouge":
                    self.creer(match, equipe, joueur, TYPE.CARTON_ROUGE, minute, ajout)
            elif type_ == "Substitution":
                entrant = joueurs.get(((e.get("substitution") or {}).get("replacement") or {}).get("id"))
                if entrant is not None:
                    self.creer(match, equipe, joueur, TYPE.REMPLACEMENT, minute, ajout, entrant=entrant)

    def creer(self, match, equipe, joueur, type_evenement, minute, ajout, entrant=None, description=""):
        """Même contrôle que le formulaire ; un événement dont le joueur est inconnu est ignoré."""
        if joueur is None and type_evenement != TYPE.AUTRE:
            return
        evenement = EvenementMatch(match=match, equipe=equipe, joueur=joueur, joueur_entrant=entrant,
                                   type_evenement=type_evenement, minute=minute, minute_additionnelle=ajout,
                                   description=description)
        evenement.full_clean()
        evenement.save()
        self.nb_evenements += 1

    def ajouter_performances_reelles(self, match, evenements, compositions, joueurs):
        jeu = [e for e in evenements if e.get("period") in FIN_PERIODE]
        fin = max((int(e.get("minute") or 0) for e in jeu), default=90) + 1
        compte = {}
        for e in jeu:
            joueur_id = (e.get("player") or {}).get("id")
            type_ = (e.get("type") or {}).get("name")
            c = compte.setdefault(joueur_id, {"buts": 0, "tirs": 0, "passes_decisives": 0})
            if type_ == "Shot":
                c["tirs"] += 1
                if ((e.get("shot") or {}).get("outcome") or {}).get("name") == "Goal":
                    c["buts"] += 1
            elif type_ == "Pass" and (e.get("pass") or {}).get("goal_assist"):
                c["passes_decisives"] += 1

        for bloc in compositions:
            for j in bloc.get("lineup") or []:
                joueur = joueurs.get(j.get("player_id"))
                positions = j.get("positions") or []
                if joueur is None or not positions:
                    continue
                debut = en_minutes(positions[0].get("from"))
                sortie = positions[-1].get("to")
                minutes = (en_minutes(sortie) if sortie else fin) - debut
                c = compte.get(j["player_id"], {"buts": 0, "tirs": 0, "passes_decisives": 0})
                Performance.objects.create(
                    joueur=joueur, match=match,
                    titulaire=positions[0].get("start_reason") == "Starting XI",
                    minutes_jouees=max(0, min(minutes, 120)),
                    buts=c["buts"], tirs=c["tirs"], passes_decisives=c["passes_decisives"],
                    cartons_jaunes=match.evenements.filter(joueur=joueur, type_evenement=TYPE.CARTON_JAUNE).count(),
                    cartons_rouges=match.evenements.filter(joueur=joueur, type_evenement=TYPE.CARTON_ROUGE).count(),
                )
