from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator
from django.db import models, transaction
from django.urls import reverse
from django.utils import timezone


class Competition(models.Model):
    nom = models.CharField(max_length=150)
    type = models.CharField(max_length=50, help_text="ex : championnat, coupe, amical")
    date_debut = models.DateField()
    date_fin = models.DateField()
    description = models.TextField(blank=True)
    photo = models.ImageField(upload_to="competitions/", null=True, blank=True, verbose_name="Photo")
    # Equipe 1..N --participer-- 1..N Competition
    equipes = models.ManyToManyField("equipeApp.Equipe", related_name="competitions", blank=True)

    class Meta:
        verbose_name = "compétition"
        ordering = ["-date_debut"]

    def __str__(self):
        return self.nom

    def get_absolute_url(self):
        # Utilisée par CreateView / UpdateView pour rediriger après l'enregistrement
        return reverse("competitionApp:competition_detail", args=[self.pk])

    def clean(self):
        """Règle métier : la date de fin ne peut pas être avant la date de début."""
        if self.date_debut and self.date_fin and self.date_fin < self.date_debut:
            raise ValidationError(
                {"date_fin": "La date de fin doit être après la date de début (ou le même jour)."}
            )


class Match(models.Model):
    class Statut(models.TextChoices):
        PROGRAMME = "PROGRAMME", "Programmé"
        EN_COURS = "EN_COURS", "En cours"
        TERMINE = "TERMINE", "Terminé"
        REPORTE = "REPORTE", "Reporté"
        ANNULE = "ANNULE", "Annulé"

    # Competition --organiser-- 1..1 Match
    competition = models.ForeignKey(Competition, on_delete=models.CASCADE, related_name="matchs")
    # Equipe 0..N --jouer-- 2..2 Match
    equipe_domicile = models.ForeignKey(
        "equipeApp.Equipe", on_delete=models.PROTECT, related_name="matchs_domicile"
    )
    equipe_exterieur = models.ForeignKey(
        "equipeApp.Equipe", on_delete=models.PROTECT, related_name="matchs_exterieur"
    )
    date_heure = models.DateTimeField()
    lieu = models.CharField(max_length=150, blank=True)
    score_domicile = models.PositiveSmallIntegerField(null=True, blank=True)
    score_exterieur = models.PositiveSmallIntegerField(null=True, blank=True)
    statut = models.CharField(max_length=10, choices=Statut.choices, default=Statut.PROGRAMME)
    valide_par = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="matchs_valides",
    )
    # Date et heure de la validation (rempli automatiquement, jamais par un formulaire)
    date_validation = models.DateTimeField(null=True, blank=True, verbose_name="date de validation")
    # Numéro du match dans les données StatsBomb (rempli par preparer_statsbomb, vide pour les autres)
    reference_statsbomb = models.PositiveIntegerField(
        null=True, blank=True, unique=True, editable=False, verbose_name="référence StatsBomb"
    )

    class Meta:
        verbose_name = "match"
        verbose_name_plural = "matchs"
        ordering = ["-date_heure"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(equipe_domicile=models.F("equipe_exterieur")),
                name="match_equipes_differentes",
            )
        ]

    def __str__(self):
        return f"{self.equipe_domicile} vs {self.equipe_exterieur} ({self.date_heure:%d/%m/%Y})"

    def get_absolute_url(self):
        return reverse("competitionApp:match_detail", args=[self.pk])

    @property
    def est_valide(self):
        """Un match est validé quand un utilisateur a validé son résultat final."""
        return self.valide_par_id is not None

    @property
    def peut_etre_valide(self):
        """Le résultat se valide une seule fois, quand le match est terminé."""
        return self.statut == self.Statut.TERMINE and not self.est_valide

    def marquer_valide(self, utilisateur):
        """Enregistre QUI a validé et QUAND (la vue appelle ensuite save())."""
        self.valide_par = utilisateur
        self.date_validation = timezone.now()

    def annuler_validation(self):
        """Déverrouille le match (réservé à l'Admin). Le score saisi est conservé."""
        self.valide_par = None
        self.date_validation = None
        self.save()

    def score_selon_evenements(self):
        """Score calculé à partir des événements « But » et « Penalty » (penalty marqué).
        Sert à pré-remplir le formulaire de validation : le staff confirme ou corrige."""
        types_buts = [EvenementMatch.TypeEvenement.BUT, EvenementMatch.TypeEvenement.PENALTY]
        buts = self.evenements.filter(type_evenement__in=types_buts)
        return (
            buts.filter(equipe_id=self.equipe_domicile_id).count(),
            buts.filter(equipe_id=self.equipe_exterieur_id).count(),
        )

    @property
    def accepte_statistiques(self):
        """Les statistiques se saisissent après le match (« Terminé »), avant la validation."""
        return self.statut == self.Statut.TERMINE and not self.est_valide

    @property
    def accepte_evenements(self):
        """On enregistre des événements seulement pendant ou après le match, avant la validation."""
        return (
            self.statut in [self.Statut.EN_COURS, self.Statut.TERMINE]
            and not self.est_valide
        )

    def clean(self):
        """Règles métier vérifiées avant chaque création / modification d'un match."""
        erreurs = {}

        # On travaille avec les "_id" : si un champ n'a pas été choisi dans le
        # formulaire, accéder à self.competition provoquerait une erreur.
        if not (self.competition_id and self.equipe_domicile_id and self.equipe_exterieur_id):
            return

        # Règle 1 : les deux équipes doivent être différentes
        if self.equipe_domicile_id == self.equipe_exterieur_id:
            raise ValidationError(
                {"equipe_exterieur": "L'équipe extérieure doit être différente de l'équipe à domicile."}
            )

        # Règle 2 : les deux équipes doivent participer à la compétition
        equipes_competition = self.competition.equipes.all()
        if self.equipe_domicile not in equipes_competition:
            erreurs["equipe_domicile"] = (
                f"L'équipe {self.equipe_domicile} ne participe pas à la compétition {self.competition}."
            )
        if self.equipe_exterieur not in equipes_competition:
            erreurs["equipe_exterieur"] = (
                f"L'équipe {self.equipe_exterieur} ne participe pas à la compétition {self.competition}."
            )

        if self.date_heure:
            # La date est stockée en UTC : on la convertit à l'heure locale (Africa/Tunis)
            jour = timezone.localtime(self.date_heure).date()

            # Règle 3 : la date doit être comprise dans la période de la compétition
            if not (self.competition.date_debut <= jour <= self.competition.date_fin):
                erreurs["date_heure"] = (
                    f"La date doit être entre le {self.competition.date_debut:%d/%m/%Y} "
                    f"et le {self.competition.date_fin:%d/%m/%Y} (période de la compétition)."
                )

            # Règle 4 : une équipe ne peut pas jouer deux matchs le même jour
            matchs_du_jour = (
                Match.objects.filter(date_heure__date=jour)
                .exclude(pk=self.pk)  # en modification, on ignore le match lui-même
                .exclude(statut=Match.Statut.ANNULE)
            )
            for equipe in [self.equipe_domicile, self.equipe_exterieur]:
                conflit = matchs_du_jour.filter(
                    models.Q(equipe_domicile=equipe) | models.Q(equipe_exterieur=equipe)
                ).exists()
                if conflit:
                    erreurs.setdefault(
                        "date_heure",
                        f"L'équipe {equipe} a déjà un match prévu le {jour:%d/%m/%Y}.",
                    )

        if erreurs:
            raise ValidationError(erreurs)


