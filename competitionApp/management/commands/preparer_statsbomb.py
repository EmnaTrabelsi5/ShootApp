"""
Crée dans la saison actuelle une VRAIE compétition rejouée avec les données ouvertes StatsBomb
(dépôt GitHub hudl/open-data) : ses vrais clubs, ses vrais stades, ses vrais scores.

    python manage.py preparer_statsbomb                 -> Bundesliga 2015/2016 complète (par défaut)
    python manage.py preparer_statsbomb --liste         -> compétitions StatsBomb disponibles
    python manage.py preparer_statsbomb --supprimer     -> supprime toutes les données créées par la commande
    python manage.py preparer_statsbomb --vider         -> supprime puis recrée la compétition
    python manage.py preparer_statsbomb --competition 43 --saison 106   -> autre compétition

Ce que fait la commande :
1. Crée les vrais clubs de la compétition (« Bayer Leverkusen », « Bayern Munich »…, pays Allemagne,
   niveau « Bundesliga ») ; les clubs tunisiens et les équipes des collègues ne sont jamais modifiés.
2. Associe chaque nom StatsBomb à son club : l'étape « Correspondance » de l'import devient automatique.
3. Crée la compétition et TOUS ses matchs, dans le vrai stade, décalés d'un nombre entier de
   semaines (même jour de la semaine) pour que la saison d'origine tombe sur la saison actuelle
   (août 2015 -> août 2026). L'import ne contrôle pas la date, seulement les équipes et le score.
4. Matchs déjà passés : « Terminé » avec le VRAI score, non validés, sans statistiques
   → onglet Statistiques → Importer les statistiques → StatsBomb → même match.
   Matchs à venir : « Programmé » ; une fois passés, « completer_matchs » leur donne leur vrai score.
5. Supprime les anciennes compétitions rejouées, les équipes et les joueurs que les commandes
   StatsBomb avaient créés et qui ne servent plus, et leurs associations.

Ensuite : « python manage.py evenements_statsbomb » ajoute aux matchs déjà joués les vrais
joueurs, événements, performances et statistiques.

Pourquoi 2015/2016 : c'est une saison COMPLÈTE dans les données ouvertes StatsBomb (306 matchs,
18 clubs), donc le classement est réaliste. La Bundesliga 2023/2024 (--saison 281) ne contient
que les 34 matchs du Bayer Leverkusen. Vérifiez les identifiants avec --liste.
"""
from datetime import date, datetime, time, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from django.contrib.admin.utils import NestedObjects

from competitionApp import sources
from competitionApp.calendrier import saison_de
from competitionApp.ecussons import donner_ecusson, est_ecusson_genere
from competitionApp.models import Competition, CorrespondanceEquipe, Match, SourceDonnees
from equipeApp.models import Equipe
from joueurApp.models import Joueur

MARQUEUR = "Compétition rejouée avec les données ouvertes StatsBomb (commande preparer_statsbomb)."
MARQUEUR_EQUIPE = "Équipe réelle créée pour les données StatsBomb (commande preparer_statsbomb)."

