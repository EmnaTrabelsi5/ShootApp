"""
Complète les matchs dont la date est passée mais qui ne sont pas « joués » dans la base.

    python manage.py completer_matchs              -> complète les matchs passés
    python manage.py completer_matchs --simulation -> affiche ce qui serait fait, sans rien enregistrer
    python manage.py completer_matchs --garder 2   -> laisse les 2 derniers matchs « Terminé », non validés

Pour chaque match passé (programmé ou en cours depuis plus de 2 h), ou terminé sans données :
  - statut « Terminé » et score réaliste (selon la force des équipes) ;
  - événements cohérents avec le score : buts / penalties, cartons, un remplacement ;
  - statistiques des deux équipes (possession totale = 100 %) ;
  - performances des joueurs (titulaires, minutes, buts, cartons) ;
  - résultat validé par un compte Staff.
Les N derniers matchs (--garder, 2 par défaut) restent « Terminé » et non validés, SANS
statistiques : ils servent à montrer l'import (StatsBomb / CSV) puis la validation.

Matchs d'une compétition « rejouée StatsBomb » (commande preparer_statsbomb) : le score réel
StatsBomb est repris, sans événements ni statistiques (ils s'importent depuis StatsBomb).

Jamais modifiés : matchs reportés ou annulés, matchs déjà validés (on leur ajoute seulement
les statistiques manquantes), matchs à venir.
"""
import random
import re
from datetime import date, timedelta

from django.core.management.base import CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from competitionApp.donnees_test import force, generer_possessions, generer_score, generer_statistiques
from competitionApp.management.commands.remplir_bd import Command as RemplirBd
from competitionApp.models import CorrespondanceEquipe, EvenementMatch, Match, SourceDonnees, StatistiqueMatch
from joueurApp.models import Joueur, Performance

DUREE_MATCH = timedelta(hours=2)
MOTIF_STATSBOMB = re.compile(r"statsbomb:(\d+):(\d+)")
TYPE = EvenementMatch.TypeEvenement