class EvenementMatch(models.Model):
    class TypeEvenement(models.TextChoices):
        BUT = "BUT", "But"
        CARTON_JAUNE = "CJ", "Carton jaune"
        CARTON_ROUGE = "CR", "Carton rouge"
        REMPLACEMENT = "REMP", "Remplacement"
        PENALTY = "PEN", "Penalty"
        AUTRE = "AUTRE", "Autre"

    # Match 0..N --se derouler-- Evenement_Match
    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name="evenements")
    equipe = models.ForeignKey("equipeApp.Equipe", on_delete=models.CASCADE, related_name="evenements")
    joueur = models.ForeignKey(
        "joueurApp.Joueur", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="evenements",
    )
    joueur_entrant = models.ForeignKey(
        "joueurApp.Joueur", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="entrees_en_jeu", help_text="Uniquement pour un remplacement",
    )
    type_evenement = models.CharField(max_length=10, choices=TypeEvenement.choices)
    minute = models.PositiveSmallIntegerField()
    minute_additionnelle = models.PositiveSmallIntegerField(default=0)
    description = models.TextField(blank=True)
    date_enregistrement = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "événement de match"
        verbose_name_plural = "événements de match"
        ordering = ["match", "minute", "minute_additionnelle"]

    def __str__(self):
        return f"{self.get_type_evenement_display()} {self.minute}' - {self.match}"

    def clean(self):
        """Règles métier vérifiées avant chaque création / modification d'un événement."""
        erreurs = {}

        # Le match est choisi par la vue (pas par le formulaire)
        if not self.match_id:
            return

        # Règle 1 : le match doit être en cours ou terminé, et pas encore validé
        if not self.match.accepte_evenements:
            # Erreur générale (sans champ) car "match" n'est pas dans le formulaire
            raise ValidationError(
                "On ne peut enregistrer un événement que pour un match « En cours » "
                "ou « Terminé » dont le résultat n'est pas encore validé."
            )

        # Règle 2 : la minute doit être entre 0 et 120
        if self.minute is not None and self.minute > 120:
            erreurs["minute"] = "La minute doit être comprise entre 0 et 120."

        if self.equipe_id:
            # Règle 3 : l'équipe doit être l'une des deux équipes du match
            if self.equipe_id not in [self.match.equipe_domicile_id, self.match.equipe_exterieur_id]:
                erreurs["equipe"] = "Cette équipe ne joue pas ce match."

            # Règle 4 : le joueur doit appartenir à l'équipe choisie
            if self.joueur_id and self.joueur.equipe_id != self.equipe_id:
                erreurs["joueur"] = f"{self.joueur} ne fait pas partie de l'équipe {self.equipe}."

        # Règle 5 : un joueur est obligatoire, sauf pour le type « Autre »
        if not self.joueur_id and self.type_evenement != self.TypeEvenement.AUTRE:
            erreurs.setdefault("joueur", "Choisissez le joueur concerné par cet événement.")

        # Règle 6 : le joueur entrant concerne uniquement les remplacements
        if self.type_evenement == self.TypeEvenement.REMPLACEMENT:
            if not self.joueur_entrant_id:
                erreurs["joueur_entrant"] = "Un remplacement nécessite un joueur entrant."
            elif self.joueur_entrant_id == self.joueur_id:
                erreurs["joueur_entrant"] = "Le joueur entrant doit être différent du joueur sortant."
            elif self.equipe_id and self.joueur_entrant.equipe_id != self.equipe_id:
                erreurs["joueur_entrant"] = (
                    f"{self.joueur_entrant} ne fait pas partie de l'équipe {self.equipe}."
                )
        elif self.joueur_entrant_id:
            erreurs["joueur_entrant"] = "Le joueur entrant est réservé aux remplacements."

        if erreurs:
            raise ValidationError(erreurs)