# Clubs : nom StatsBomb -> (nom affiché, ville, pays, niveau)
CLUBS_ALLEMANDS = {
    "Bayer Leverkusen": "Leverkusen", "Bayern Munich": "Munich", "FC Bayern München": "Munich",
    "Borussia Dortmund": "Dortmund", "RB Leipzig": "Leipzig", "VfB Stuttgart": "Stuttgart",
    "Eintracht Frankfurt": "Francfort", "Hoffenheim": "Sinsheim", "TSG Hoffenheim": "Sinsheim",
    "1899 Hoffenheim": "Sinsheim", "Heidenheim": "Heidenheim", "FC Heidenheim": "Heidenheim",
    "1. FC Heidenheim": "Heidenheim", "Werder Bremen": "Brême", "SV Werder Bremen": "Brême",
    "Freiburg": "Fribourg-en-Brisgau", "SC Freiburg": "Fribourg-en-Brisgau", "Augsburg": "Augsbourg",
    "FC Augsburg": "Augsbourg", "Wolfsburg": "Wolfsburg", "VfL Wolfsburg": "Wolfsburg",
    "Mainz 05": "Mayence", "FSV Mainz 05": "Mayence", "1. FSV Mainz 05": "Mayence",
    "Borussia Mönchengladbach": "Mönchengladbach", "Union Berlin": "Berlin", "1. FC Union Berlin": "Berlin",
    "Bochum": "Bochum", "VfL Bochum": "Bochum", "VfL Bochum 1848": "Bochum",
    "FC Köln": "Cologne", "1. FC Köln": "Cologne", "Köln": "Cologne",
    "Darmstadt 98": "Darmstadt", "SV Darmstadt 98": "Darmstadt",
    # Bundesliga 2015/2016
    "Schalke 04": "Gelsenkirchen", "FC Schalke 04": "Gelsenkirchen", "Hertha Berlin": "Berlin",
    "Hertha BSC": "Berlin", "Hamburger SV": "Hambourg", "Hamburg": "Hambourg", "Ingolstadt": "Ingolstadt",
    "FC Ingolstadt 04": "Ingolstadt", "Hannover 96": "Hanovre", "Hannover": "Hanovre",
    "Borussia M'gladbach": "Mönchengladbach", "Borussia Monchengladbach": "Mönchengladbach",
    "Bayer 04 Leverkusen": "Leverkusen", "Eintracht Frankfurt am Main": "Francfort",
}

# Nom StatsBomb -> (nom en français, ville, pays)
EQUIPES_REELLES = {
    "Qatar": ("Qatar", "Doha", "Qatar"), "Ecuador": ("Équateur", "Quito", "Équateur"),
    "Senegal": ("Sénégal", "Dakar", "Sénégal"), "Netherlands": ("Pays-Bas", "Amsterdam", "Pays-Bas"),
    "England": ("Angleterre", "Londres", "Angleterre"), "Iran": ("Iran", "Téhéran", "Iran"),
    "United States": ("États-Unis", "Washington", "États-Unis"), "Wales": ("Pays de Galles", "Cardiff", "Pays de Galles"),
    "Argentina": ("Argentine", "Buenos Aires", "Argentine"), "Saudi Arabia": ("Arabie saoudite", "Riyad", "Arabie saoudite"),
    "Mexico": ("Mexique", "Mexico", "Mexique"), "Poland": ("Pologne", "Varsovie", "Pologne"),
    "France": ("France", "Paris", "France"), "Australia": ("Australie", "Canberra", "Australie"),
    "Denmark": ("Danemark", "Copenhague", "Danemark"), "Tunisia": ("Tunisie", "Tunis", "Tunisie"),
    "Spain": ("Espagne", "Madrid", "Espagne"), "Costa Rica": ("Costa Rica", "San José", "Costa Rica"),
    "Germany": ("Allemagne", "Berlin", "Allemagne"), "Japan": ("Japon", "Tokyo", "Japon"),
    "Belgium": ("Belgique", "Bruxelles", "Belgique"), "Canada": ("Canada", "Ottawa", "Canada"),
    "Morocco": ("Maroc", "Rabat", "Maroc"), "Croatia": ("Croatie", "Zagreb", "Croatie"),
    "Brazil": ("Brésil", "Brasília", "Brésil"), "Serbia": ("Serbie", "Belgrade", "Serbie"),
    "Switzerland": ("Suisse", "Berne", "Suisse"), "Cameroon": ("Cameroun", "Yaoundé", "Cameroun"),
    "Portugal": ("Portugal", "Lisbonne", "Portugal"), "Ghana": ("Ghana", "Accra", "Ghana"),
    "Uruguay": ("Uruguay", "Montevideo", "Uruguay"), "South Korea": ("Corée du Sud", "Séoul", "Corée du Sud"),
    "Korea Republic": ("Corée du Sud", "Séoul", "Corée du Sud"),
    # Euro (si une autre compétition est choisie)
    "Scotland": ("Écosse", "Édimbourg", "Écosse"), "Hungary": ("Hongrie", "Budapest", "Hongrie"),
    "Italy": ("Italie", "Rome", "Italie"), "Albania": ("Albanie", "Tirana", "Albanie"),
    "Slovenia": ("Slovénie", "Ljubljana", "Slovénie"), "Romania": ("Roumanie", "Bucarest", "Roumanie"),
    "Ukraine": ("Ukraine", "Kiev", "Ukraine"), "Slovakia": ("Slovaquie", "Bratislava", "Slovaquie"),
    "Austria": ("Autriche", "Vienne", "Autriche"), "Turkey": ("Turquie", "Ankara", "Turquie"),
    "Türkiye": ("Turquie", "Ankara", "Turquie"), "Georgia": ("Géorgie", "Tbilissi", "Géorgie"),
    "Czech Republic": ("Tchéquie", "Prague", "Tchéquie"), "Czechia": ("Tchéquie", "Prague", "Tchéquie"),
    "Northern Ireland": ("Irlande du Nord", "Belfast", "Irlande du Nord"),
    "Republic of Ireland": ("Irlande", "Dublin", "Irlande"), "Finland": ("Finlande", "Helsinki", "Finlande"),
    "Sweden": ("Suède", "Stockholm", "Suède"), "Russia": ("Russie", "Moscou", "Russie"),
    "North Macedonia": ("Macédoine du Nord", "Skopje", "Macédoine du Nord"), "Iceland": ("Islande", "Reykjavik", "Islande"),
    "Nigeria": ("Nigeria", "Abuja", "Nigeria"), "Egypt": ("Égypte", "Le Caire", "Égypte"),
    "Peru": ("Pérou", "Lima", "Pérou"), "Colombia": ("Colombie", "Bogota", "Colombie"),
    "Panama": ("Panama", "Panama", "Panama"),
}


