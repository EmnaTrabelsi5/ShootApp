"""
Commande qui AJOUTE des données de test au module Gestion des matchs :
une saison 2025-2026 complète et terminée (championnat + coupe), dont tous les
matchs sont terminés, validés, avec leurs événements et leurs statistiques.

Utilisation (dans le dossier qui contient manage.py) :
    python manage.py remplir_bd             -> ajoute la saison 2025-2026
    python manage.py remplir_bd --vider     -> supprime la saison de test puis la recrée
    python manage.py remplir_bd --supprimer -> supprime tout ce que la commande a ajouté

Respect des données de l'équipe :
- Les équipes existantes sont RÉUTILISÉES avec leurs joueurs (rien n'est modifié).
- De nouvelles équipes ne sont créées que si leur nom n'existe pas déjà.
- Tout ce que la commande crée est reconnaissable (description des compétitions et
  des équipes, adresse e-mail des joueurs), pour pouvoir le supprimer proprement.
- Aucun match existant n'est jamais supprimé (la suppression d'un match supprimerait
  aussi les performances des joueurs liées, dans le module Joueurs).
"""
import random
from datetime import date, datetime, time, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import ProtectedError, Q
from django.utils import timezone
from django.utils.text import slugify

from competitionApp.classement import calculer_classement
from competitionApp.donnees_test import (
    NOUVELLES_EQUIPES,
    calendrier_aller,
    force,
    generer_possessions,
    generer_score,
    generer_statistiques,
)
from competitionApp.models import Competition, EvenementMatch, Match, StatistiqueMatch
from equipeApp.models import Equipe
from joueurApp.models import Joueur
from staffApp.models import Staff

# Texte placé dans la description de tout ce que la commande crée
MARQUEUR = "Données de test générées par la commande remplir_bd."
MOT_DE_PASSE = "devai2026"

# Joueurs créés par la commande : test.<equipe>.<numero>@devai.tn
PREFIXE_EMAIL_TEST = "test."
DOMAINE_EMAIL_TEST = "@devai.tn"

# (nom, type, date de début, date de fin, description)
LIGUE = (
    "Ligue 1 Pro 2025-2026", "Championnat", date(2025, 8, 1), date(2026, 5, 31),
    "Saison 2025-2026 terminée : tous les résultats sont validés.",
)
COUPE = (
    "Coupe de Tunisie 2025-2026", "Coupe", date(2026, 2, 1), date(2026, 6, 15),
    "Édition 2025-2026 terminée : quarts de finale, demi-finales et finale.",
)
COMPETITIONS_TEST = [LIGUE[0], COUPE[0]]

PREMIERE_JOURNEE = date(2025, 8, 17)  # puis une journée toutes les deux semaines
HEURES = [15, 17, 19]

# Effectif créé uniquement pour une équipe qui a moins de 3 joueurs : (poste, numéro)
EFFECTIF_TEST = [
    (Joueur.Poste.GARDIEN, 1), (Joueur.Poste.DEFENSEUR, 2), (Joueur.Poste.DEFENSEUR, 4),
    (Joueur.Poste.DEFENSEUR, 5), (Joueur.Poste.MILIEU, 6), (Joueur.Poste.MILIEU, 8),
    (Joueur.Poste.ATTAQUANT, 9), (Joueur.Poste.ATTAQUANT, 11),
]
PRENOMS = ["Amine", "Bilel", "Chedi", "Dali", "Elyes", "Fedi", "Ghassen", "Hamza", "Iheb",
           "Karim", "Louay", "Mehdi", "Nader", "Oussema", "Rayen", "Seif", "Taha", "Wassim"]
NOMS = ["Ben Ali", "Jebali", "Gharbi", "Mejri", "Ayari", "Haddad", "Saidi", "Bouazizi",
        "Ferchichi", "Hamdi", "Zouari", "Chaabane", "Mansouri", "Dridi", "Sassi"]

# Probabilité de marquer selon le poste (un attaquant marque plus qu'un défenseur)
POIDS_BUTEUR = {Joueur.Poste.ATTAQUANT: 6, Joueur.Poste.MILIEU: 3, Joueur.Poste.DEFENSEUR: 1}

TYPE = EvenementMatch.TypeEvenement


