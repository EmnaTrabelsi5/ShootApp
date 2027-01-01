from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from urllib.parse import urlencode

from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    ListView,
    TemplateView,
    UpdateView,
)
from django.views.generic.edit import FormMixin

from entraineurApp.ia_bilan import ErreurIA
from entraineurApp.models import Composition, Entraineur
from equipeApp.models import Equipe
from joueurApp.models import Joueur, Performance
from utilisateurApp.models import Utilisateur
from utilisateurApp.roles import equipes_ids, est_admin, est_entraineur

from .analyse import analyser_match, reference_competition, trouver_match_statsbomb
from .coach_ia import (
    QUESTION_LONGUEUR,
    QUESTIONS_MAX,
    Dossier,
    PreparationImpossible,
    changements,
    dessiner_equipe,
    discuter,
    etapes_de_preparation,
    equipes_preparables,
    ouvrir_brouillon,
    proposer,
    verifier_equipe,
)
from .calendrier import bornes_saison, libelle_saison, lire_date, lire_saison, lundi_de, saison_de
from .classement import LIBELLES_CRITERES, calculer_classement
from .forms import (
    ComparateurForm,
    CompetitionForm,
    CorrespondanceForm,
    EvenementMatchForm,
    ExportForm,
    ImportFichierForm,
    ImportStatsBombForm,
    MatchForm,
    MatchModifierForm,
    PerformanceMatchForm,
    ValidationResultatForm,
)
from . import exportation, importation, sources
from .dessins import preparer_dessins
from .models import (
    Competition,
    ConversationTactique,
    CorrespondanceEquipe,
    EvenementMatch,
    ImportStatistiques,
    Match,
    RapportAnalyseIA,
    SourceDonnees,
    StatistiqueMatch,
)
from .rapport_ia import generer_rapport, rapport_a_jour
from .statistiques import (
    comparer_equipes,
    comparer_un_match,
    confrontations_directes,
    ecarts_a_la_moyenne,
    faits_du_match,
    forme_recente,
    frise_du_match,
    geometrie_radar,
)


# ---------------------------------------------------------------------------
# Droits d'accès
# ---------------------------------------------------------------------------

# Rôles autorisés à créer / modifier / supprimer dans le module Gestion des matchs
ROLES_GESTION = [Utilisateur.Role.STAFF, Utilisateur.Role.ADMIN]


def peut_gerer(user):
    """Vrai si l'utilisateur connecté a le droit de modifier les données du module."""
    return user.is_authenticated and (user.is_superuser or user.role in ROLES_GESTION)


def peut_generer_rapport(user, match, rapport_existe):
    """Bouton « Générer le rapport » : le Staff et l'Admin toujours ; l'entraîneur d'un des deux clubs
    du match seulement s'il n'y a pas encore de rapport (chaque génération coûte un appel Gemini,
    le quota gratuit est limité). « Régénérer » reste au Staff et à l'Admin."""
    if peut_gerer(user):
        return True
    if rapport_existe or not user.is_authenticated or not est_entraineur(user):
        return False
    club = Entraineur.objects.filter(pk=user.pk).values_list("equipe_id", flat=True).first()
    return club is not None and club in (match.equipe_domicile_id, match.equipe_exterieur_id)


class ConnexionRequiseMixin(LoginRequiredMixin):
    """Consultation : il suffit d'être connecté (entraîneur, joueur, président, ...).
    Ajoute aussi au contexte :
    - peut_gerer : pour afficher ou cacher les boutons Ajouter / Modifier / Supprimer
    - menu_actif : pour surligner le bon lien dans le menu de gauche"""

    menu_actif = ""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["peut_gerer"] = peut_gerer(self.request.user)
        context["menu_actif"] = self.menu_actif
        return context


class GestionRequiseMixin(ConnexionRequiseMixin, UserPassesTestMixin):
    """Création / modification / suppression : réservé au Staff et à l'Admin.
    Un utilisateur connecté sans le bon rôle reçoit une erreur 403 (accès refusé)."""

    def test_func(self):
        return peut_gerer(self.request.user)


class AdminRequisMixin(ConnexionRequiseMixin, UserPassesTestMixin):
    """Actions sensibles (annuler la validation d'un match) : réservé à l'Admin.
    On réutilise est_admin() du module Utilisateurs pour avoir la même règle partout."""

    def test_func(self):
        return est_admin(self.request.user)


def url_avec(request, **changements):
    """Adresse de la page courante en modifiant certains paramètres de l'URL
    (les autres filtres sont conservés). Valeur vide ou None = paramètre retiré."""
    parametres = request.GET.copy()
    for cle, valeur in changements.items():
        if valeur in (None, ""):
            parametres.pop(cle, None)
        else:
            parametres[cle] = valeur
    texte = parametres.urlencode()
    return f"?{texte}" if texte else request.path


# ---------------------------------------------------------------------------
# CRUD Compétition
# ---------------------------------------------------------------------------

class CompetitionListView(ConnexionRequiseMixin, ListView):
    """Compétitions d'une saison (par défaut la saison en cours), avec navigation ‹ ›."""

    model = Competition
    menu_actif = "competitions"
    def get_queryset(self):
        self.saison_courante = saison_de(timezone.localdate())
        self.saison = lire_saison(self.request.GET.get("saison")) or self.saison_courante
        # La saison d'une compétition est celle de sa date de début (1er juillet -> 30 juin)
        debut, fin = bornes_saison(self.saison)
        return Competition.objects.filter(date_debut__range=(debut, fin)).order_by("date_debut")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["saison_choisie"] = libelle_saison(self.saison)
        context["est_saison_courante"] = self.saison == self.saison_courante
        context["url_saison_precedente"] = url_avec(self.request, saison=self.saison - 1)
        context["url_saison_suivante"] = url_avec(self.request, saison=self.saison + 1)
        context["url_saison_courante"] = url_avec(self.request, saison=None)
        # Saison vide : on propose la saison la plus proche qui contient des compétitions
        if not self.object_list:
            saisons = {saison_de(c.date_debut) for c in Competition.objects.all()}
            if saisons:
                proche = min(saisons, key=lambda annee: (abs(annee - self.saison), -annee))
                context["saison_proche"] = libelle_saison(proche)
                context["url_saison_proche"] = url_avec(self.request, saison=proche)
        return context


