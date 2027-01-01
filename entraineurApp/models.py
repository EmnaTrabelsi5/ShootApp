from django.conf import settings
from django.db import models
from django.utils import timezone

from utilisateurApp.models import Utilisateur


class Entraineur(Utilisateur):
    class TypeEntraineur(models.TextChoices):
        PRINCIPAL = "PRINCIPAL", "Principal"
        ADJOINT = "ADJOINT", "Adjoint"
        PREPARATEUR_PHYSIQUE = "PREPARATEUR_PHYSIQUE", "Préparateur Physique"
        GARDIENS = "GARDIENS", "Entraîneur des Gardiens"
        FORMATION = "FORMATION", "Formation / Jeunes"
        ANALYSTE = "ANALYSTE", "Analyste Vidéo & Données"
        PERFORMANCE = "PERFORMANCE", "Responsable Performance"
        SPECIFIQUE = "SPECIFIQUE", "Spécifique"

    class Fonction(models.TextChoices):
        PRINCIPAL = "PRINCIPAL", "Principal"
        ADJOINT = "ADJOINT", "Adjoint"
        RESPONSABLE_TECHNIQUE = "RESPONSABLE_TECHNIQUE", "Responsable Technique"
        COORDINATEUR = "COORDINATEUR", "Coordinateur"
        PREPARATEUR = "PREPARATEUR", "Préparateur"
        ASSISTANT_STAGIAIRE = "ASSISTANT_STAGIAIRE", "Assistant / Stagiaire"

    class Specialite(models.TextChoices):
        TACTIQUE = "TACTIQUE", "Tactique & Stratégie"
        PREPARATION_PHYSIQUE = "PREPARATION_PHYSIQUE", "Préparation Physique & Athlétique"
        GARDIENS = "GARDIENS", "Gardiens"
        DEVELOPPEMENT_TECHNIQUE = "DEVELOPPEMENT_TECHNIQUE", "Développement Technique individuel"
        ANALYSE_VIDEO = "ANALYSE_VIDEO", "Analyse Vidéo & Data"
        PREPARATION_MENTALE = "PREPARATION_MENTALE", "Préparation Mentale"
        REATHLETISATION = "REATHLETISATION", "Réathlétisation & Prévention"
        COUPS_DE_PIED_ARRETES = "COUPS_DE_PIED_ARRETES", "Coups de pied arrêtés"
        POLYVALENT = "POLYVALENT", "Polyvalent"

    type = models.CharField(
        max_length=50,
        choices=TypeEntraineur.choices,
        blank=True,
    )
    specialite = models.CharField(
        max_length=100,
        choices=Specialite.choices,
        blank=True,
    )
    fonction = models.CharField(
        max_length=50,
        choices=Fonction.choices,
        blank=True,
        help_text="ex : principal, adjoint",
    )
    # Entraineur 1..1 --avoir-- 1..1 Equipe
    equipe = models.OneToOneField(
        "equipeApp.Equipe",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="entraineur",
    )

    # Staff technique : un adjoint / spécialiste est rattaché à un entraîneur principal.
    # Sans rattachement ni équipe, le profil est « libre » (n'appartient à aucun club).
    staff_de = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="staff_rattache",
        verbose_name="rattaché au coach principal",
        limit_choices_to={"type": "PRINCIPAL"},
    )

    class Meta:
        verbose_name = "entraîneur"

    @property
    def est_libre(self):
        """Profil disponible : ni équipe, ni rattachement à un coach principal."""
        return self.equipe_id is None and self.staff_de_id is None and self.type != self.TypeEntraineur.PRINCIPAL

    def save(self, *args, **kwargs):
        self.role = Utilisateur.Role.ENTRAINEUR
        super().save(*args, **kwargs)

    @property
    def initiales(self):
        p = (self.prenom or "")[:1].upper()
        n = (self.nom or "")[:1].upper()
        return f"{p}{n}" or "CO"

    @property
    def age(self):
        if not self.date_naissance:
            return None
        today = timezone.localdate()
        dob = self.date_naissance
        return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