class StatistiqueMatch(models.Model):
    """Statistiques collectives d'UNE équipe pour UN match (saisies par le staff).

    Match 1 --possède-- 0..2 StatistiqueMatch ; Equipe 1 --obtient-- 0..* StatistiqueMatch.
    Les buts et les cartons ne sont pas stockés ici : ils existent déjà
    (score du match et événements). Les stocker deux fois créerait des incohérences.
    """

    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name="statistiques")
    equipe = models.ForeignKey(
        "equipeApp.Equipe", on_delete=models.CASCADE, related_name="statistiques_matchs"
    )
    # Valeurs maximales : on refuse les valeurs impossibles (fautes de frappe)
    possession = models.PositiveSmallIntegerField(
        validators=[MaxValueValidator(100)], help_text="En pourcentage (0 à 100)"
    )
    tirs = models.PositiveSmallIntegerField(validators=[MaxValueValidator(99)])
    tirs_cadres = models.PositiveSmallIntegerField(
        validators=[MaxValueValidator(99)], verbose_name="tirs cadrés"
    )
    passes = models.PositiveSmallIntegerField(validators=[MaxValueValidator(2000)])
    passes_reussies = models.PositiveSmallIntegerField(
        validators=[MaxValueValidator(2000)], verbose_name="passes réussies"
    )
    corners = models.PositiveSmallIntegerField(validators=[MaxValueValidator(50)])
    fautes = models.PositiveSmallIntegerField(validators=[MaxValueValidator(99)])

    class Meta:
        verbose_name = "statistique de match"
        verbose_name_plural = "statistiques de match"
        ordering = ["match", "equipe"]
        constraints = [
            # Une seule ligne de statistiques par couple (match, équipe)
            models.UniqueConstraint(fields=["match", "equipe"], name="statistique_unique_match_equipe"),
        ]

    def __str__(self):
        return f"Statistiques {self.equipe} - {self.match}"

    @property
    def precision_tirs(self):
        """Pourcentage de tirs cadrés (None s'il n'y a eu aucun tir)."""
        return round(self.tirs_cadres * 100 / self.tirs) if self.tirs else None

    @property
    def precision_passes(self):
        """Pourcentage de passes réussies (None s'il n'y a eu aucune passe)."""
        return round(self.passes_reussies * 100 / self.passes) if self.passes else None

    def clean(self):
        """Règles métier d'UNE ligne. La règle « possession totale = 100 % » concerne
        les DEUX équipes : elle est vérifiée dans la vue de saisie."""
        erreurs = {}

        if self.tirs is not None and self.tirs_cadres is not None and self.tirs_cadres > self.tirs:
            erreurs["tirs_cadres"] = "Il ne peut pas y avoir plus de tirs cadrés que de tirs."
        if self.passes is not None and self.passes_reussies is not None and self.passes_reussies > self.passes:
            erreurs["passes_reussies"] = "Il ne peut pas y avoir plus de passes réussies que de passes."

        if self.match_id and self.equipe_id:
            # Erreurs générales (sans champ) : match et équipe ne sont pas dans le formulaire
            if self.equipe_id not in [self.match.equipe_domicile_id, self.match.equipe_exterieur_id]:
                raise ValidationError(f"L'équipe {self.equipe} ne joue pas ce match.")
            if not self.match.accepte_statistiques:
                raise ValidationError(
                    "Les statistiques se saisissent pour un match « Terminé » "
                    "dont le résultat n'est pas encore validé."
                )

        if erreurs:
            raise ValidationError(erreurs)


