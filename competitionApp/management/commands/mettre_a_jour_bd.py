"""
Met la base à jour pour le site : tous les matchs passés sont joués, complets et validés,
la saison tunisienne a un calendrier complet, et des comptes existent pour tester.

    python manage.py mettre_a_jour_bd --simulation   -> montre ce qui serait fait, n'enregistre rien
    python manage.py mettre_a_jour_bd                -> fait la mise à jour
    python manage.py mettre_a_jour_bd --garder 2     -> la veille d'une démo : les 2 derniers matchs passés
                                                        restent « Terminé », non validés, pour montrer
                                                        l'import StatsBomb puis la validation

La commande peut être relancée autant de fois qu'on veut : elle ne crée jamais de doublon
(matchs, événements, statistiques, performances, comptes) et ne touche qu'à ce qui manque.

Étapes :
1. Premier League (StatsBomb) : les matchs passés reçoivent leur vrai score, leurs vrais événements,
   performances et statistiques, puis sont validés (commande evenements_statsbomb). Internet est
   nécessaire au premier passage.
2. Ligue 1 Pro de la saison actuelle : les rencontres aller-retour qui n'existent pas encore sont
   créées (une journée toutes les 4 semaines). La finale de la Coupe de Tunisie est programmée
   entre les deux vainqueurs des demi-finales. Les clubs et les joueurs ne sont pas modifiés.
3. Matchs tunisiens passés : score, événements, statistiques, performances et validation
   (commande completer_matchs) ; on complète aussi les matchs déjà terminés à qui il manque
   des performances ou la validation.
4. Analyses des matchs StatsBomb préparées à l'avance (commande preparer_analyses).
5. Comptes pour tester les fonctionnalités (créés une seule fois) : entraîneurs de 4 clubs de
   Premier League, président de Leicester City, un membre du staff, et un mot de passe pour la fiche
   de Jamie Vardy. Ils sont affichés à la fin.

Jamais modifiés : les équipes et les joueurs des autres modules (sauf le président de Leicester City
s'il n'en a pas, et le mot de passe de la fiche de Jamie Vardy), les matchs reportés ou annulés,
les matchs à venir.
"""
import random
from datetime import date, datetime, time, timedelta
from io import StringIO

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from competitionApp.donnees_test import calendrier_aller
from competitionApp.management.commands.completer_matchs import Command as CompleterMatchs
from competitionApp.management.commands.preparer_statsbomb import MARQUEUR as MARQUEUR_STATSBOMB
from competitionApp.models import Competition, Match
from entraineurApp.models import Entraineur
from equipeApp.models import Equipe
from joueurApp.models import Joueur, Performance
from presidentApp.models import President
from staffApp.models import Staff

LIGUE_ACTUELLE = "Ligue 1 Pro"
COUPE_ACTUELLE = "Coupe de Tunisie"
PREMIERE_JOURNEE = date(2026, 8, 16)          # puis une journée toutes les 4 semaines
ECART_JOURNEES = timedelta(weeks=4)
HEURES = [14, 16, 18]
FINALE_COUPE = (date(2027, 4, 18), 16, "Stade Hammadi Agrebi (Radès)")

# Comptes pour tester : noms inventés, un mot de passe différent pour chacun
ENTRAINEURS = [
    # (club, prénom, nom, e-mail, mot de passe, date de naissance)
    ("Leicester City", "Olivier", "Marchand", "olivier.marchand@yalla.tn", "Renards#2026", date(1971, 3, 14)),
    ("Arsenal", "Youssef", "Ben Amor", "youssef.benamor@yalla.tn", "Canonniers#26", date(1975, 9, 2)),
    ("Tottenham Hotspur", "Thomas", "Leclerc", "thomas.leclerc@yalla.tn", "Spurs-Nord#26", date(1978, 1, 21)),
    ("Chelsea", "Selim", "Chaabani", "selim.chaabani@yalla.tn", "Blues*Londres26", date(1973, 11, 8)),
]
PRESIDENT = ("Leicester City", "Hichem", "Belkadhi", "hichem.belkadhi@yalla.tn", "Presidence#Foxes", date(1964, 6, 30))
STAFF = ("Nadia", "Cherif", "nadia.cherif@yalla.tn", "Validation#2026", date(1988, 4, 12))
JOUEUR = ("Leicester City", "Vardy", 9, "Vardy#Neuf2026")      # club, nom, numéro, mot de passe


