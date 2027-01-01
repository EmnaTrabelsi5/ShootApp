"""
Invente les statistiques individuelles des matchs tunisiens de test, pour la démonstration.

    python manage.py stats_demo_tunisie --simulation -> affiche ce qui serait fait, sans rien enregistrer
    python manage.py stats_demo_tunisie              -> crée les statistiques
    python manage.py stats_demo_tunisie --supprimer  -> supprime uniquement ces statistiques

Seules les compétitions « Données de test générées par la commande remplir_bd » sont concernées,
et seulement leurs matchs validés sans aucune statistique individuelle.

Repris des événements déjà en base : buts, penalties, cartons, remplacements.
Inventés : présence, minutes, passes décisives, tirs (jamais plus que les tirs de l'équipe).
Scores, événements et statistiques d'équipe ne sont jamais modifiés.
"""
import random

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from competitionApp.models import Competition, EvenementMatch
from joueurApp.models import Joueur, Performance
from scoutApp.stats_demo import MOTIF, ajouter_mention, performances_demo, retirer_mention

MARQUE_TEST = "Données de test générées par la commande remplir_bd"
TYPE = EvenementMatch.TypeEvenement
POIDS_TIRS = {"GB": 0, "DEF": 1, "MIL": 3, "ATT": 6}
POIDS_PASSES = {"GB": 0.1, "DEF": 1, "MIL": 4, "ATT": 3}