# ---------------------------------------------------------------------------
# Import des statistiques depuis une source externe (ETL)
#   Extraire  : sources.py      (fichier envoyé ou StatsBomb en direct)
#   Transformer : importation.py + controles.py
#   Charger   : ImportStatistiques (ci-dessous) écrit dans StatistiqueMatch
# ---------------------------------------------------------------------------

# Champs de StatistiqueMatch remplis par un import (même ordre que importation.CHAMPS_STATS)
CHAMPS_IMPORTES = ["possession", "tirs", "tirs_cadres", "passes", "passes_reussies", "corners", "fautes"]


class SourceDonnees(models.TextChoices):
    """Format des données importées."""
    CSV = "CSV", "Fichier CSV"
    STATSBOMB = "STATSBOMB", "StatsBomb (événements JSON)"


class CorrespondanceEquipe(models.Model):
    """Mémorise qu'un nom d'équipe venant d'une source externe correspond à une équipe
    de l'application (ex. « Barcelona » dans StatsBomb = « Espérance ST »).
    Une fois enregistrée, l'étape de correspondance est sautée aux imports suivants."""

    source = models.CharField(max_length=20, choices=SourceDonnees.choices)
    nom_externe = models.CharField(max_length=150, verbose_name="nom dans la source")
    equipe = models.ForeignKey(
        "equipeApp.Equipe", on_delete=models.CASCADE, related_name="correspondances_import"
    )
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "correspondance d'équipe"
        verbose_name_plural = "correspondances d'équipes"
        ordering = ["source", "nom_externe"]
        constraints = [
            # Un même nom externe ne peut désigner qu'une seule équipe par source
            models.UniqueConstraint(fields=["source", "nom_externe"], name="correspondance_unique_source_nom"),
        ]

    def __str__(self):
        return f"{self.nom_externe} ({self.get_source_display()}) → {self.equipe}"