def nom_competition(libelle):
    """« FIFA World Cup · 2022 » -> « Coupe du monde FIFA 2022 »."""
    traductions = {"FIFA World Cup": "Coupe du monde FIFA", "UEFA Euro": "Euro UEFA",
                   "Women's World Cup": "Coupe du monde féminine", "UEFA Women's Euro": "Euro féminin UEFA",
                   "Copa America": "Copa América", "African Cup of Nations": "Coupe d'Afrique des nations"}
    traductions["1. Bundesliga"] = "Bundesliga"
    nom, _, saison = libelle.partition(" · ")
    return f"{traductions.get(nom, nom)} {saison}".strip()


class Command(BaseCommand):
    help = "Crée une compétition réelle rejouée avec les données StatsBomb (vraies équipes, vrais scores)."

    def add_arguments(self, parser):
        parser.add_argument("--competition", type=int, default=9, help="Identifiant StatsBomb (défaut 9 = 1. Bundesliga).")
        parser.add_argument("--saison", type=int, default=27, help="Identifiant de saison StatsBomb (défaut 27 = 2015/2016).")
        parser.add_argument("--vider", action="store_true", help="Supprime la compétition rejouée puis la recrée.")
        parser.add_argument("--supprimer", action="store_true",
                            help="Supprime toutes les compétitions rejouées et les équipes créées par la commande, sans rien recréer.")
        parser.add_argument("--liste", action="store_true", help="Affiche les compétitions StatsBomb disponibles.")

    def handle(self, *args, **opts):
        c_id, s_id = opts["competition"], opts["saison"]
        if opts["supprimer"]:
            with transaction.atomic():
                self.nettoyer_anciennes(None, True)
            self.stdout.write(self.style.SUCCESS("Données StatsBomb rejouées supprimées."))
            return
        try:
            if opts["liste"]:
                for c in sources.competitions_statsbomb():
                    self.stdout.write(f"  --competition {c['competition_id']} --saison {c['season_id']}   {c['libelle']}")
                return
            brutes = sources.telecharger_json(f"matches/{int(c_id)}/{int(s_id)}.json")
            libelle = next((c["libelle"] for c in sources.competitions_statsbomb()
                            if c["competition_id"] == c_id and c["season_id"] == s_id), f"StatsBomb {c_id}-{s_id}")
        except sources.ErreurSource as erreur:
            raise CommandError(f"{erreur} (une connexion Internet est nécessaire).")
        matchs_sb = sorted(
            (self.lire(m) for m in brutes if m.get("home_team") and m.get("away_team")),
            key=lambda m: (m["date"], m["heure"]),
        )
        if not matchs_sb:
            raise CommandError("Aucun match StatsBomb pour cette compétition / saison.")

        reference = f"statsbomb:{c_id}:{s_id}"
        self.allemande = "Bundesliga" in libelle
        decalage = self.decalage(matchs_sb)
        with transaction.atomic():
            self.nettoyer_anciennes(reference, opts["vider"])
            equipes = {nom: self.equipe_reelle(nom) for m in matchs_sb for nom in (m["domicile"], m["exterieur"])}
            for nom, equipe in equipes.items():
                CorrespondanceEquipe.objects.update_or_create(
                    source=SourceDonnees.STATSBOMB, nom_externe=nom, defaults={"equipe": equipe})

            debut = matchs_sb[0]["date"] + decalage
            fin = matchs_sb[-1]["date"] + decalage
            championnat = all(nom in CLUBS_ALLEMANDS or nom not in EQUIPES_REELLES for nom in equipes)
            competition = Competition.objects.create(
                nom=f"{nom_competition(libelle)} · rejouée"[:150], type="Championnat" if championnat else "Coupe",
                date_debut=debut, date_fin=fin,
                description=(f"{nom_competition(libelle)} rejouée dans la saison actuelle (dates décalées de "
                             f"{decalage.days // 7} semaines). {MARQUEUR} Source : {libelle} "
                             f"[{reference}] [decalage:{decalage.days}]"),
            )
            competition.equipes.set(set(equipes.values()))

            maintenant, joues = timezone.now(), 0
            for m in matchs_sb:
                match = Match(
                    competition=competition,
                    equipe_domicile=equipes[m["domicile"]], equipe_exterieur=equipes[m["exterieur"]],
                    date_heure=timezone.make_aware(datetime.combine(m["date"] + decalage, m["heure"])),
                    lieu=m["stade"],
                )
                match.full_clean()
                if match.date_heure + timedelta(hours=2) <= maintenant:
                    match.statut = Match.Statut.TERMINE
                    match.score_domicile, match.score_exterieur = m["score_domicile"], m["score_exterieur"]
                    joues += 1
                match.save()

        self.stdout.write(self.style.SUCCESS(
            f"« {competition.nom} » créée : {len(matchs_sb)} matchs du {debut:%d/%m/%Y} au {fin:%d/%m/%Y}, "
            f"{len(equipes)} équipes réelles ; {joues} matchs terminés avec le vrai score (prêts pour l'import), "
            f"{len(matchs_sb) - joues} programmés."
        ))
        self.stdout.write(
            "Import : ouvrez un match terminé → Statistiques → Importer les statistiques → StatsBomb → "
            f"« {libelle} » → le même match (mêmes équipes, même score)."
        )

    # ------------------------------------------------------------------
    @staticmethod
    def lire(m):
        heure = (m.get("kick_off") or "18:00")[:5]
        try:
            h, mi = (int(x) for x in heure.split(":"))
        except ValueError:
            h, mi = 18, 0
        return {
            "date": date.fromisoformat(m["match_date"]),
            "heure": time(h, mi),
            "domicile": m["home_team"]["home_team_name"],
            "exterieur": m["away_team"]["away_team_name"],
            "score_domicile": m.get("home_score"),
            "score_exterieur": m.get("away_score"),
            "stade": ((m.get("stadium") or {}).get("name") or "")[:150],
        }

    def decalage(self, matchs_sb):
        """Nombre entier de semaines (même jour de la semaine) qui amène la saison d'origine
        sur la saison actuelle : août 2015 -> août 2026."""
        annees = saison_de(timezone.localdate()) - saison_de(matchs_sb[0]["date"])
        return timedelta(weeks=round(annees * 365.25 / 7))

    def equipe_reelle(self, nom_sb):
        if nom_sb in CLUBS_ALLEMANDS:
            nom, ville, pays, niveau = nom_sb, CLUBS_ALLEMANDS[nom_sb], "Allemagne", "Bundesliga"
        elif nom_sb in EQUIPES_REELLES:
            nom, ville, pays = EQUIPES_REELLES[nom_sb]
            niveau = "Sélection nationale"
        elif getattr(self, "allemande", False):
            nom, ville, pays, niveau = nom_sb, nom_sb, "Allemagne", "Bundesliga"
        else:
            nom, ville, pays, niveau = nom_sb, nom_sb, "", "Club"
        equipe = Equipe.objects.filter(nom=nom).first()
        if equipe is None:
            equipe = Equipe.objects.create(nom=nom, ville=ville, pays=pays, niveau=niveau,
                                           description=MARQUEUR_EQUIPE)
            donner_ecusson(equipe)      # écusson original aux couleurs du club (pas le logo officiel)
        return equipe

    def nettoyer_anciennes(self, reference, vider):
        """Supprime les compétitions rejouées précédentes (sans match validé), les équipes créées par
        la commande qui ne servent plus à rien d'autre, et les associations StatsBomb devenues inutiles."""
        for ancienne in Competition.objects.filter(description__contains=MARQUEUR):
            if reference and reference in ancienne.description and not vider:
                raise CommandError(f"« {ancienne.nom} » existe déjà. Pour la recréer : --vider")
            if ancienne.matchs.filter(valide_par__isnull=False).exists() and not vider:
                raise CommandError(f"« {ancienne.nom} » contient des matchs validés : relancez avec --vider "
                                   "ou --supprimer pour la supprimer quand même.")
            clubs = ancienne.equipes.exclude(description=MARQUEUR_EQUIPE)
            n = CorrespondanceEquipe.objects.filter(source=SourceDonnees.STATSBOMB, equipe__in=clubs).delete()[0]
            self.stdout.write(f"Ancienne compétition supprimée : « {ancienne.nom} » "
                              f"({ancienne.matchs.count()} matchs, {n} association(s) vers des clubs retirée(s)).")
            ancienne.delete()

        # Joueurs réels créés par la commande evenements_statsbomb (fiches sans mot de passe)
        if not Competition.objects.filter(description__contains=MARQUEUR).exists():
            fiches = Joueur.objects.filter(email__startswith="statsbomb.", email__endswith="@devai.tn")
            n = fiches.count()
            if n:
                fiches.delete()
                self.stdout.write(f"{n} fiche(s) de joueurs StatsBomb supprimée(s) (avec leurs performances).")

        supprimees = []
        for equipe in Equipe.objects.filter(description=MARQUEUR_EQUIPE):
            if self.seulement_a_nous(equipe):
                supprimees.append(equipe.nom)
                if est_ecusson_genere(equipe):
                    equipe.logo.delete(save=False)     # fichier SVG de l'écusson généré
                equipe.delete()     # supprime aussi ses associations StatsBomb
        if supprimees:
            self.stdout.write(f"{len(supprimees)} équipe(s) créée(s) par la commande supprimée(s) : "
                              + ", ".join(sorted(supprimees)))

    @staticmethod
    def seulement_a_nous(equipe):
        """Vrai si supprimer l'équipe n'emporte rien d'autre que ses associations StatsBomb
        (aucun joueur, match, staff, compétition, séance… ajouté depuis)."""
        collecteur = NestedObjects(using="default")
        collecteur.collect([equipe])
        for modele, objets in collecteur.model_objs.items():
            if modele in (Equipe, CorrespondanceEquipe):
                continue
            if objets:
                return False
        return not collecteur.protected