class CompetitionDetailView(ConnexionRequiseMixin, DetailView):
    """Détail d'une compétition en 3 onglets : Aperçu (podium), Classement, Matchs.
    Comme pour le détail d'un match, l'onglet est dans l'URL (?onglet=classement)."""

    model = Competition
    menu_actif = "competitions"
    ONGLETS = ["apercu", "classement", "matchs"]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        onglet = self.request.GET.get("onglet")
        context["onglet"] = onglet if onglet in self.ONGLETS else "apercu"

        # Onglet Matchs : à venir (du plus proche au plus lointain) et joués (du plus récent)
        matchs = self.object.matchs.select_related(
            "competition", "equipe_domicile", "equipe_exterieur", "valide_par"
        )
        context["matchs_a_venir"] = matchs.filter(
            statut__in=[Match.Statut.PROGRAMME, Match.Statut.EN_COURS, Match.Statut.REPORTE]
        ).order_by("date_heure")
        context["matchs_joues"] = matchs.filter(statut=Match.Statut.TERMINE).order_by("-date_heure")
        context["matchs_annules"] = matchs.filter(statut=Match.Statut.ANNULE).order_by("-date_heure")

        # Classement calculé à la volée à partir des matchs validés (rien n'est stocké)
        classement = calculer_classement(self.object)
        context["classement"] = classement
        context["nb_matchs_valides"] = self.object.matchs.filter(valide_par__isnull=False).count()
        # Podium : 2e, 1er, 3e (ordre d'affichage), seulement si des matchs ont été joués
        if len(classement) >= 2 and classement[0].joues:
            context["podium"] = [ligne for ligne in [classement[1], classement[0]]
                                 + classement[2:3] if ligne.joues]
        context["competition_terminee"] = self.object.date_fin < timezone.localdate()
        context["departages"] = [ligne for ligne in classement if ligne.departage]
        context["criteres_departage"] = LIBELLES_CRITERES[1:]
        return context


class CompetitionCreateView(GestionRequiseMixin, CreateView):
    model = Competition
    form_class = CompetitionForm
    menu_actif = "competitions"
    # Pas de success_url : Django utilise get_absolute_url() du modèle


class CompetitionUpdateView(GestionRequiseMixin, UpdateView):
    model = Competition
    form_class = CompetitionForm
    menu_actif = "competitions"


class CompetitionDeleteView(GestionRequiseMixin, DeleteView):
    model = Competition
    success_url = reverse_lazy("competitionApp:competition_list")
    menu_actif = "competitions"

    def form_valid(self, form):
        # Règle métier : supprimer une compétition supprimerait aussi tous ses
        # matchs (on_delete=CASCADE). On refuse donc si elle a déjà des matchs.
        if self.object.matchs.exists():
            messages.error(
                self.request,
                "Impossible de supprimer cette compétition : des matchs y sont rattachés. "
                "Supprimez d'abord ses matchs.",
            )
            return redirect(self.object)
        return super().form_valid(form)


# ---------------------------------------------------------------------------
# CRUD Match
# ---------------------------------------------------------------------------

def mes_equipes(user):
    """Le ou les clubs de l'utilisateur, pour le filtre « Mon équipe » : celui de l'entraîneur
    (ou de son coach principal), du joueur, du président ; ceux du staff et du scout."""
    if not user.is_authenticated:
        return Equipe.objects.none()
    if user.role == Utilisateur.Role.PRESIDENT:
        return Equipe.objects.filter(president_id=user.pk).order_by("nom")
    ids = equipes_ids(user)
    return Equipe.objects.filter(pk__in=ids or []).order_by("nom")