class ImportStatistiques(models.Model):
    """Journal des imports, qui sert aussi de « zone de transit » (staging) :
    les statistiques extraites et transformées sont rangées dans `donnees` (statut
    Brouillon) et ne sont écrites dans StatistiqueMatch qu'après confirmation.
    `avant` garde une copie des statistiques remplacées, pour pouvoir annuler."""

    class Statut(models.TextChoices):
        BROUILLON = "BROUILLON", "Brouillon"
        APPLIQUE = "APPLIQUE", "Appliqué"
        ANNULE = "ANNULE", "Annulé"

    class Mode(models.TextChoices):
        FICHIER = "FICHIER", "Fichier envoyé"
        DIRECT = "DIRECT", "Import direct depuis la source"

    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name="imports")
    auteur = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="imports_statistiques",
    )
    source = models.CharField(max_length=20, choices=SourceDonnees.choices)
    mode = models.CharField(max_length=10, choices=Mode.choices)
    nom_fichier = models.CharField(max_length=255, verbose_name="fichier")
    reference_externe = models.CharField(
        max_length=50, blank=True, help_text="Identifiant du match dans la source (ex. match_id StatsBomb)"
    )
    # Empreinte SHA-256 du fichier : repère un fichier déjà importé pour ce match
    empreinte = models.CharField(max_length=64, db_index=True)
    statut = models.CharField(max_length=10, choices=Statut.choices, default=Statut.BROUILLON)

    # Résultat de l'étape « Transformer » : format commun, une entrée par équipe du fichier
    donnees = models.JSONField(default=dict)
    # Statistiques présentes avant l'import (vide si aucune) : utilisées pour l'annulation
    avant = models.JSONField(null=True, blank=True)
    avertissements = models.JSONField(default=list, blank=True)

    date_creation = models.DateTimeField(auto_now_add=True)
    date_application = models.DateTimeField(null=True, blank=True)
    date_annulation = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "import de statistiques"
        verbose_name_plural = "imports de statistiques"
        ordering = ["-date_creation"]

    def __str__(self):
        return f"Import {self.get_source_display()} · {self.match} · {self.get_statut_display()}"

    @property
    def est_brouillon(self):
        return self.statut == self.Statut.BROUILLON

    @property
    def est_applique(self):
        return self.statut == self.Statut.APPLIQUE

    # ----- Correspondances et contrôles (étape « Transformer », avec les données de la base)

    @property
    def correspondances(self):
        """{nom dans le fichier: identifiant de l'équipe choisie}, rangé dans `donnees`."""
        return {nom: int(pk) for nom, pk in (self.donnees.get("correspondances") or {}).items()}

    def equipes_du_fichier(self):
        return self.donnees.get("equipes", [])

    def stats_actuelles(self):
        return {
            stat.equipe_id: {champ: getattr(stat, champ) for champ in CHAMPS_IMPORTES}
            for stat in self.match.statistiques.all()
        }

    def controler(self):
        """Lance les contrôles qualité avec ce que la base sait du match."""
        from .calendrier import bornes_saison, saison_de
        from .controles import controler
        from .statistiques import calculer_moyennes

        match = self.match
        debut, fin = bornes_saison(saison_de(match.competition.date_debut))
        moyennes = {
            equipe.pk: calculer_moyennes(equipe, match.competition, debut, fin, exclure_match=match)
            for equipe in (match.equipe_domicile, match.equipe_exterieur)
        }
        deja_importe = (
            ImportStatistiques.objects.filter(match=match, empreinte=self.empreinte, statut=self.Statut.APPLIQUE)
            .exclude(pk=self.pk)
            .exists()
        )
        return controler(
            self.donnees,
            {
                "modifiable": match.accepte_statistiques,
                "equipe_domicile_id": match.equipe_domicile_id,
                "equipe_exterieur_id": match.equipe_exterieur_id,
                "score_domicile": match.score_domicile,
                "score_exterieur": match.score_exterieur,
                "noms": {match.equipe_domicile_id: str(match.equipe_domicile),
                         match.equipe_exterieur_id: str(match.equipe_exterieur)},
            },
            self.correspondances,
            stats_actuelles=self.stats_actuelles(),
            moyennes=moyennes,
            deja_importe=deja_importe,
        )

    def buts_par_equipe(self):
        """{identifiant d'équipe: buts du fichier} (vide si le fichier ne donne pas les buts)."""
        resultat = {}
        for equipe in self.equipes_du_fichier():
            pk = self.correspondances.get(equipe["nom"])
            if pk is not None and equipe.get("buts") is not None:
                resultat[pk] = equipe["buts"]
        return resultat

    # ----- Étape « Charger »

    def appliquer(self, utilisateur):
        """Écrit les statistiques dans StatistiqueMatch, tout ou rien.
        Les contrôles sont relancés : la situation a pu changer depuis l'aperçu."""
        if not self.est_brouillon:
            raise ValidationError("Cet import a déjà été traité.")
        self.match.refresh_from_db()  # état réel du match (validé entre-temps ?)
        controle = self.controler()
        if controle["erreurs"]:
            raise ValidationError(controle["erreurs"])

        with transaction.atomic():
            actuelles = self.stats_actuelles()
            self.avant = {str(pk): valeurs for pk, valeurs in actuelles.items()}
            for equipe in self.equipes_du_fichier():
                pk = self.correspondances[equipe["nom"]]
                stat = StatistiqueMatch.objects.filter(match=self.match, equipe_id=pk).first() \
                    or StatistiqueMatch(match=self.match, equipe_id=pk)
                for champ in CHAMPS_IMPORTES:
                    setattr(stat, champ, equipe["stats"][champ])
                stat.full_clean()  # mêmes règles que la saisie manuelle
                stat.save()
            self.statut = self.Statut.APPLIQUE
            self.date_application = timezone.now()
            self.avertissements = controle["avertissements"]
            if self.auteur_id is None:
                self.auteur = utilisateur
            self.save()

    def peut_etre_annule_par(self, utilisateur):
        """Annulation : par l'auteur ou un Admin, seulement le dernier import appliqué,
        et seulement tant que le résultat du match n'est pas validé."""
        from utilisateurApp.roles import est_admin

        # On relit le match en base : une copie déjà chargée en mémoire peut être périmée
        # (ex. le match a été validé entre-temps par quelqu'un d'autre).
        match_modifiable = Match.objects.filter(
            pk=self.match_id, statut=Match.Statut.TERMINE, valide_par__isnull=True
        ).exists()
        return (
            self.est_applique
            and match_modifiable
            and self.est_dernier_applique()
            and (utilisateur.pk == self.auteur_id or est_admin(utilisateur))
        )

    def annuler(self, utilisateur):
        """Remet les statistiques telles qu'elles étaient avant l'import (copie `avant`)."""
        if not self.peut_etre_annule_par(utilisateur):
            raise ValidationError("Cet import ne peut pas être annulé.")
        with transaction.atomic():
            self.match.statistiques.all().delete()
            for pk, valeurs in (self.avant or {}).items():
                StatistiqueMatch.objects.create(match=self.match, equipe_id=int(pk), **valeurs)
            self.statut = self.Statut.ANNULE
            self.date_annulation = timezone.now()
            self.save()

    def est_dernier_applique(self):
        """Seul le dernier import appliqué d'un match peut être annulé."""
        dernier = (
            ImportStatistiques.objects.filter(match_id=self.match_id, statut=self.Statut.APPLIQUE)
            .order_by("-date_application", "-pk")
            .first()
        )
        return dernier is not None and dernier.pk == self.pk