class Command(RemplirBd):
    help = "Complète les matchs dont la date est passée (score, événements, statistiques, validation)."

    def add_arguments(self, parser):
        parser.add_argument("--simulation", action="store_true", help="N'enregistre rien.")
        parser.add_argument("--garder", type=int, default=2,
                            help="Nombre de derniers matchs laissés « Terminé » non validés (défaut 2).")

    def handle(self, *args, **options):
        maintenant = timezone.now()
        self.rng = random.Random(2026)
        self.nb_evenements = 0
        self.staff = self.compte_validation()
        self.joueurs = {}
        self.scores_statsbomb = {}

        a_jouer = list(
            Match.objects.select_related("competition", "equipe_domicile", "equipe_exterieur")
            .filter(date_heure__lte=maintenant - DUREE_MATCH)
            .filter(
                Q(statut__in=[Match.Statut.PROGRAMME, Match.Statut.EN_COURS])
                | Q(statut=Match.Statut.TERMINE, valide_par__isnull=True, statistiques__isnull=True)
            )
            .distinct()
            .order_by("date_heure")
        )
        sans_stats_valides = list(
            Match.objects.filter(valide_par__isnull=False, statistiques__isnull=True).distinct()
        )
        # Compétition rejouée StatsBomb : seuls les matchs pas encore terminés reçoivent leur score réel
        statsbomb = [m for m in a_jouer if self.reference_statsbomb(m) and m.statut != Match.Statut.TERMINE]
        normaux = [m for m in a_jouer if not self.reference_statsbomb(m)]
        garder = set(m.pk for m in normaux[-options["garder"]:]) if options["garder"] > 0 else set()

        self.stdout.write(
            f"{len(normaux)} match(s) passé(s) à compléter ({len(garder)} laissé(s) non validé(s)), "
            f"{len(statsbomb)} match(s) StatsBomb à terminer, "
            f"{len(sans_stats_valides)} match(s) validé(s) sans statistiques."
        )
        if options["simulation"]:
            for m in a_jouer:
                self.stdout.write(f"  · {m}  [{m.get_statut_display()}]")
            self.stdout.write(self.style.WARNING("Simulation : rien n'a été enregistré."))
            return

        with transaction.atomic():
            for match in normaux:
                self.completer(match, valider=match.pk not in garder)
            for match in statsbomb:
                self.terminer_statsbomb(match)
            for match in sans_stats_valides:
                self.ajouter_statistiques(match, match.score_domicile or 0, match.score_exterieur or 0)

        self.stdout.write(self.style.SUCCESS(
            f"Terminé : {len(normaux)} match(s) complété(s), {self.nb_evenements} événement(s) ajouté(s), "
            f"{len(statsbomb)} match(s) StatsBomb prêt(s) pour l'import. Validation par {self.staff.email}."
        ))

    # ------------------------------------------------------------------
    def reference_statsbomb(self, match):
        trouve = MOTIF_STATSBOMB.search(match.competition.description or "")
        return (int(trouve.group(1)), int(trouve.group(2))) if trouve else None

    def joueurs_de(self, equipe):
        if equipe.pk not in self.joueurs:
            self.joueurs[equipe.pk] = self.preparer_joueurs(equipe)
        return self.joueurs[equipe.pk]

    def completer(self, match, valider=True):
        """Match normal : score, événements, statistiques, performances, validation."""
        dom, ext = match.equipe_domicile, match.equipe_exterieur
        self.joueurs_de(dom), self.joueurs_de(ext)
        if match.score_domicile is None or match.score_exterieur is None:
            match.score_domicile, match.score_exterieur = generer_score(self.rng, force(dom.nom), force(ext.nom))
        match.statut = Match.Statut.TERMINE
        match.save()

        # Événements : seulement si le match n'en a pas encore (sinon on garde ceux saisis)
        if not match.evenements.exists():
            for equipe, buts in [(dom, match.score_domicile), (ext, match.score_exterieur)]:
                self.ajouter_evenements(match, equipe, buts)

        if valider:
            self.ajouter_statistiques(match, match.score_domicile, match.score_exterieur)
            self.ajouter_performances(match)
            match.valide_par = self.staff
            match.date_validation = match.date_heure + timedelta(hours=3)
            match.save()

    def ajouter_statistiques(self, match, buts_dom, buts_ext):
        if match.statistiques.exists():
            return
        dom, ext = match.equipe_domicile, match.equipe_exterieur
        poss_dom, poss_ext = generer_possessions(self.rng, force(dom.nom), force(ext.nom))
        for equipe, buts, possession in [(dom, buts_dom, poss_dom), (ext, buts_ext, poss_ext)]:
            stat = StatistiqueMatch(match=match, equipe=equipe,
                                    **generer_statistiques(self.rng, force(equipe.nom), buts, possession))
            if match.est_valide:
                # Match déjà validé : la règle « pas de saisie après validation » vise les utilisateurs ;
                # on vérifie quand même les valeurs (bornes, unicité) avant d'ajouter les stats manquantes.
                stat.clean_fields()
                stat.validate_unique()
                stat.validate_constraints()
            else:
                stat.full_clean()
            stat.save()

    def ajouter_performances(self, match):
        """Une ligne de performance par joueur de l'effectif (11 au plus), cohérente avec les événements."""
        for equipe in [match.equipe_domicile, match.equipe_exterieur]:
            evenements = list(match.evenements.filter(equipe=equipe))
            for k, joueur in enumerate(self.joueurs_de(equipe)[:11]):
                if Performance.objects.filter(joueur=joueur, match=match).exists():
                    continue
                buts = sum(1 for e in evenements if e.joueur_id == joueur.pk and e.type_evenement in (TYPE.BUT, TYPE.PENALTY))
                Performance.objects.create(
                    joueur=joueur, match=match, titulaire=True, minutes_jouees=90,
                    buts=buts, passes_decisives=self.rng.choice([0, 0, 0, 1]) if k else 0,
                    tirs=buts + self.rng.randint(0, 2),
                    cartons_jaunes=sum(1 for e in evenements if e.joueur_id == joueur.pk and e.type_evenement == TYPE.CARTON_JAUNE),
                    cartons_rouges=sum(1 for e in evenements if e.joueur_id == joueur.pk and e.type_evenement == TYPE.CARTON_ROUGE),
                )

    def terminer_statsbomb(self, match):
        """Compétition rejouée : on reprend le score réel StatsBomb ; stats et événements s'importent."""
        cle = self.reference_statsbomb(match)
        if cle not in self.scores_statsbomb:
            from competitionApp import sources

            try:
                liste = sources.matchs_statsbomb(*cle)
            except sources.ErreurSource as erreur:
                raise CommandError(f"StatsBomb injoignable ({erreur}) : relancez avec une connexion Internet.")
            noms = {c.equipe_id: c.nom_externe for c in CorrespondanceEquipe.objects.filter(source=SourceDonnees.STATSBOMB)}
            self.scores_statsbomb[cle] = (liste, noms)
        liste, noms = self.scores_statsbomb[cle]
        dom, ext = noms.get(match.equipe_domicile_id), noms.get(match.equipe_exterieur_id)
        # Deux équipes peuvent se rencontrer deux fois (groupe puis match pour la 3e place) :
        # on prend le match StatsBomb dont la date décalée est la plus proche de celle du match.
        trouve = re.search(r"decalage:(-?\d+)", match.competition.description or "")
        decalage = timedelta(days=int(trouve.group(1))) if trouve else timedelta(0)
        jour = timezone.localtime(match.date_heure).date()
        candidats = [m for m in liste if m["domicile"] == dom and m["exterieur"] == ext]
        reel = min(
            candidats,
            key=lambda m: abs((date.fromisoformat(m["date"]) + decalage - jour).days),
            default=None,
        )
        if reel is None:
            self.stdout.write(self.style.WARNING(f"  Match StatsBomb introuvable pour {match} : ignoré."))
            return
        match.score_domicile, match.score_exterieur = reel["score_domicile"], reel["score_exterieur"]
        match.statut = Match.Statut.TERMINE
        match.save()