class MatchListView(ConnexionRequiseMixin, ListView):
    """Matchs d'une semaine (par défaut la semaine en cours), regroupés par jour.
    Filtres (menus déroulants) : compétition, équipe (avec « Mon équipe » en tête) et statut."""

    model = Match
    menu_actif = "matchs"

    def matchs_filtres(self, avec_statut=True):
        """Matchs filtrés par compétition (et par statut si demandé), toutes dates confondues."""
        queryset = Match.objects.select_related(
            "competition", "equipe_domicile", "equipe_exterieur", "valide_par"
        ).order_by("date_heure")
        competition = self.request.GET.get("competition", "")
        statut = self.request.GET.get("statut", "")
        equipe = self.request.GET.get("equipe", "")
        if competition.isdigit():
            queryset = queryset.filter(competition_id=competition)
        if equipe.isdigit():
            queryset = queryset.filter(Q(equipe_domicile_id=equipe) | Q(equipe_exterieur_id=equipe))
        if avec_statut and statut in Match.Statut.values:
            queryset = queryset.filter(statut=statut)
        return queryset

    def get_queryset(self):
        self.lundi = lundi_de(lire_date(self.request.GET.get("semaine")) or timezone.localdate())
        self.dimanche = self.lundi + timedelta(days=6)
        return self.matchs_filtres().filter(
            date_heure__date__gte=self.lundi, date_heure__date__lte=self.dimanche
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        matchs = list(self.object_list)

        # Semaine affichée et navigation ‹ ›
        context["lundi"], context["dimanche"] = self.lundi, self.dimanche
        context["est_semaine_courante"] = self.lundi == lundi_de(timezone.localdate())
        context["url_semaine_precedente"] = url_avec(self.request, semaine=(self.lundi - timedelta(days=7)).isoformat())
        context["url_semaine_suivante"] = url_avec(self.request, semaine=(self.lundi + timedelta(days=7)).isoformat())
        context["url_cette_semaine"] = url_avec(self.request, semaine=None)
        # Mini-calendrier : adresse modèle (filtres conservés) et jours qui ont des matchs
        context["url_semaine_modele"] = url_avec(self.request, semaine="AAAA-MM-JJ")
        context["jours_avec_matchs"] = sorted({
            timezone.localtime(d).date().isoformat()
            for d in self.matchs_filtres(avec_statut=False).values_list("date_heure", flat=True)
        })

        # Matchs regroupés par jour (seuls les jours qui ont des matchs apparaissent)
        jours = []
        for match in matchs:
            jour = timezone.localtime(match.date_heure).date()
            if not jours or jours[-1]["date"] != jour:
                jours.append({"date": jour, "matchs": []})
            jours[-1]["matchs"].append(match)
        context["jours"] = jours

        # Semaine vide : prochain match (ou dernier match) avec les mêmes filtres
        if not matchs:
            filtres = self.matchs_filtres()
            prochain = filtres.filter(date_heure__date__gt=self.dimanche).first()
            precedent = filtres.filter(date_heure__date__lt=self.lundi).order_by("-date_heure").first()
            for nom, match in [("suivant", prochain), ("precedent", precedent)]:
                if match:
                    context[f"match_{nom}"] = match
                    context[f"url_match_{nom}"] = url_avec(
                        self.request, semaine=lundi_de(timezone.localtime(match.date_heure).date()).isoformat()
                    )

        # Filtres : compétition (menu) et statut (pastilles avec le nombre de matchs de la semaine)
        context["competitions"] = Competition.objects.all()
        context["competition_choisie"] = self.request.GET.get("competition", "")
        statut_choisi = self.request.GET.get("statut", "")
        context["statut_choisi"] = statut_choisi
        semaine_sans_statut = self.matchs_filtres(avec_statut=False).filter(
            date_heure__date__gte=self.lundi, date_heure__date__lte=self.dimanche
        )
        # Équipes : « Mon équipe » en tête, puis les clubs (de la compétition choisie, s'il y en a une)
        context["equipe_choisie"] = self.request.GET.get("equipe", "")
        context["mes_equipes"] = list(mes_equipes(self.request.user))
        competition = self.request.GET.get("competition", "")
        equipes = Equipe.objects.order_by("nom")
        if competition.isdigit():
            equipes = equipes.filter(competitions__pk=competition)
        context["equipes_filtre"] = [e for e in equipes.distinct() if e not in context["mes_equipes"]]
        if context["mes_equipes"]:
            context["url_mon_equipe"] = url_avec(self.request, equipe=context["mes_equipes"][0].pk)
        context["url_sans_filtres"] = url_avec(self.request, competition=None, equipe=None, statut=None)
        context["pastilles_statut"] = [{
            "code": "", "libelle": "Tous", "nombre": semaine_sans_statut.count(),
            "url": url_avec(self.request, statut=None), "actif": not statut_choisi,
        }] + [{
            "code": code, "libelle": libelle, "nombre": semaine_sans_statut.filter(statut=code).count(),
            "url": url_avec(self.request, statut=code), "actif": statut_choisi == code,
        } for code, libelle in Match.Statut.choices]

        # Indicateurs de la semaine
        context["nb_total"] = len(matchs)
        context["nb_programmes"] = sum(m.statut == Match.Statut.PROGRAMME for m in matchs)
        context["nb_termines"] = sum(m.statut == Match.Statut.TERMINE for m in matchs)
        context["nb_valides"] = sum(m.est_valide for m in matchs)
        context["prochain_match"] = (
            Match.objects.filter(statut=Match.Statut.PROGRAMME, date_heure__gte=timezone.now())
            .order_by("date_heure")
            .first()
        )
        return context


class MatchDetailView(ConnexionRequiseMixin, DetailView):
    """Détail d'un match en onglets : Résumé, Statistiques, Analyse (match terminé), Événements.
    L'onglet est dans l'URL (?onglet=statistiques) : aucun JavaScript nécessaire."""

    model = Match
    menu_actif = "matchs"
    ONGLETS = ["resume", "statistiques", "analyse", "evenements"]

    def onglet_choisi(self):
        onglet = self.request.GET.get("onglet")
        if onglet == "analyse" and self.object.statut != Match.Statut.TERMINE:
            onglet = None       # l'analyse n'existe qu'après le match
        if onglet in self.ONGLETS:
            return onglet
        # Par défaut : le résumé d'un match terminé, la saisie des événements sinon
        termine = self.object.statut == Match.Statut.TERMINE or self.object.est_valide
        return "resume" if termine else "evenements"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        match = self.object
        evenements = list(match.evenements.select_related("equipe", "joueur", "joueur_entrant"))
        context["evenements"] = evenements
        context["onglet"] = self.onglet_choisi()
        context["peut_preparer"] = (
            match.statut == Match.Statut.PROGRAMME and bool(equipes_preparables(self.request.user, match)))

        # Onglet Résumé
        context["frise"] = frise_du_match(match, evenements)
        context["faits"] = faits_du_match(match, evenements)

        # Onglet Statistiques : vue « Ce match » (radar + barres) ou « Écart à leur moyenne »
        context["comparaison_match"] = comparer_un_match(match)
        context["vue_stats"] = "moyenne" if self.request.GET.get("vue") == "moyenne" else "match"
        if context["comparaison_match"]:
            stats = {stat.equipe_id: stat for stat in match.statistiques.all()}
            context["radar"] = geometrie_radar(
                stats[match.equipe_domicile_id], stats[match.equipe_exterieur_id]
            )
            if context["vue_stats"] == "moyenne":
                context["ecarts"] = ecarts_a_la_moyenne(match)
                context["saison_match"] = libelle_saison(saison_de(match.competition.date_debut))

        # Onglet Analyse : calculé seulement si on l'ouvre (il peut télécharger un fichier)
        if context["onglet"] == "analyse":
            context["mention_statsbomb"] = sources.MENTION_STATSBOMB
            cote = "exterieur" if self.request.GET.get("equipe") == "exterieur" else "domicile"
            rapport = RapportAnalyseIA.objects.filter(match=match).first()
            context["rapport"] = rapport
            context["peut_generer_rapport"] = peut_generer_rapport(self.request.user, match, rapport is not None)
            try:
                analyse = analyser_match(match)
                context["dessins"] = preparer_dessins(match, analyse, cote) if analyse else None
                if rapport:
                    context["rapport_perime"] = not rapport_a_jour(rapport, match, analyse)
            except sources.ErreurSource as erreur:
                context["erreur_analyse"] = str(erreur)
        return context


class RapportGenererView(ConnexionRequiseMixin, UserPassesTestMixin, View):
    """Bouton « Générer / Régénérer le rapport » : la seule page qui appelle Gemini pour un match.
    POST uniquement. Staff et Admin ; l'entraîneur d'un des deux clubs pour le premier rapport
    (voir peut_generer_rapport)."""

    def test_func(self):
        match = get_object_or_404(Match, pk=self.kwargs["pk"])
        return peut_generer_rapport(self.request.user, match, RapportAnalyseIA.objects.filter(match=match).exists())

    def post(self, request, pk):
        match = get_object_or_404(Match, pk=pk, statut=Match.Statut.TERMINE)
        try:
            rapport, erreur = generer_rapport(match, request.user)
        except sources.ErreurSource as err:
            messages.error(request, f"Rapport non généré : les données du match sont injoignables. {err}")
        else:
            if getattr(rapport, "erreur_voix", ""):
                messages.info(request, f"{rapport.erreur_voix} La voix du navigateur sera utilisée.")
            if not erreur:
                messages.success(request, "Le rapport de l'analyste est prêt.")
            elif rapport.source == RapportAnalyseIA.Source.GEMINI:
                messages.warning(request, f"L'ancien rapport est conservé. {erreur}")
            else:
                messages.warning(request, f"Rapport écrit sans l'IA. {erreur}")
        return redirect(f"{match.get_absolute_url()}?onglet=analyse#rapport")


class PreparerMatchView(ConnexionRequiseMixin, UserPassesTestMixin, DetailView):
    """Coach tactique IA pour un match programmé : fiche de l'adversaire, équipe proposée, discussion.
    Réservé à l'entraîneur de l'une des deux équipes, au président et à l'admin."""

    model = Match
    template_name = "competitionApp/preparer_match.html"
    menu_actif = "matchs"

    def get_queryset(self):
        return Match.objects.filter(statut=Match.Statut.PROGRAMME).select_related(
            "competition", "equipe_domicile", "equipe_exterieur")

    def test_func(self):
        self.object = self.get_object()
        self.equipes = equipes_preparables(self.request.user, self.object)
        return bool(self.equipes)

    def equipe_choisie(self):
        """L'équipe demandée si l'utilisateur y a droit, sinon la première autorisée."""
        demande = self.request.POST.get("equipe") or self.request.GET.get("equipe")
        return next((e for e in self.equipes if str(e.pk) == demande), self.equipes[0])

    def derniere_conversation(self, equipe):
        """Chacun voit seulement ses propres conversations."""
        return ConversationTactique.objects.filter(
            match=self.object, equipe=equipe, auteur=self.request.user).select_related("composition").first()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        equipe = self.equipe_choisie()
        dossier = Dossier(self.object, equipe)
        conversation = self.derniere_conversation(equipe)
        context.update(equipe=equipe, equipes=self.equipes, dossier=dossier, conversation=conversation,
                       impossible=dossier.pourquoi_impossible(), mention_statsbomb=sources.MENTION_STATSBOMB)
        # Composition déjà préparée pour ce match (par le coach IA ou à la main) : on l'affiche
        composition = (Composition.objects.filter(match=self.object, equipe=equipe, deleted_at__isnull=True)
                       .order_by("-updated_at").first())
        if composition:
            context["composition_liee"] = composition
            context["composition_url"] = self.url_editeur(composition, equipe)
        if conversation:
            context["changements"] = changes = changements(conversation, dossier)
            context["dessin"] = dessiner_equipe(conversation.proposition, dossier, changes["ids"] if changes else frozenset())
            context["plus_valable"] = verifier_equipe(conversation.proposition, dossier.disponibles)
            context["questions_restantes"] = QUESTIONS_MAX - conversation.nb_questions
            context["question_longueur"] = QUESTION_LONGUEUR
            context["question"] = self.request.session.pop("question_coach", "")
        context["etapes"] = etapes_de_preparation(dossier, conversation, composition, context.get("plus_valable", ""))
        return context

    def url_editeur(self, composition, equipe):
        """L'éditeur de composition, avec l'adresse de cette page pour que « Retour » y ramène."""
        retour = f"{self.request.path}?equipe={equipe.pk}"
        return reverse("entraineur:composition_editer", kwargs={"pk": composition.pk}) + "?" + urlencode({"retour": retour})

    def post(self, request, *args, **kwargs):
        equipe = self.equipe_choisie()
        dossier, conversation = Dossier(self.object, equipe), self.derniere_conversation(equipe)
        action, ancre = request.POST.get("action"), "proposition"
        try:
            if action == "proposer":
                _, erreur = proposer(dossier, request.user)
                if erreur:
                    messages.warning(request, f"Proposition faite sans l'IA. {erreur}")
            elif action == "brouillon" and conversation:
                composition = ouvrir_brouillon(conversation, dossier, request.user)
                messages.success(request, "Brouillon ouvert : vérifiez l'équipe avant de la valider.")
                return redirect(self.url_editeur(composition, equipe))
            elif action == "message" and conversation:
                ancre = "discussion"
                self.envoyer_question(dossier, conversation)
        except PreparationImpossible as err:
            messages.error(request, str(err))
        return redirect(f"{request.path}?equipe={equipe.pk}#{ancre}")

    def envoyer_question(self, dossier, conversation):
        question = self.request.POST.get("question", "").strip()[:QUESTION_LONGUEUR]
        if not question:
            messages.error(self.request, "Écrivez d'abord votre question.")
        elif conversation.nb_questions >= QUESTIONS_MAX:
            messages.error(self.request, "Limite de messages atteinte pour cette conversation.")
        elif dossier.pourquoi_impossible():
            messages.error(self.request, dossier.pourquoi_impossible())
        else:
            try:
                discuter(dossier, conversation, question)
            except ErreurIA as err:
                self.request.session["question_coach"] = question       # pour ne pas la retaper
                messages.warning(self.request, f"Le coach IA n'a pas pu répondre. {err}")


class MatchCreateView(GestionRequiseMixin, CreateView):
    model = Match
    form_class = MatchForm
    menu_actif = "planifier"


class MatchUpdateView(GestionRequiseMixin, UpdateView):
    model = Match
    form_class = MatchModifierForm
    menu_actif = "matchs"

    def get_queryset(self):
        # Règle métier : un match validé ne peut plus être modifié (erreur 404)
        return Match.objects.filter(valide_par__isnull=True)


class MatchDeleteView(GestionRequiseMixin, DeleteView):
    model = Match
    success_url = reverse_lazy("competitionApp:match_list")
    menu_actif = "matchs"

    def get_queryset(self):
        # Règle métier : un match validé ne peut plus être supprimé (erreur 404)
        return Match.objects.filter(valide_par__isnull=True)


# ---------------------------------------------------------------------------
# Validation du résultat final
# ---------------------------------------------------------------------------

class MatchValidationView(GestionRequiseMixin, FormMixin, DetailView):
    """Saisie du score final + validation (Staff et Admin).

    DetailView affiche le match, FormMixin ajoute le formulaire du score
    (combinaison proposée par la documentation Django).
    Après validation, le match, ses événements et son score sont verrouillés."""

    model = Match
    form_class = ValidationResultatForm
    template_name = "competitionApp/match_validation.html"
    menu_actif = "matchs"

    def get_queryset(self):
        # Protection côté serveur : même en tapant l'URL à la main, on ne peut valider
        # qu'un match « Terminé » et pas encore validé (sinon erreur 404).
        return Match.objects.filter(statut=Match.Statut.TERMINE, valide_par__isnull=True)

    def get_initial(self):
        # Score déjà saisi (ex : après une annulation de validation), sinon score
        # calculé à partir des buts enregistrés dans les événements.
        if self.object.score_domicile is not None and self.object.score_exterieur is not None:
            return {
                "score_domicile": self.object.score_domicile,
                "score_exterieur": self.object.score_exterieur,
            }
        # Sinon : buts du dernier fichier importé (choix « pré-remplir la validation »)
        dernier_import = self.object.imports.filter(statut=ImportStatistiques.Statut.APPLIQUE) \
            .order_by("-date_application").first()
        if dernier_import:
            buts = dernier_import.buts_par_equipe()
            if self.object.equipe_domicile_id in buts and self.object.equipe_exterieur_id in buts:
                return {
                    "score_domicile": buts[self.object.equipe_domicile_id],
                    "score_exterieur": buts[self.object.equipe_exterieur_id],
                }
        domicile, exterieur = self.object.score_selon_evenements()
        return {"score_domicile": domicile, "score_exterieur": exterieur}

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["match"] = self.object  # pour afficher le nom des équipes dans les libellés
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["score_evenements"] = self.object.score_selon_evenements()
        return context

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()  # 404 si le match n'est pas validable
        form = self.get_form()
        if form.is_valid():
            return self.form_valid(form)
        return self.form_invalid(form)  # réaffiche la page avec les erreurs

    def form_valid(self, form):
        match = self.object
        match.score_domicile = form.cleaned_data["score_domicile"]
        match.score_exterieur = form.cleaned_data["score_exterieur"]
        match.marquer_valide(self.request.user)  # valide_par + date_validation
        match.save()

        # Avertissement (non bloquant) si le score saisi ne correspond pas aux événements
        score_evenements = match.score_selon_evenements()
        if (match.score_domicile, match.score_exterieur) != score_evenements:
            messages.warning(
                self.request,
                f"Score validé {match.score_domicile}-{match.score_exterieur}, mais les événements "
                f"enregistrés donnent {score_evenements[0]}-{score_evenements[1]}.",
            )
        messages.success(self.request, "Résultat validé : le match est maintenant verrouillé.")
        return redirect(match)


class MatchAnnulerValidationView(AdminRequisMixin, DetailView):
    """Déverrouille un match validé (Admin uniquement).
    GET : page de confirmation. POST : annulation."""

    model = Match
    template_name = "competitionApp/match_annuler_validation.html"
    menu_actif = "matchs"

    def get_queryset(self):
        return Match.objects.filter(valide_par__isnull=False)

    def post(self, request, *args, **kwargs):
        match = self.get_object()
        match.annuler_validation()
        messages.success(request, "Validation annulée : le match peut de nouveau être modifié.")
        return redirect(match)


# ---------------------------------------------------------------------------
# Statistiques d'un match (saisie des deux équipes sur une seule page)
# ---------------------------------------------------------------------------

class MatchStatistiquesView(GestionRequiseMixin, DetailView):
    """Ancienne saisie manuelle des statistiques : supprimée.

    Les statistiques d'équipe ne se saisissent plus à la main ; elles s'importent
    (StatsBomb ou fichier CSV/JSON). L'adresse est conservée pour les anciens liens et
    redirige vers l'import du match (mêmes droits : Staff / Admin, match terminé non validé)."""

    model = Match
    menu_actif = "matchs"

    def get_queryset(self):
        return Match.objects.filter(statut=Match.Statut.TERMINE, valide_par__isnull=True)

    def get(self, request, *args, **kwargs):
        match = self.get_object()  # 404 si le match n'accepte pas de statistiques
        messages.info(request, "Les statistiques ne se saisissent plus à la main : importez-les.")
        return redirect("competitionApp:import_choix", pk=match.pk)

    post = get


class MatchPerformancesView(GestionRequiseMixin, DetailView):
    """Saisie / modification des statistiques individuelles d'un match terminé."""

    model = Match
    template_name = "competitionApp/match_performances.html"
    menu_actif = "matchs"

    def get_queryset(self):
        return Match.objects.filter(statut=Match.Statut.TERMINE, valide_par__isnull=True)

    def creer_formulaires(self, donnees=None):
        performances = {
            performance.joueur_id: performance
            for performance in Performance.objects.filter(match=self.object)
        }
        groupes = []
        for equipe in (self.object.equipe_domicile, self.object.equipe_exterieur):
            lignes = []
            joueurs = Joueur.objects.filter(equipe=equipe, is_active=True).order_by("nom", "prenom")
            for joueur in joueurs:
                performance = performances.get(joueur.pk)
                initial = {
                    "titulaire": False,
                    "minutes_jouees": 0,
                    "buts": 0,
                    "passes_decisives": 0,
                    "tirs": 0,
                    "cartons_jaunes": 0,
                    "cartons_rouges": 0,
                }
                if performance:
                    initial = {
                        champ: getattr(performance, champ)
                        for champ in initial
                    }
                lignes.append({
                    "joueur": joueur,
                    "form": PerformanceMatchForm(
                        donnees,
                        initial=initial,
                        prefix=f"joueur-{joueur.pk}",
                    ),
                })
            groupes.append({"equipe": equipe, "lignes": lignes})
        return groupes

    def get_context_data(self, **kwargs):
        if "groupes_performances" not in kwargs:
            kwargs["groupes_performances"] = self.creer_formulaires()
        return super().get_context_data(**kwargs)

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        groupes = self.creer_formulaires(request.POST)
        formulaires = [
            ligne["form"]
            for groupe in groupes
            for ligne in groupe["lignes"]
        ]
        formulaires_valides = [form.is_valid() for form in formulaires]
        if all(formulaires_valides):
            with transaction.atomic():
                for groupe in groupes:
                    for ligne in groupe["lignes"]:
                        valeurs = ligne["form"].cleaned_data
                        requete = Performance.objects.filter(
                            match=self.object,
                            joueur=ligne["joueur"],
                        )
                        if not any(valeurs.values()):
                            requete.delete()
                        else:
                            Performance.objects.update_or_create(
                                match=self.object,
                                joueur=ligne["joueur"],
                                defaults=valeurs,
                            )
            messages.success(request, "Performances individuelles enregistrées.")
            return redirect(self.object.get_absolute_url() + "?onglet=statistiques")

        return self.render_to_response(
            self.get_context_data(groupes_performances=groupes)
        )


# ---------------------------------------------------------------------------
# Comparateur de performances
# ---------------------------------------------------------------------------

class ComparateurView(ConnexionRequiseMixin, TemplateView):
    """Compare deux équipes (moyennes par match) sur les matchs validés,
    éventuellement filtrés par compétition et par période. Accessible à tous les rôles."""

    template_name = "competitionApp/comparateur.html"
    menu_actif = "comparateur"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Formulaire en GET : vide au premier affichage, rempli après « Comparer ».
        # Lien « Comparer deux équipes » depuis un classement (?competition=3) :
        # la compétition est pré-remplie, sans afficher d'erreurs sur les équipes.
        if "equipe_a" in self.request.GET or "equipe_b" in self.request.GET:
            form = ComparateurForm(self.request.GET)
        else:
            form = ComparateurForm(initial=self.request.GET.dict())
        context["form"] = form
        if form.is_valid():
            context["comparaison"] = comparer_equipes(
                form.cleaned_data["equipe_a"],
                form.cleaned_data["equipe_b"],
                competition=form.cleaned_data["competition"],
                date_debut=form.cleaned_data["date_debut"],
                date_fin=form.cleaned_data["date_fin"],
            )
            equipe_a = form.cleaned_data["equipe_a"]
            equipe_b = form.cleaned_data["equipe_b"]
            filtres = {
                "competition": form.cleaned_data["competition"],
                "date_debut": form.cleaned_data["date_debut"],
                "date_fin": form.cleaned_data["date_fin"],
            }
            context["equipe_a"], context["equipe_b"] = equipe_a, equipe_b
            comparaison = context["comparaison"]
            if comparaison["moyennes_a"]["nb_matchs"] and comparaison["moyennes_b"]["nb_matchs"]:
                context["radar"] = geometrie_radar(comparaison["moyennes_a"], comparaison["moyennes_b"])
            context["formes"] = [
                {"equipe": equipe, "forme": forme_recente(equipe, **filtres)}
                for equipe in (equipe_a, equipe_b)
            ]
            context["confrontations"] = confrontations_directes(equipe_a, equipe_b, **filtres)
        return context


# ---------------------------------------------------------------------------
# CRUD Événement de match
# (la consultation se fait dans la page de détail du match)
# ---------------------------------------------------------------------------

def limiter_choix_evenement(form, match):
    """Dans les listes déroulantes, on ne propose que les deux équipes du match
    et leurs joueurs."""
    equipes = [match.equipe_domicile_id, match.equipe_exterieur_id]
    joueurs = Joueur.objects.filter(equipe__in=equipes)
    form.fields["equipe"].queryset = Equipe.objects.filter(pk__in=equipes)
    form.fields["joueur"].queryset = joueurs
    form.fields["joueur_entrant"].queryset = joueurs


class EvenementCreateView(GestionRequiseMixin, CreateView):
    model = EvenementMatch
    form_class = EvenementMatchForm
    menu_actif = "matchs"

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        # Le match vient de l'URL : matchs/<match_pk>/evenements/ajouter/
        # On le fixe AVANT la validation pour que clean() du modèle puisse l'utiliser.
        match = get_object_or_404(Match, pk=self.kwargs["match_pk"])
        form.instance.match = match
        limiter_choix_evenement(form, match)
        return form

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["match"] = context["form"].instance.match
        return context

    def get_success_url(self):
        return self.object.match.get_absolute_url() + "?onglet=evenements"


class EvenementUpdateView(GestionRequiseMixin, UpdateView):
    model = EvenementMatch
    form_class = EvenementMatchForm
    menu_actif = "matchs"

    def get_queryset(self):
        # On ne modifie pas les événements d'un match déjà validé
        return EvenementMatch.objects.filter(match__valide_par__isnull=True)

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        limiter_choix_evenement(form, self.object.match)
        return form

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["match"] = self.object.match
        return context

    def get_success_url(self):
        return self.object.match.get_absolute_url() + "?onglet=evenements"


class EvenementDeleteView(GestionRequiseMixin, DeleteView):
    model = EvenementMatch
    menu_actif = "matchs"

    def get_queryset(self):
        return EvenementMatch.objects.filter(match__valide_par__isnull=True)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["match"] = self.object.match
        return context

    def get_success_url(self):
        return self.object.match.get_absolute_url() + "?onglet=evenements"


# ---------------------------------------------------------------------------
# Import des statistiques (ETL) : Extraire -> Transformer -> Charger
#   Les vues orchestrent ; le travail est fait par sources.py (Extraire),
#   importation.py + controles.py (Transformer) et ImportStatistiques (Charger).
# ---------------------------------------------------------------------------

DUREE_VIE_BROUILLON = timedelta(days=1)


def creer_brouillon(request, match, extrait, mode, infos=None):
    """Transforme le contenu extrait en format commun et le range dans un brouillon
    (zone de transit). Renvoie l'import créé, ou None si le fichier est illisible."""
    try:
        donnees = importation.lire(extrait["source"], extrait["contenu"])
    except importation.ErreurFormat as erreur:
        for message in erreur.erreurs:
            messages.error(request, message)
        return None

    # Correspondances : celles déjà mémorisées, ou un nom identique à l'équipe du match
    equipes_match = [(match.equipe_domicile_id, str(match.equipe_domicile)),
                     (match.equipe_exterieur_id, str(match.equipe_exterieur))]
    memoire = dict(CorrespondanceEquipe.objects.filter(
        source=extrait["source"], nom_externe__in=[e["nom"] for e in donnees["equipes"]],
        equipe_id__in=[pk for pk, _ in equipes_match],
    ).values_list("nom_externe", "equipe_id"))
    correspondances, suggestions = {}, {}
    for equipe in donnees["equipes"]:
        nom = equipe["nom"]
        identiques = [pk for pk, nom_app in equipes_match if importation.normaliser(nom_app) == importation.normaliser(nom)]
        if nom in memoire:
            correspondances[nom] = memoire[nom]
        elif identiques:
            correspondances[nom] = identiques[0]
        else:
            suggestion = importation.suggerer_equipe(nom, equipes_match)
            if suggestion:
                suggestions[nom] = suggestion
    donnees["correspondances"] = correspondances
    donnees["suggestions"] = suggestions
    donnees["infos"] = infos or {}

    # Ménage : les brouillons abandonnés depuis plus d'un jour
    ImportStatistiques.objects.filter(
        statut=ImportStatistiques.Statut.BROUILLON, date_creation__lt=timezone.now() - DUREE_VIE_BROUILLON
    ).delete()
    return ImportStatistiques.objects.create(
        match=match, auteur=request.user, source=extrait["source"], mode=mode,
        nom_fichier=extrait["nom_fichier"], reference_externe=extrait["reference_externe"],
        empreinte=extrait["empreinte"], donnees=donnees,
    )


class ImportChoixView(GestionRequiseMixin, DetailView):
    """Étape 1 : choisir d'où viennent les données (StatsBomb en direct ou fichier du PC)."""

    model = Match
    template_name = "competitionApp/import_choix.html"
    menu_actif = "matchs"

    def get_queryset(self):
        # Seul un match « Terminé » et non validé accepte des statistiques (sinon 404)
        return Match.objects.filter(statut=Match.Statut.TERMINE, valide_par__isnull=True)

    def competition_choisie(self):
        """« 55:282 » -> (55, 282) ; sinon la compétition StatsBomb d'origine du match, ou None."""
        valeur = self.request.GET.get("competition") or self.request.POST.get("competition") or ""
        morceaux = valeur.split(":")
        if len(morceaux) == 2 and all(m.isdigit() for m in morceaux):
            return int(morceaux[0]), int(morceaux[1])
        return reference_competition(self.object.competition)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("form_fichier", ImportFichierForm())
        context["mention_statsbomb"] = sources.MENTION_STATSBOMB
        # Les listes StatsBomb se chargent directement (gardées 1 heure en cache)
        try:
            context["competitions"] = sources.competitions_statsbomb()
            choisie = self.competition_choisie()
            if choisie:
                context["competition_choisie"] = f"{choisie[0]}:{choisie[1]}"
                matchs = sources.matchs_statsbomb(*choisie)
                initial = {}
                if choisie == reference_competition(self.object.competition):   # match rejoué : déjà choisi
                    trouve = trouver_match_statsbomb(self.object, matchs)
                    initial = {"match_id": str(trouve["match_id"]) if trouve else None}
                context["match_trouve"] = bool(initial.get("match_id"))
                context.setdefault("form_statsbomb", ImportStatsBombForm(matchs=matchs, initial=initial))
        except sources.ErreurSource as erreur:
            context["erreur_statsbomb"] = str(erreur)
        return context

    def post(self, request, *args, **kwargs):
        self.object = match = self.get_object()
        if request.POST.get("action") == "statsbomb":
            choisie = self.competition_choisie()
            try:
                matchs = sources.matchs_statsbomb(*choisie) if choisie else []
                form = ImportStatsBombForm(request.POST, matchs=matchs)
                if not form.is_valid():
                    return self.render_to_response(self.get_context_data(form_statsbomb=form))
                infos = next(m for m in matchs if str(m["match_id"]) == form.cleaned_data["match_id"])
                extrait = sources.evenements_statsbomb(form.cleaned_data["match_id"])
            except sources.ErreurSource as erreur:
                messages.error(request, str(erreur))
                return redirect(request.get_full_path())
            import_stats = creer_brouillon(request, match, extrait, ImportStatistiques.Mode.DIRECT, infos)
        else:
            form = ImportFichierForm(request.POST, request.FILES)
            if not form.is_valid():
                return self.render_to_response(self.get_context_data(form_fichier=form))
            try:
                extrait = sources.lire_fichier_envoye(form.cleaned_data["fichier"])
            except sources.ErreurSource as erreur:
                messages.error(request, str(erreur))
                return redirect(request.path)
            import_stats = creer_brouillon(request, match, extrait, ImportStatistiques.Mode.FICHIER)
        if import_stats is None:
            return redirect(request.get_full_path())
        return redirect("competitionApp:import_detail", pk=import_stats.pk)


class ImportDetailView(GestionRequiseMixin, DetailView):
    """Étapes 2 à 4 : correspondance des équipes, aperçu des contrôles, confirmation.
    Pour un import déjà traité : sa fiche dans le journal."""

    model = ImportStatistiques
    template_name = "competitionApp/import_detail.html"
    context_object_name = "import_stats"
    menu_actif = "donnees"

    def get_queryset(self):
        return ImportStatistiques.objects.select_related(
            "match__competition", "match__equipe_domicile", "match__equipe_exterieur", "auteur"
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        import_stats, match = self.object, self.object.match
        noms = {match.equipe_domicile_id: match.equipe_domicile, match.equipe_exterieur_id: match.equipe_exterieur}
        context["lignes"] = [{
            "nom_fichier": equipe["nom"],
            "equipe": noms.get(import_stats.correspondances.get(equipe["nom"])),
            "stats": equipe["stats"],
            "buts": equipe.get("buts"),
        } for equipe in import_stats.equipes_du_fichier()]
        context["mention_statsbomb"] = sources.MENTION_STATSBOMB
        context["peut_annuler"] = import_stats.peut_etre_annule_par(self.request.user)
        if import_stats.est_brouillon:
            controle = import_stats.controler()
            context["controle"] = controle
            context["correspondances_completes"] = len(import_stats.correspondances) == len(context["lignes"])
            if "form_correspondance" not in context:
                initial = {f"equipe_{i}": str(import_stats.correspondances.get(
                    e["nom"], import_stats.donnees.get("suggestions", {}).get(e["nom"], "")))
                    for i, e in enumerate(import_stats.equipes_du_fichier())}
                context["form_correspondance"] = CorrespondanceForm(import_stats=import_stats, initial=initial)
        return context

    def post(self, request, *args, **kwargs):
        self.object = import_stats = self.get_object()
        if not import_stats.est_brouillon:
            messages.error(request, "Cet import a déjà été traité.")
            return redirect(request.path)

        if request.POST.get("action") == "correspondance":
            form = CorrespondanceForm(request.POST, import_stats=import_stats)
            if not form.is_valid():
                return self.render_to_response(self.get_context_data(form_correspondance=form))
            import_stats.donnees["correspondances"] = form.correspondances()
            import_stats.save(update_fields=["donnees"])
            # On mémorise : aux prochains imports, cette étape sera sautée
            for nom, equipe_id in form.correspondances().items():
                CorrespondanceEquipe.objects.update_or_create(
                    source=import_stats.source, nom_externe=nom, defaults={"equipe_id": equipe_id}
                )
            messages.success(request, "Correspondance des équipes enregistrée.")
            return redirect(request.path)

        # action « confirmer » : étape Charger
        try:
            import_stats.appliquer(request.user)
        except ValidationError as erreur:
            for message in erreur.messages:
                messages.error(request, message)
            return redirect(request.path)
        messages.success(request, "Import confirmé : les statistiques du match sont enregistrées.")
        return redirect(import_stats.match.get_absolute_url() + "?onglet=statistiques")


class ImportAbandonView(GestionRequiseMixin, View):
    """Supprime un brouillon (rien n'a encore été écrit dans les statistiques)."""

    def post(self, request, pk):
        import_stats = get_object_or_404(ImportStatistiques, pk=pk, statut=ImportStatistiques.Statut.BROUILLON)
        match = import_stats.match
        import_stats.delete()
        messages.info(request, "Import abandonné : aucune statistique n'a été modifiée.")
        return redirect(match.get_absolute_url() + "?onglet=statistiques")


class ImportAnnulerView(GestionRequiseMixin, View):
    """Annule un import appliqué : les statistiques reviennent à leur état d'avant."""

    def post(self, request, pk):
        import_stats = get_object_or_404(ImportStatistiques, pk=pk)
        if not import_stats.peut_etre_annule_par(request.user):
            raise PermissionDenied("Seuls l'auteur ou un Admin peuvent annuler le dernier import d'un match non validé.")
        import_stats.annuler(request.user)
        messages.success(request, "Import annulé : les statistiques sont revenues à leur état précédent.")
        return redirect("competitionApp:import_detail", pk=import_stats.pk)


class DonneesView(ConnexionRequiseMixin, TemplateView):
    """Page « Données » : export CSV (tout le monde) et journal des imports (Staff / Admin)."""

    template_name = "competitionApp/donnees.html"
    menu_actif = "donnees"
    NOMBRE_IMPORTS = 50

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["form_export"] = ExportForm()
        context["nb_matchs_exportables"] = exportation.matchs_a_exporter().count()
        context["colonnes_export"] = exportation.ENTETES
        if context["peut_gerer"]:
            context["imports"] = ImportStatistiques.objects.exclude(
                statut=ImportStatistiques.Statut.BROUILLON
            ).select_related("match__equipe_domicile", "match__equipe_exterieur", "auteur")[: self.NOMBRE_IMPORTS]
            context["brouillons"] = ImportStatistiques.objects.filter(
                statut=ImportStatistiques.Statut.BROUILLON, auteur=self.request.user
            ).select_related("match__equipe_domicile", "match__equipe_exterieur")
        return context


class ExportCsvView(ConnexionRequiseMixin, View):
    """Export des statistiques des matchs validés (tout utilisateur connecté)."""

    def get(self, request):
        form = ExportForm(request.GET)
        if not form.is_valid():
            messages.error(request, "Filtres d'export invalides.")
            return redirect("competitionApp:donnees")
        competition, saison = form.cleaned_data["competition"], form.cleaned_data["saison"]
        matchs = exportation.matchs_a_exporter(competition, saison)
        texte = exportation.ecrire_csv(exportation.lignes_export(matchs))

        morceaux = ["statistiques"]
        if competition:
            morceaux.append(f"competition{competition.pk}")
        if saison:
            morceaux.append(libelle_saison(saison))
        reponse = HttpResponse(texte.encode("utf-8-sig"), content_type="text/csv; charset=utf-8")
        reponse["Content-Disposition"] = f'attachment; filename="{"_".join(morceaux)}.csv"'
        return reponse


class ModeleCsvView(ConnexionRequiseMixin, View):
    """Télécharge le modèle CSV (UTF-8 avec BOM pour qu'Excel affiche bien les accents)."""

    def get(self, request):
        reponse = HttpResponse(importation.modele_csv().encode("utf-8-sig"), content_type="text/csv; charset=utf-8")
        reponse["Content-Disposition"] = 'attachment; filename="modele_statistiques.csv"'
        return reponse
