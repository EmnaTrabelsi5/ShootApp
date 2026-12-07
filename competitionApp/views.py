from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    ListView,
    TemplateView,
    UpdateView,
)
from django.views.generic.edit import FormMixin

from equipeApp.models import Equipe
from joueurApp.models import Joueur, Performance
from utilisateurApp.models import Utilisateur
from utilisateurApp.roles import est_admin

from .calendrier import bornes_saison, libelle_saison, lire_date, lire_saison, lundi_de, saison_de
from .classement import LIBELLES_CRITERES, calculer_classement
from .forms import (
    ComparateurForm,
    CompetitionForm,
    EvenementMatchForm,
    MatchForm,
    MatchModifierForm,
    PerformanceMatchForm,
    StatistiqueMatchForm,
    ValidationResultatForm,
)
from .models import Competition, EvenementMatch, Match, StatistiqueMatch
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

class MatchListView(ConnexionRequiseMixin, ListView):
    """Matchs d'une semaine (par défaut la semaine en cours), regroupés par jour.
    Filtres : compétition (menu déroulant) et statut (pastilles)."""

    model = Match
    menu_actif = "matchs"

    def matchs_filtres(self, avec_statut=True):
        """Matchs filtrés par compétition (et par statut si demandé), toutes dates confondues."""
        queryset = Match.objects.select_related(
            "competition", "equipe_domicile", "equipe_exterieur", "valide_par"
        ).order_by("date_heure")
        competition = self.request.GET.get("competition", "")
        statut = self.request.GET.get("statut", "")
        if competition.isdigit():
            queryset = queryset.filter(competition_id=competition)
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
        context["pastilles_statut"] = [{
            "libelle": "Tous", "nombre": semaine_sans_statut.count(),
            "url": url_avec(self.request, statut=None), "actif": not statut_choisi,
        }] + [{
            "libelle": libelle, "nombre": semaine_sans_statut.filter(statut=code).count(),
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
    """Détail d'un match en 3 onglets : Résumé, Statistiques, Événements.
    L'onglet est dans l'URL (?onglet=statistiques) : aucun JavaScript nécessaire."""

    model = Match
    menu_actif = "matchs"
    ONGLETS = ["resume", "statistiques", "evenements"]

    def onglet_choisi(self):
        onglet = self.request.GET.get("onglet")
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
        return context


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
    """Saisie / modification des statistiques des DEUX équipes d'un match.

    La page contient deux formulaires StatistiqueMatchForm (préfixes « domicile » et
    « exterieur »). On les valide ensemble pour vérifier la règle qui concerne les deux
    équipes : la possession totale doit être de 100 %."""

    model = Match
    template_name = "competitionApp/match_statistiques.html"
    menu_actif = "matchs"

    def get_queryset(self):
        # Même verrouillage que les événements : match « Terminé » et non validé (sinon 404)
        return Match.objects.filter(statut=Match.Statut.TERMINE, valide_par__isnull=True)

    def creer_formulaires(self, donnees=None):
        """Retourne (formulaire domicile, formulaire extérieur).
        Si des statistiques existent déjà, le formulaire les modifie (pas de doublon)."""
        formulaires = []
        for prefixe, equipe in [
            ("domicile", self.object.equipe_domicile),
            ("exterieur", self.object.equipe_exterieur),
        ]:
            statistique = StatistiqueMatch.objects.filter(match=self.object, equipe=equipe).first()
            if statistique is None:
                statistique = StatistiqueMatch(match=self.object, equipe=equipe)
            # prefix : les champs s'appellent « domicile-tirs », « exterieur-tirs »...
            formulaires.append(StatistiqueMatchForm(donnees, instance=statistique, prefix=prefixe))
        return formulaires

    def get_context_data(self, **kwargs):
        if "form_domicile" not in kwargs:
            kwargs["form_domicile"], kwargs["form_exterieur"] = self.creer_formulaires()
        # Paires (champ domicile, champ extérieur) pour afficher les deux équipes face à face
        kwargs["lignes_saisie"] = list(zip(kwargs["form_domicile"], kwargs["form_exterieur"]))
        return super().get_context_data(**kwargs)

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()  # 404 si le match n'accepte pas de statistiques
        form_domicile, form_exterieur = self.creer_formulaires(request.POST)

        # On valide les deux formulaires (pas de « and » : on veut les erreurs des deux)
        domicile_valide = form_domicile.is_valid()
        exterieur_valide = form_exterieur.is_valid()

        if domicile_valide and exterieur_valide:
            total = form_domicile.cleaned_data["possession"] + form_exterieur.cleaned_data["possession"]
            if total == 100:
                # Les deux lignes sont enregistrées ensemble, ou aucune
                with transaction.atomic():
                    form_domicile.save()
                    form_exterieur.save()
                messages.success(request, "Statistiques du match enregistrées.")
                return redirect(self.object.get_absolute_url() + "?onglet=statistiques")

            erreur = f"La possession des deux équipes doit totaliser 100 % (actuellement {total} %)."
            form_domicile.add_error("possession", erreur)
            form_exterieur.add_error("possession", erreur)

        return self.render_to_response(
            self.get_context_data(form_domicile=form_domicile, form_exterieur=form_exterieur)
        )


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