# ---------------------------------------------------------------------------
# Rapport de l'analyste IA
# ---------------------------------------------------------------------------

class RapportAnalyseIA(models.Model):
    """Rapport d'un match rédigé par Gemini ou, à défaut, par des règles simples (secours).
    Un seul rapport par match : « Régénérer » remplace l'ancien."""

    class Source(models.TextChoices):
        GEMINI = "gemini", "IA Gemini"
        SECOURS = "secours", "Rapport automatique (sans IA)"

    match = models.OneToOneField(Match, on_delete=models.CASCADE, related_name="rapport_ia")
    contenu = models.JSONField(help_text="titre, resume, moments_cles, joueur_cle, recommandations")
    source = models.CharField(max_length=10, choices=Source.choices)
    empreinte = models.CharField(max_length=64, help_text="Signature SHA-256 des chiffres utilisés")
    cree_par = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    cree_le = models.DateTimeField(default=timezone.now)
    audio = models.FileField(
        upload_to="rapports_ia/", blank=True,
        help_text="Lecture du rapport en MP3 (voix Edge-TTS), créée une fois avec le rapport",
    )

    class Meta:
        verbose_name = "rapport d'analyse IA"
        verbose_name_plural = "rapports d'analyse IA"

    def __str__(self):
        return f"Rapport IA - {self.match}"