class Command(BaseCommand):
    help = "Invente des statistiques individuelles, signalées comme telles, pour les matchs tunisiens de test."

    def add_arguments(self, parser):
        choix = parser.add_mutually_exclusive_group()
        choix.add_argument("--simulation", action="store_true", help="N'enregistre rien.")
        choix.add_argument("--supprimer", action="store_true", help="Supprime les statistiques inventées.")

    @transaction.atomic
    def handle(self, *args, **options):
        if options["supprimer"]:
            return self.supprimer()

        competitions = list(Competition.objects.filter(description__contains=MARQUE_TEST).order_by("pk"))
        if not competitions:
            raise CommandError("Aucune compétition de test (commande remplir_bd) dans cette base.")
        if any(MOTIF.search(c.description) for c in competitions):
            raise CommandError("Ces statistiques existent déjà. Pour les refaire : --supprimer, puis relancez.")

        self.rng = random.Random(2026)   # graine fixe : toujours les mêmes données
        # Certains joueurs sont plus souvent alignés, tirent ou passent plus que d'autres
        self.profils = {}
        total = 0
        for competition in competitions:
            lignes = []
            matchs = (
                competition.matchs.filter(valide_par__isnull=False, performances__isnull=True)
                .order_by("date_heure", "pk").prefetch_related("evenements", "statistiques")
            )
            for match in matchs:
                for equipe_id in (match.equipe_domicile_id, match.equipe_exterieur_id):
                    lignes += self.lignes_equipe(match, equipe_id)
            self.stdout.write(f"{competition.nom} : {len(lignes)} ligne(s) sur {len(matchs)} match(s).")
            total += len(lignes)
            if options["simulation"] or not lignes:
                continue
            pks = [p.pk for p in Performance.objects.bulk_create(lignes)]
            if max(pks) - min(pks) + 1 != len(pks):   # la suppression repose sur cette plage de numéros
                raise CommandError("Numérotation inattendue : rien n'a été enregistré.")
            competition.description = ajouter_mention(competition.description, min(pks), max(pks))
            competition.save(update_fields=["description"])

        if options["simulation"]:
            self.stdout.write("Simulation : rien n'a été enregistré.")
        else:
            self.stdout.write(self.style.SUCCESS(f"{total} ligne(s) de démonstration créée(s)."))

    def supprimer(self):
        competitions = list(Competition.objects.filter(description__contains="[stats-demo:"))
        nombre, _ = performances_demo(competitions).delete()
        for competition in competitions:
            competition.description = retirer_mention(competition.description)
            competition.save(update_fields=["description"])
        self.stdout.write(self.style.SUCCESS(f"{nombre} ligne(s) de démonstration supprimée(s)."))

    def profil(self, joueur):
        if joueur.pk not in self.profils:
            hasard = random.Random(joueur.pk)
            self.profils[joueur.pk] = {
                "presence": hasard.uniform(0.75, 1),
                "tirs": POIDS_TIRS[joueur.poste] * hasard.uniform(0.4, 1.6),
                "passes": POIDS_PASSES[joueur.poste] * hasard.uniform(0.4, 1.6),
            }
        return self.profils[joueur.pk]

    def lignes_equipe(self, match, equipe_id):
        evenements = [e for e in match.evenements.all() if e.equipe_id == equipe_id]
        cites = {pk for e in evenements for pk in (e.joueur_id, e.joueur_entrant_id) if pk}
        duree = 120 if any(e.minute > 90 for e in match.evenements.all()) else 90

        effectif = Joueur.objects.filter(is_active=True, equipe_id=equipe_id).order_by("pk")
        presents = [j for j in effectif if j.pk in cites or self.rng.random() < self.profil(j)["presence"]]
        presents = sorted(presents, key=lambda j: (j.pk not in cites, j.pk))[:14]
        titulaires = 0
        fiches = {}
        for joueur in presents:
            siens = [e for e in evenements if e.joueur_id == joueur.pk]
            actions = [e.minute for e in siens if e.type_evenement != TYPE.REMPLACEMENT]
            entree = next((e.minute for e in evenements if e.joueur_entrant_id == joueur.pk), None)
            sortie = next((e.minute for e in siens if e.type_evenement == TYPE.CARTON_ROUGE), None) or next(
                (e.minute for e in siens if e.type_evenement == TYPE.REMPLACEMENT), None)
            # Un but ou un carton hors de sa période de jeu contredirait le remplacement : on suit le but
            if entree is not None and any(minute < entree for minute in actions):
                entree = None
            if sortie is not None and any(minute > sortie for minute in actions):
                sortie = None
            titulaire = entree is None and titulaires < 11
            titulaires += titulaire
            if not titulaire and entree is None:
                entree = self.rng.randint(55, 80)
            debut, fin = min(entree or 0, duree - 1), min(sortie or duree, duree)
            fiches[joueur.pk] = {
                "joueur": joueur, "debut": debut, "fin": max(fin, debut + 1),
                "ligne": Performance(
                    joueur=joueur, match=match, titulaire=titulaire,
                    minutes_jouees=max(fin, debut + 1) - debut,
                    buts=sum(e.type_evenement in (TYPE.BUT, TYPE.PENALTY) for e in siens),
                    cartons_jaunes=sum(e.type_evenement == TYPE.CARTON_JAUNE for e in siens),
                    cartons_rouges=sum(e.type_evenement == TYPE.CARTON_ROUGE for e in siens),
                ),
            }
        self.passes_decisives(evenements, fiches)
        self.tirs(match, equipe_id, fiches)
        return [fiche["ligne"] for fiche in fiches.values()]

    def passes_decisives(self, evenements, fiches):
        """Environ 7 buts sur 10 viennent d'une passe d'un coéquipier présent à cette minute ; jamais un penalty."""
        for but in evenements:
            if but.type_evenement != TYPE.BUT or self.rng.random() > 0.7:
                continue
            passeurs = [f for pk, f in fiches.items() if pk != but.joueur_id and f["debut"] <= but.minute <= f["fin"]]
            if passeurs:
                poids = [self.profil(f["joueur"])["passes"] for f in passeurs]
                self.rng.choices(passeurs, poids)[0]["ligne"].passes_decisives += 1

    def tirs(self, match, equipe_id, fiches):
        """Chaque but est un tir ; le reste est une part des tirs de l'équipe, selon le nombre de joueurs connus."""
        buts = 0
        for fiche in fiches.values():
            fiche["ligne"].tirs = fiche["ligne"].buts
            buts += fiche["ligne"].buts
        tirs_equipe = next((s.tirs for s in match.statistiques.all() if s.equipe_id == equipe_id), 0)
        poids = [self.profil(f["joueur"])["tirs"] * f["ligne"].minutes_jouees for f in fiches.values()]
        if tirs_equipe <= buts or not any(poids):
            return
        reste = round((tirs_equipe - buts) * min(1, len(fiches) / 11))
        for fiche in self.rng.choices(list(fiches.values()), poids, k=reste):
            fiche["ligne"].tirs += 1