class Command(BaseCommand):
    help = "Ajoute une saison 2025-2026 terminée (matchs validés, événements, statistiques)."

    def add_arguments(self, parser):
        parser.add_argument("--vider", action="store_true",
                            help="Supprime la saison de test puis la recrée.")
        parser.add_argument("--supprimer", action="store_true",
                            help="Supprime tout ce que la commande a ajouté, sans rien recréer.")

    # transaction.atomic : si une erreur arrive au milieu, rien n'est enregistré
    @transaction.atomic
    def handle(self, *args, **options):
        if options["supprimer"]:
            self.supprimer_tout()
            return

        existantes = Competition.objects.filter(nom__in=COMPETITIONS_TEST)
        if any(MARQUEUR not in c.description for c in existantes):
            raise CommandError(
                "Une compétition « Ligue 1 Pro 2025-2026 » ou « Coupe de Tunisie 2025-2026 » "
                "existe déjà et n'a pas été créée par cette commande : rien n'a été modifié."
            )
        if existantes.exists():
            if not options["vider"]:
                raise CommandError(
                    "La saison de test existe déjà. Pour la recréer : python manage.py remplir_bd --vider"
                )
            self.supprimer_competitions_test()

        self.rng = random.Random(2026)  # graine fixe : toujours les mêmes données
        self.nb_matchs = self.nb_evenements = 0
        self.staff = self.compte_validation()

        equipes, nouvelles = self.preparer_equipes()
        self.joueurs = {equipe.pk: self.preparer_joueurs(equipe) for equipe in equipes}

        ligue = self.creer_competition(LIGUE, equipes)
        self.jouer_championnat(ligue, equipes)

        participants_coupe = self.qualifies_coupe(equipes)
        coupe = self.creer_competition(COUPE, participants_coupe)
        vainqueur_coupe = self.jouer_coupe(coupe, participants_coupe)

        # Résumé ---------------------------------------------------------------------
        champion = calculer_classement(ligue)[0]
        self.stdout.write(self.style.SUCCESS(
            f"Saison 2025-2026 ajoutée : {self.nb_matchs} matchs terminés et validés, "
            f"{self.nb_evenements} événements, {StatistiqueMatch.objects.filter(match__competition__in=[ligue, coupe]).count()} "
            f"lignes de statistiques."
        ))
        self.stdout.write(f"Équipes utilisées : {len(equipes)} "
                          f"(dont {len(nouvelles)} nouvelles : {', '.join(nouvelles) or 'aucune'}).")
        self.stdout.write(f"Champion : {champion.equipe} ({champion.points} pts) · "
                          f"Coupe : {vainqueur_coupe}.")
        self.stdout.write(f"Résultats validés par : {self.staff.email}.")
        self.stdout.write("Aucune donnée existante n'a été modifiée ou supprimée.")

    # ------------------------------------------------------------------
    # Préparation : compte, équipes, joueurs, compétitions
    # ------------------------------------------------------------------

    def compte_validation(self):
        """Compte Staff qui « valide » les résultats : staff1 s'il existe, sinon un autre Staff."""
        staff = Staff.objects.filter(email="staff1@yalla.tn").first() or Staff.objects.order_by("pk").first()
        if staff is None:
            staff = Staff.objects.create_user(email="staff@devai.tn", password=MOT_DE_PASSE,
                                              nom="Jouini", prenom="Rayen")
        return staff

    def preparer_equipes(self):
        """Réutilise toutes les équipes existantes, puis complète jusqu'à 10 équipes avec
        de nouvelles équipes dont le nom n'existe pas encore."""
        equipes = list(Equipe.objects.exclude(nom__endswith=" (démo)").order_by("pk"))
        noms_existants = {equipe.nom.lower() for equipe in equipes}
        nouvelles = []
        for nom, ville in NOUVELLES_EQUIPES:
            if len(equipes) >= 10:
                break
            if nom.lower() in noms_existants:
                continue
            equipe = Equipe.objects.create(nom=nom, ville=ville, pays="Tunisie", niveau="Pro",
                                           description=MARQUEUR)
            equipes.append(equipe)
            nouvelles.append(nom)
        if len(equipes) < 2:
            raise CommandError("Il faut au moins 2 équipes pour créer une saison.")
        return equipes, nouvelles

    def preparer_joueurs(self, equipe):
        """Joueurs de l'équipe. On ne crée des joueurs de test que si l'équipe en a moins de 3."""
        joueurs = list(Joueur.objects.filter(equipe=equipe))
        if len(joueurs) >= 3:
            return joueurs
        numeros_pris = {joueur.numero_maillot for joueur in joueurs}
        for k, (poste, numero) in enumerate(EFFECTIF_TEST):
            if numero in numeros_pris:
                continue
            email = f"{PREFIXE_EMAIL_TEST}{slugify(equipe.nom)}.{numero}{DOMAINE_EMAIL_TEST}"
            joueur = Joueur.objects.filter(email=email).first()
            if joueur is None:
                indice = equipe.pk * 7 + k
                joueur = Joueur.objects.create_user(
                    email=email, password=MOT_DE_PASSE,
                    prenom=PRENOMS[indice % len(PRENOMS)], nom=NOMS[indice % len(NOMS)],
                    date_naissance=date(1994 + indice % 12, 1 + indice % 12, 1 + indice % 28),
                    nationalite="Tunisienne", poste=poste, numero_maillot=numero, equipe=equipe,
                )
            joueurs.append(joueur)
        return joueurs

    def creer_competition(self, infos, equipes):
        nom, type_competition, debut, fin, description = infos
        competition = Competition(nom=nom, type=type_competition, date_debut=debut, date_fin=fin,
                                  description=f"{description} {MARQUEUR}")
        competition.full_clean()  # mêmes règles que dans le formulaire
        competition.save()
        competition.equipes.set(equipes)
        return competition

    # ------------------------------------------------------------------
    # Déroulement de la saison
    # ------------------------------------------------------------------

    def jouer_championnat(self, ligue, equipes):
        """Chaque équipe rencontre chaque autre une fois (une journée toutes les 2 semaines)."""
        for numero, journee in enumerate(calendrier_aller(equipes)):
            jour = PREMIERE_JOURNEE + timedelta(days=14 * numero)
            for i, (domicile, exterieur) in enumerate(journee):
                self.jouer_match(ligue, domicile, exterieur, jour, HEURES[i % len(HEURES)])

    def qualifies_coupe(self, equipes):
        """Les 8 équipes les plus fortes (ou 4, ou 2 s'il y a moins d'équipes)."""
        taille = 8 if len(equipes) >= 8 else 4 if len(equipes) >= 4 else 2
        return sorted(equipes, key=lambda e: (-force(e.nom), e.nom))[:taille]

    def jouer_coupe(self, coupe, participants):
        """Tableau à élimination directe : 1er contre dernier, 2e contre avant-dernier..."""
        tours = [date(2026, 3, 8), date(2026, 4, 5), date(2026, 5, 17)][-{8: 3, 4: 2, 2: 1}[len(participants)]:]
        n = len(participants)
        ordre = [0, 7, 3, 4, 1, 6, 2, 5] if n == 8 else [0, 3, 1, 2] if n == 4 else [0, 1]
        restants = [participants[i] for i in ordre]
        for numero_tour, jour in enumerate(tours):
            finale = numero_tour == len(tours) - 1
            vainqueurs = []
            for i in range(0, len(restants), 2):
                domicile, exterieur = restants[i], restants[i + 1]
                lieu = "Stade Hammadi Agrebi (Radès)" if finale else None
                vainqueurs.append(self.jouer_match(coupe, domicile, exterieur, jour,
                                                   HEURES[(i // 2) % len(HEURES)],
                                                   eliminatoire=True, lieu=lieu))
            restants = vainqueurs
        return restants[0]

    def jouer_match(self, competition, domicile, exterieur, jour, heure, eliminatoire=False, lieu=None):
        """Crée un match terminé + ses événements + ses statistiques, puis le valide.
        Retourne le vainqueur (utile pour la coupe)."""
        force_dom, force_ext = force(domicile.nom), force(exterieur.nom)
        buts_dom, buts_ext = generer_score(self.rng, force_dom, force_ext)

        # En coupe, pas de match nul : un but en prolongation départage les équipes
        but_prolongation = None
        if eliminatoire and buts_dom == buts_ext:
            but_prolongation = domicile if self.rng.random() < force_dom / (force_dom + force_ext) else exterieur

        date_heure = timezone.make_aware(datetime.combine(jour, time(heure, 0)))
        match = Match(
            competition=competition, equipe_domicile=domicile, equipe_exterieur=exterieur,
            date_heure=date_heure, lieu=lieu or f"Stade de {domicile.ville}", statut=Match.Statut.TERMINE,
        )
        match.full_clean()  # règles de planification (équipes inscrites, date, pas 2 matchs le même jour)
        match.save()

        # Événements (enregistrés AVANT la validation, comme dans l'application)
        for equipe, buts in [(domicile, buts_dom), (exterieur, buts_ext)]:
            self.ajouter_evenements(match, equipe, buts)
        if but_prolongation:
            buteur = self.choisir_buteur(but_prolongation)
            self.evenement(match, but_prolongation, buteur, TYPE.BUT, self.rng.randint(92, 119),
                           description="But en prolongation")
            if but_prolongation == domicile:
                buts_dom += 1
            else:
                buts_ext += 1

        # Statistiques des deux équipes (possession totale = 100 %)
        possession_dom, possession_ext = generer_possessions(self.rng, force_dom, force_ext)
        for equipe, force_equipe, buts, possession in [
            (domicile, force_dom, buts_dom, possession_dom),
            (exterieur, force_ext, buts_ext, possession_ext),
        ]:
            statistique = StatistiqueMatch(
                match=match, equipe=equipe,
                **generer_statistiques(self.rng, force_equipe, buts, possession),
            )
            statistique.full_clean()
            statistique.save()

        # Validation du résultat (le score correspond exactement aux buts enregistrés)
        match.score_domicile, match.score_exterieur = buts_dom, buts_ext
        match.valide_par = self.staff
        match.date_validation = date_heure + timedelta(hours=3)
        match.save()
        self.nb_matchs += 1

        if buts_dom == buts_ext:
            return None
        return domicile if buts_dom > buts_ext else exterieur

    def choisir_buteur(self, equipe):
        joueurs = self.joueurs[equipe.pk]
        poids = [POIDS_BUTEUR.get(joueur.poste, 0) for joueur in joueurs]
        if sum(poids) == 0:
            poids = [1] * len(joueurs)
        return self.rng.choices(joueurs, weights=poids)[0]

    def ajouter_evenements(self, match, equipe, buts):
        """Buts (dont quelques penalties), cartons et un remplacement."""
        joueurs = self.joueurs[equipe.pk]
        for minute in sorted(self.rng.sample(range(1, 91), buts)):
            type_but = TYPE.PENALTY if self.rng.random() < 0.12 else TYPE.BUT
            self.evenement(match, equipe, self.choisir_buteur(equipe), type_but, minute)

        for _ in range(self.rng.randint(0, 3)):
            self.evenement(match, equipe, self.rng.choice(joueurs), TYPE.CARTON_JAUNE,
                           self.rng.randint(10, 90))
        if self.rng.random() < 0.06:
            self.evenement(match, equipe, self.rng.choice(joueurs), TYPE.CARTON_ROUGE,
                           self.rng.randint(30, 90))

        joueurs_de_champ = [j for j in joueurs if j.poste != Joueur.Poste.GARDIEN]
        if len(joueurs_de_champ) >= 2:
            sortant, entrant = self.rng.sample(joueurs_de_champ, 2)
            self.evenement(match, equipe, sortant, TYPE.REMPLACEMENT, self.rng.randint(55, 80),
                           entrant=entrant)

    def evenement(self, match, equipe, joueur, type_evenement, minute, entrant=None, description=""):
        evenement = EvenementMatch(match=match, equipe=equipe, joueur=joueur, joueur_entrant=entrant,
                                   type_evenement=type_evenement, minute=minute, description=description)
        evenement.full_clean()  # mêmes règles que dans le formulaire
        evenement.save()
        self.nb_evenements += 1

    # ------------------------------------------------------------------
    # Suppression (--vider / --supprimer)
    # ------------------------------------------------------------------

    def supprimer_competitions_test(self):
        """Supprime les compétitions de test (et en cascade UNIQUEMENT leurs matchs)."""
        competitions = Competition.objects.filter(nom__in=COMPETITIONS_TEST, description__contains=MARQUEUR)
        nb_matchs = Match.objects.filter(competition__in=competitions).count()
        competitions.delete()
        return nb_matchs

    def supprimer_tout(self):
        """Supprime tout ce que la commande a créé (y compris les anciennes données « (démo) »)."""
        nb_matchs = self.supprimer_competitions_test()

        # Anciennes données de démo (versions précédentes de la commande)
        anciennes = Competition.objects.filter(nom__endswith=" (démo)")
        equipes_demo = Equipe.objects.filter(nom__endswith=" (démo)")
        matchs_demo = Match.objects.filter(
            Q(competition__in=anciennes) | Q(equipe_domicile__in=equipes_demo) | Q(equipe_exterieur__in=equipes_demo)
        )
        nb_matchs += matchs_demo.count()
        matchs_demo.delete()
        anciennes.delete()
        Joueur.objects.filter(email__startswith="demo.joueur", email__endswith=DOMAINE_EMAIL_TEST).delete()

        # Joueurs de test, puis équipes créées par la commande (reconnues par leur description)
        nb_joueurs, _ = Joueur.objects.filter(
            email__startswith=PREFIXE_EMAIL_TEST, email__endswith=DOMAINE_EMAIL_TEST
        ).delete()
        equipes_conservees = []
        nb_equipes = 0
        for equipe in list(Equipe.objects.filter(description=MARQUEUR)) + list(equipes_demo):
            try:
                with transaction.atomic():
                    equipe.delete()
                nb_equipes += 1
            except ProtectedError:
                # L'équipe a été utilisée dans un match ajouté par quelqu'un : on la garde
                equipes_conservees.append(equipe.nom)

        self.stdout.write(self.style.SUCCESS(
            f"Données de test supprimées : {nb_matchs} matchs, {nb_equipes} équipes."
        ))
        if equipes_conservees:
            self.stdout.write("Équipes conservées car utilisées dans d'autres matchs : "
                              + ", ".join(equipes_conservees))
        self.stdout.write("Les données de l'équipe n'ont pas été modifiées.")