# ---------------------------------------------------------------------------
# Coach tactique IA
# ---------------------------------------------------------------------------

class ConversationTactique(models.Model):
    """Préparation d'un match : l'équipe proposée et la discussion avec l'IA.
    « Nouvelle proposition » crée une nouvelle conversation : les anciennes restent en base."""

    class Source(models.TextChoices):
        GEMINI = "gemini", "IA Gemini"
        SECOURS = "secours", "Proposition automatique (sans IA)"

    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name="conversations_tactiques")
    equipe = models.ForeignKey("equipeApp.Equipe", on_delete=models.CASCADE, related_name="+")
    auteur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    source = models.CharField(max_length=10, choices=Source.choices)
    messages = models.JSONField(default=list, help_text="[{auteur: « ia » ou « entraineur », texte}]")
    proposition = models.JSONField(help_text="dispositif, titulaires, banc, plan_de_jeu, points_attention, raisons")
    proposition_precedente = models.JSONField(
        null=True, blank=True, help_text="Équipe avant la dernière réponse de l'IA, pour surligner les changements",
    )
    composition = models.ForeignKey(
        "entraineurApp.Composition", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        help_text="Brouillon créé avec « Ouvrir dans l'éditeur »",
    )
    cree_le = models.DateTimeField(default=timezone.now)
    modifie_le = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "conversation tactique"
        verbose_name_plural = "conversations tactiques"
        ordering = ["-cree_le", "-pk"]

    def __str__(self):
        return f"Préparation {self.equipe} - {self.match}"

    @property
    def nb_questions(self):
        return sum(m["auteur"] == "entraineur" for m in self.messages)