class Command(BaseCommand):
    help = "Met la base à jour : matchs passés complets et validés, calendrier, comptes pour tester."

    def add_arguments(self, parser):
        parser.add_argument("--simulation", action="store_true", help="Montre ce qui serait fait, n'enregistre rien.")
        parser.add_argument("--garder", type=int, default=0,
                            help="Derniers matchs passés laissés « Terminé » non validés, pour une démo (défaut 0).")
        parser.add_argument("--sans-internet", action="store_true",
                            help="Saute les étapes qui ont besoin d'Internet (StatsBomb, analyses).")

    def handle(self, *args, **options):
        self.simulation = options["simulation"]
        self.garder = options["garder"]
        self.comptes = []
        self.titre("1. Premier League (StatsBomb)")
        if options["sans_internet"]:
            self.stdout.write("  Sautée (--sans-internet).")
        else:
            self.appeler("evenements_statsbomb", garder=self.garder, simulation=self.simulation)

        self.titre("2. Calendrier tunisien")
        with transaction.atomic():
            nouveaux = self.completer_calendrier_ligue()
            finale = self.programmer_finale_coupe()
            if self.simulation:
                transaction.set_rollback(True)
        self.stdout.write(f"  {nouveaux} match(s) de {LIGUE_ACTUELLE} créé(s), finale de coupe : {finale}.")

        self.titre("3. Matchs tunisiens passés")
        if self.simulation:
            self.stdout.write("  (en simulation, les matchs créés à l'étape 2 n'existent pas : ils ne sont pas comptés)")
        self.appeler("completer_matchs", garder=self.garder, simulation=self.simulation)
        self.completer_matchs_incomplets()
        self.verifier_coherence()

        self.titre("4. Analyses StatsBomb préparées à l'avance")
        if options["sans_internet"] or self.simulation:
            self.stdout.write("  Sautée." if not self.simulation else "  Sautée en simulation.")
        else:
            try:
                self.appeler("preparer_analyses")
            except CommandError as erreur:
                self.stdout.write(self.style.WARNING(f"  {erreur}"))

        self.titre("5. Comptes pour tester")
        with transaction.atomic():
            self.creer_comptes()
            if self.simulation:
                transaction.set_rollback(True)
        self.afficher_comptes()
        if self.simulation:
            self.stdout.write(self.style.WARNING("\nSimulation : rien n'a été enregistré."))
        else:
            self.stdout.write(self.style.SUCCESS("\nBase à jour."))

    # ------------------------------------------------------------------
    def titre(self, texte):
        self.stdout.write(self.style.MIGRATE_HEADING(f"\n{texte}"))

    def appeler(self, commande, **options):
        sortie = StringIO()
        call_command(commande, stdout=sortie, **options)
        for ligne in sortie.getvalue().strip().splitlines():
            self.stdout.write(f"  {ligne}")

    def maintenant(self):
        return timezone.now()

    # ------------------------------------------------------------------
    # 2. Calendrier
    # ------------------------------------------------------------------
    def competition_actuelle(self, nom):
        """La compétition de la saison en cours (« Ligue 1 Pro », pas « Ligue 1 Pro 2025-2026 »)."""
        return Competition.objects.filter(nom=nom).first()

    def completer_calendrier_ligue(self):
        ligue = self.competition_actuelle(LIGUE_ACTUELLE)
        if ligue is None:
            self.stdout.write(self.style.WARNING(f"  Compétition « {LIGUE_ACTUELLE} » introuvable : étape sautée."))
            return 0
        equipes = list(ligue.equipes.order_by("pk"))
        aller = calendrier_aller(equipes)
        journees = aller + [[(b, a) for a, b in journee] for journee in aller]
        existants = {}
        for m in Match.objects.filter(competition=ligue):
            cle = (m.equipe_domicile_id, m.equipe_exterieur_id)
            existants[cle] = existants.get(cle, 0) + 1
        crees = 0
        for numero, journee in enumerate(journees):
            jour = PREMIERE_JOURNEE + numero * ECART_JOURNEES
            for i, (domicile, exterieur) in enumerate(journee):
                cle = (domicile.pk, exterieur.pk)
                if existants.get(cle):
                    existants[cle] -= 1                    # cette rencontre existe déjà (jouée, reportée…)
                    continue
                if self.creer_match(ligue, domicile, exterieur, jour, HEURES[i % len(HEURES)]):
                    crees += 1
        return crees

    def creer_match(self, competition, domicile, exterieur, jour, heure, lieu=None):
        """Match « Programmé » ; il sera joué à l'étape 3 si sa date est passée.
        Si une équipe joue déjà ce jour-là, on décale d'un jour (3 essais)."""
        for decalage in range(4):
            date_heure = timezone.make_aware(datetime.combine(jour + timedelta(days=decalage), time(heure, 0)))
            match = Match(competition=competition, equipe_domicile=domicile, equipe_exterieur=exterieur,
                          date_heure=date_heure, lieu=lieu or f"Stade de {domicile.ville or domicile.nom}",
                          statut=Match.Statut.PROGRAMME)
            try:
                match.full_clean()                         # mêmes règles que le formulaire de planification
            except ValidationError:
                continue
            match.save()
            if self.simulation:
                self.stdout.write(f"  + {match}  ({timezone.localtime(date_heure):%d/%m/%Y %H:%M})")
            return match
        self.stdout.write(self.style.WARNING(f"  Impossible de placer {domicile} – {exterieur} vers le {jour:%d/%m/%Y}."))
        return None

    def programmer_finale_coupe(self):
        coupe = self.competition_actuelle(COUPE_ACTUELLE)
        if coupe is None:
            return "compétition introuvable"
        matchs = list(Match.objects.filter(competition=coupe).order_by("date_heure"))
        demies = [m for m in matchs if m.statut == Match.Statut.TERMINE]
        if len(matchs) != 2 or len(demies) != 2:
            return "déjà programmée ou demi-finales pas encore jouées" if len(matchs) > 2 else "demi-finales pas encore jouées"
        vainqueurs = []
        for m in demies:
            if m.score_domicile is None or m.score_domicile == m.score_exterieur:
                return "vainqueur d'une demi-finale inconnu"
            vainqueurs.append(m.equipe_domicile if m.score_domicile > m.score_exterieur else m.equipe_exterieur)
        jour, heure, lieu = FINALE_COUPE
        match = self.creer_match(coupe, vainqueurs[0], vainqueurs[1], jour, heure, lieu=lieu)
        return f"{match} le {jour:%d/%m/%Y}" if match else "impossible à placer"

    # ------------------------------------------------------------------
    # 3. Matchs terminés à qui il manque quelque chose
    # ------------------------------------------------------------------
    def completer_matchs_incomplets(self):
        """completer_matchs ne reprend pas les matchs terminés qui ont déjà des statistiques :
        on leur ajoute les performances manquantes, puis on les valide."""
        completer = CompleterMatchs()
        completer.rng = random.Random(2027)
        completer.nb_evenements = 0
        completer.joueurs = {}
        completer.staff = completer.compte_validation()
        limite = self.maintenant() - timedelta(hours=2)
        termines = (Match.objects.filter(statut=Match.Statut.TERMINE, date_heure__lte=limite)
                    .exclude(competition__description__contains=MARQUEUR_STATSBOMB)
                    .select_related("equipe_domicile", "equipe_exterieur").order_by("date_heure"))
        derniers = set(list(termines.values_list("pk", flat=True))[-self.garder:]) if self.garder else set()
        a_valider, sans_perf, sans_date = [], [], []
        for match in termines:
            if match.valide_par_id is None and match.pk not in derniers and match.statistiques.exists():
                a_valider.append(match)
            elif match.valide_par_id and not Performance.objects.filter(match=match).exists():
                sans_perf.append(match)
            if match.valide_par_id and match.date_validation is None:
                sans_date.append(match)
        self.stdout.write(f"  {len(a_valider)} match(s) terminé(s) à valider, {len(sans_perf)} validé(s) sans performances, "
                          f"{len(sans_date)} validé(s) sans date de validation.")
        if self.simulation:
            for m in a_valider + sans_perf:
                self.stdout.write(f"  · {m}")
            return
        with transaction.atomic():
            for match in a_valider:
                completer.completer(match, valider=True)
            for match in sans_perf:
                completer.ajouter_performances(match)
            for match in sans_date:
                Match.objects.filter(pk=match.pk).update(date_validation=match.date_heure + timedelta(hours=3))

    def verifier_coherence(self):
        """Le score de chaque match terminé correspond-il aux buts enregistrés ?"""
        from competitionApp.models import EvenementMatch

        TYPE = EvenementMatch.TypeEvenement
        problemes = []
        for match in Match.objects.filter(statut=Match.Statut.TERMINE).prefetch_related("evenements"):
            if not match.evenements.all():
                continue
            buts = {match.equipe_domicile_id: 0, match.equipe_exterieur_id: 0}
            for e in match.evenements.all():
                if e.type_evenement in (TYPE.BUT, TYPE.PENALTY) and e.equipe_id in buts:
                    buts[e.equipe_id] += 1
                elif e.type_evenement == TYPE.AUTRE and "contre son camp" in (e.description or "") and e.equipe_id in buts:
                    buts[e.equipe_id] += 1
            if (buts[match.equipe_domicile_id], buts[match.equipe_exterieur_id]) != (match.score_domicile, match.score_exterieur):
                problemes.append(str(match))
        if problemes:
            self.stdout.write(self.style.WARNING(f"  Score différent des buts enregistrés : {', '.join(problemes[:10])}"))
        else:
            self.stdout.write("  Vérification : chaque score correspond aux buts enregistrés.")

    # ------------------------------------------------------------------
    # 5. Comptes
    # ------------------------------------------------------------------
    def creer_comptes(self):
        for club, prenom, nom, email, mot_de_passe, naissance in ENTRAINEURS:
            equipe = Equipe.objects.filter(nom=club).first()
            if equipe is None:
                self.stdout.write(self.style.WARNING(f"  Club « {club} » introuvable : entraîneur non créé."))
                continue
            entraineur = Entraineur.objects.filter(email=email).first()
            if entraineur is None:
                deja = Entraineur.objects.filter(equipe=equipe).first()
                if deja:
                    self.stdout.write(self.style.WARNING(f"  {club} a déjà un entraîneur ({deja.email}) : rien créé."))
                    continue
                Entraineur.objects.create_user(
                    email=email, password=mot_de_passe, prenom=prenom, nom=nom, date_naissance=naissance,
                    type=Entraineur.TypeEntraineur.PRINCIPAL, fonction=Entraineur.Fonction.PRINCIPAL,
                    specialite=Entraineur.Specialite.TACTIQUE, equipe=equipe)
                etat = "créé"
            else:
                etat = "existait déjà"
            self.comptes.append(("Entraîneur principal", club, email, mot_de_passe, etat))

        club, prenom, nom, email, mot_de_passe, naissance = PRESIDENT
        equipe = Equipe.objects.filter(nom=club).first()
        president = President.objects.filter(email=email).first()
        etat = "existait déjà"
        if president is None and equipe is not None:
            president = President.objects.create_user(
                email=email, password=mot_de_passe, prenom=prenom, nom=nom, date_naissance=naissance,
                nationalite="Tunisienne", date_debut_presidence=date(2019, 7, 1))
            etat = "créé"
        if equipe is not None and president is not None and equipe.president_id is None:
            Equipe.objects.filter(pk=equipe.pk).update(president=president)   # seulement si le club n'en a pas
        if president is not None:
            self.comptes.append(("Président", club, email, mot_de_passe, etat))

        prenom, nom, email, mot_de_passe, naissance = STAFF
        etat = "existait déjà"
        if not Staff.objects.filter(email=email).exists():
            Staff.objects.create_user(email=email, password=mot_de_passe, prenom=prenom, nom=nom, date_naissance=naissance)
            etat = "créé"
        self.comptes.append(("Staff (import et validation)", "tous les matchs", email, mot_de_passe, etat))

        club, nom, numero, mot_de_passe = JOUEUR
        joueur = Joueur.objects.filter(equipe__nom=club, nom=nom, numero_maillot=numero).first()
        if joueur is None:
            self.stdout.write(self.style.WARNING(f"  Joueur {nom} ({club}) introuvable : lancez d'abord l'étape 1."))
        else:
            etat = "existait déjà"
            if not joueur.has_usable_password():
                joueur.set_password(mot_de_passe)
                joueur.save(update_fields=["password"])
                etat = "mot de passe ajouté"
            self.comptes.append((f"Joueur ({joueur.prenom} {joueur.nom}, n°{numero})", club, joueur.email, mot_de_passe, etat))

    def afficher_comptes(self):
        if not self.comptes:
            return
        self.stdout.write("  Rôle | Club | E-mail | Mot de passe | État")
        for role, club, email, mot_de_passe, etat in self.comptes:
            self.stdout.write(f"  {role} | {club} | {email} | {mot_de_passe} | {etat}")