class Entrainement(models.Model):
    class Type(models.TextChoices):
        ATTAQUE = "ATTAQUE", "Attaque"
        DEFENSE = "DEFENSE", "Défense"
        PHYSIQUE = "PHYSIQUE", "Physique"

    class Statut(models.TextChoices):
        PLANIFIE = "PLANIFIE", "Planifié"
        TERMINE = "TERMINE", "Terminé"
        ANNULE = "ANNULE", "Annulé"

    # Entraineur --gerer-- 1..N Entrainement
    entraineur = models.ForeignKey(
        Entraineur, on_delete=models.CASCADE, related_name="entrainements"
    )
    titre = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    date = models.DateField()
    heure_debut = models.TimeField()
    heure_fin = models.TimeField()
    lieu = models.CharField(max_length=150, blank=True)
    type = models.CharField(max_length=10, choices=Type.choices)
    statut = models.CharField(max_length=10, choices=Statut.choices, default=Statut.PLANIFIE)

    class Meta:
        verbose_name = "entraînement"
        ordering = ["date", "heure_debut"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(heure_fin__gt=models.F("heure_debut")),
                name="entrainement_heure_fin_apres_debut",
            )
        ]

    def __str__(self):
        return f"{self.titre} - {self.date}"


class Composition(models.Model):
    """Feuille de match : onze titulaires placés sur le terrain, banc des remplaçants et rôles."""

    class Dispositif(models.TextChoices):
        D433 = "4-3-3", "4-3-3 Attaque"
        D442 = "4-4-2", "4-4-2 Équilibré"
        D4231 = "4-2-3-1", "4-2-3-1 Contrôle"
        D352 = "3-5-2", "3-5-2 Pistons"
        D532 = "5-3-2", "5-3-2 Bloc bas"
        D343 = "3-4-3", "3-4-3 Offensif"

    class Statut(models.TextChoices):
        BROUILLON = "BROUILLON", "Brouillon"
        VALIDEE = "VALIDEE", "Validée"

    nom = models.CharField(max_length=120, default="Feuille de match")
    equipe = models.ForeignKey(
        "equipeApp.Equipe", on_delete=models.CASCADE, related_name="compositions"
    )
    entraineur = models.ForeignKey(
        Entraineur, on_delete=models.SET_NULL, null=True, blank=True, related_name="compositions"
    )
    cree_par = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="compositions_creees",
    )
    match = models.ForeignKey(
        "competitionApp.Match",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="compositions",
    )
    dispositif = models.CharField(
        max_length=10, choices=Dispositif.choices, default=Dispositif.D433
    )
    statut = models.CharField(
        max_length=12, choices=Statut.choices, default=Statut.BROUILLON
    )
    consignes = models.TextField(blank=True)
    # Champs hérités conservés pour rétrocompatibilité et migration douce
    capitaine = models.ForeignKey(
        "joueurApp.Joueur", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    tireur_penalty = models.ForeignKey(
        "joueurApp.Joueur", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    tireur_coup_franc = models.ForeignKey(
        "joueurApp.Joueur", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    notes_tactiques = models.TextField(blank=True)
    date_creation = models.DateTimeField(auto_now_add=True)
    date_mise_a_jour = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "composition"
        ordering = ["-updated_at", "-date_mise_a_jour"]

    def __str__(self):
        return f"{self.nom} ({self.dispositif})"


class CompositionSlot(models.Model):
    """Un joueur placé dans une composition (titulaire sur un poste_code ou remplaçant sur le banc)."""

    class RoleSpecifique(models.TextChoices):
        AUCUN = "", "Aucun"
        CAPITAINE = "CAPITAINE", "Capitaine"
        VICE_CAPITAINE = "VICE_CAPITAINE", "Vice-capitaine"
        PENALTY = "PENALTY", "Tireur de penalty"
        CORNERS = "CORNERS", "Tireur de corners"
        COUPS_FRANCS = "COUPS_FRANCS", "Tireur de coups francs"

    composition = models.ForeignKey(
        Composition, on_delete=models.CASCADE, related_name="slots"
    )
    poste_code = models.CharField(max_length=20)
    joueur = models.ForeignKey(
        "joueurApp.Joueur", on_delete=models.CASCADE, related_name="composition_slots"
    )
    est_titulaire = models.BooleanField(default=True)
    ordre_banc = models.PositiveSmallIntegerField(null=True, blank=True)
    role = models.CharField(
        max_length=20, choices=RoleSpecifique.choices, blank=True, default=RoleSpecifique.AUCUN
    )

    class Meta:
        verbose_name = "poste de composition"
        verbose_name_plural = "postes de composition"
        ordering = ["-est_titulaire", "ordre_banc", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["composition", "joueur"], name="compo_slot_joueur_unique"
            ),
            models.UniqueConstraint(
                fields=["composition", "poste_code"], name="compo_slot_poste_unique"
            ),
        ]

    def __str__(self):
        return f"{self.composition_id} · {self.poste_code} -> {self.joueur_id}"


class RappelSeance(models.Model):
    """
    Rappel e-mail envoyé (API Brevo) aux joueurs convoqués d'une séance du planning (training.Seance).
    La séance n'est jamais modifiée : ce journal évite les doublons et permet un nouvel envoi
    si l'heure de la séance change après le premier rappel.
    """

    seance = models.OneToOneField(
        "training.Seance", on_delete=models.CASCADE, related_name="rappel_email"
    )
    envoye_le = models.DateTimeField(default=timezone.now)
    destinataires = models.PositiveSmallIntegerField(default=0)
    debut_prevu = models.DateTimeField(help_text="Début de la séance au moment de l'envoi")

    class Meta:
        verbose_name = "rappel e-mail de séance"
        verbose_name_plural = "rappels e-mail de séance"

    def __str__(self):
        return f"Rappel séance {self.seance_id} · {self.destinataires} joueur(s)"


class BilanIA(models.Model):
    """
    Bilan d'un entraîneur rédigé par l'IA (API Gemini) ou, à défaut, par règles simples.
    On garde l'historique : chaque clic sur « Générer » ajoute un bilan, la fiche affiche le dernier.
    """

    class Source(models.TextChoices):
        GEMINI = "gemini", "IA Gemini"
        SECOURS = "secours", "Analyse automatique (sans IA)"

    entraineur = models.ForeignKey(
        Entraineur, on_delete=models.CASCADE, related_name="bilans_ia"
    )
    contenu = models.JSONField(help_text="resume, points_forts, points_faibles, conseils, objectif")
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.GEMINI)
    score_au_moment = models.PositiveSmallIntegerField(default=0)
    cree_par = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    cree_le = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-cree_le"]
        verbose_name = "bilan IA"
        verbose_name_plural = "bilans IA"

    def __str__(self):
        return f"Bilan IA de {self.entraineur} · {self.cree_le:%d/%m/%Y %H:%M}"


class ComparaisonIA(models.Model):
    """
    Analyse de 2 entraîneurs rédigée par l'IA (ou par règles simples si l'API est indisponible).
    Le texte est stocké avec « Coach A » / « Coach B » ; les vrais noms sont remis à l'affichage.
    Les deux coachs sont toujours rangés dans l'ordre : coach_a.pk < coach_b.pk.
    """

    coach_a = models.ForeignKey(Entraineur, on_delete=models.CASCADE, related_name="+")
    coach_b = models.ForeignKey(Entraineur, on_delete=models.CASCADE, related_name="+")
    contenu = models.JSONField(help_text="resume, atouts_a, atouts_b, recommandation")
    source = models.CharField(max_length=10, choices=BilanIA.Source.choices, default=BilanIA.Source.GEMINI)
    cree_par = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    cree_le = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-cree_le"]
        verbose_name = "comparaison IA"
        verbose_name_plural = "comparaisons IA"

    def __str__(self):
        return f"{self.coach_a} vs {self.coach_b} · {self.cree_le:%d/%m/%Y %H:%M}"


class AuditStaffIA(models.Model):
    """Analyse du staff d'un coach principal, vu comme un groupe (historique conservé)."""

    principal = models.ForeignKey(Entraineur, on_delete=models.CASCADE, related_name="audits_staff")
    contenu = models.JSONField(
        help_text="resume, equilibre, vigilance, responsabiliser, accompagner, recrutement, actions, membres"
    )
    source = models.CharField(max_length=10, choices=BilanIA.Source.choices, default=BilanIA.Source.GEMINI)
    cree_par = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    cree_le = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-cree_le"]
        verbose_name = "audit IA du staff"
        verbose_name_plural = "audits IA du staff"

    def __str__(self):
        return f"Audit du staff de {self.principal} · {self.cree_le:%d/%m/%Y %H:%M}"


class DemandeRecrutement(models.Model):
    """
    Demande d'un coach principal pour faire entrer un profil libre dans son staff.
    Parcours : le président du club décide, puis le candidat. Le rattachement n'a lieu
    qu'après les deux accords (voir recrutement.py).
    """

    class Statut(models.TextChoices):
        ATTENTE_PRESIDENT = "ATTENTE_PRESIDENT", "En attente du président"
        ATTENTE_CANDIDAT = "ATTENTE_CANDIDAT", "En attente du candidat"
        ACCEPTEE = "ACCEPTEE", "Recrutement confirmé"
        REFUSEE_PRESIDENT = "REFUSEE_PRESIDENT", "Refusée par le président"
        REFUSEE_CANDIDAT = "REFUSEE_CANDIDAT", "Refusée par le candidat"
        ANNULEE = "ANNULEE", "Annulée"

    OUVERTES = (Statut.ATTENTE_PRESIDENT, Statut.ATTENTE_CANDIDAT)

    demandeur = models.ForeignKey(Entraineur, on_delete=models.CASCADE, related_name="demandes_envoyees")
    candidat = models.ForeignKey(Entraineur, on_delete=models.CASCADE, related_name="demandes_recues")
    equipe = models.ForeignKey("equipeApp.Equipe", on_delete=models.CASCADE, related_name="demandes_recrutement")
    message = models.TextField(max_length=500, blank=True, help_text="Pourquoi ce profil est nécessaire")
    statut = models.CharField(max_length=20, choices=Statut.choices, default=Statut.ATTENTE_PRESIDENT)
    motif_refus = models.CharField(max_length=250, blank=True)
    decide_par = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        help_text="Président ou administrateur qui a donné le premier avis",
    )
    cree_le = models.DateTimeField(default=timezone.now)
    decision_president_le = models.DateTimeField(null=True, blank=True)
    decision_candidat_le = models.DateTimeField(null=True, blank=True)
    resultat_vu = models.BooleanField(default=False, help_text="Le demandeur a fermé le popup du résultat")

    class Meta:
        ordering = ["-cree_le"]
        verbose_name = "demande de recrutement"
        verbose_name_plural = "demandes de recrutement"
        constraints = [
            models.UniqueConstraint(
                fields=["demandeur", "candidat"],
                condition=models.Q(statut__in=["ATTENTE_PRESIDENT", "ATTENTE_CANDIDAT"]),
                name="demande_recrutement_ouverte_unique",
            )
        ]

    def __str__(self):
        return f"{self.demandeur} → {self.candidat} ({self.get_statut_display()})"

    @property
    def est_ouverte(self):
        return self.statut in self.OUVERTES
