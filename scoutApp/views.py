import json

from django.contrib import messages
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse, reverse_lazy
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from equipeApp.models import Equipe
from joueurApp.models import Joueur, Performance

from utilisateurApp.permissions import AccesRequisMixin, acces_requis
from utilisateurApp.roles import peut_gerer_scouting, peut_voir_recrutement, peut_voir_scouting

from .forms import BrouillonIAForm, RapportScoutingForm, RecommandationForm, ScoutForm, SuiviForm
from .models import RapportScouting, Recommandation, Scout, SuiviJoueur
from .recherche_ia import LONGUEUR_MESSAGE, repondre
from .redaction_ia import NOTES, rediger
from .services import (
    POSTES,
    analyser_profondeur_effectif,
    collecter_candidats,
    evaluer_performances_par_joueur,
    evaluer_rapports_par_joueur,
    recommander_joueurs,
)
from .similarite import APPARITIONS_MIN, MINUTES_MIN, ids_comparables, trouver_similaires
from .stats_demo import joueurs_demo


class LectureScoutingMixin(AccesRequisMixin):
    """Consultation : Admin, Président, Entraîneur, Scout (connexion obligatoire)."""
    regle_acces = peut_voir_scouting
    message_acces = "Le scouting est réservé aux scouts, aux entraîneurs et à la direction."


class GestionScoutingMixin(AccesRequisMixin):
    """Création, modification, suppression : Scout et Admin."""
    regle_acces = peut_gerer_scouting
    message_acces = "Seuls les scouts et l'administrateur peuvent modifier le scouting."


class ScoutListView(LectureScoutingMixin, ListView):
    model = Scout
    template_name = "scoutApp/scout_list.html"
    context_object_name = "scouts"
    ordering = ["nom", "prenom"]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["rapport_count"] = RapportScouting.objects.count()
        context["recommendation_count"] = Recommandation.objects.count()
        context["pending_recommendation_count"] = Recommandation.objects.filter(
            statut=Recommandation.Statut.EN_ATTENTE
        ).count()
        context["recent_reports"] = RapportScouting.objects.select_related(
            "scout", "joueur"
        )[:5]
        context["top_recommendations"] = Recommandation.objects.select_related(
            "joueur"
        )[:5]
        return context


@acces_requis(peut_voir_recrutement, "Le recrutement est réservé aux scouts, aux entraîneurs et à la direction.")
def recrutement(request):
    equipes = list(
        Equipe.objects.prefetch_related("joueurs").order_by("nom")
    )
    equipe_id = request.GET.get("equipe_id", "").strip()
    if equipe_id:
        if not equipe_id.isdecimal():
            raise Http404
        equipe = next((item for item in equipes if item.pk == int(equipe_id)), None)
        if equipe is None:
            raise Http404
    else:
        equipe = equipes[0] if equipes else None

    poste_cible = request.GET.get("poste", "").strip()
    if poste_cible and poste_cible not in POSTES:
        raise Http404

    nombre_candidats = 0
    besoins_postes = []
    effectif_total = 0
    disponibles_total = 0
    if equipe:
        profondeur = analyser_profondeur_effectif(equipe)
        besoins_postes = [
            {
                "code": poste,
                "label": label,
                **profondeur[poste],
            }
            for poste, label in Joueur.Poste.choices
        ]
        joueurs_equipe = list(equipe.joueurs.all())
        effectif_total = len(joueurs_equipe)
        disponibles_total = sum(
            1 for joueur in joueurs_equipe
            if joueur.statut == Joueur.Statut.DISPONIBLE
        )

        tous_candidats = collecter_candidats()
        candidats_ids = [
            joueur.pk for joueur in tous_candidats
            if joueur.equipe_id != equipe.pk
        ]
        nombre_candidats = sum(
            1 for joueur in tous_candidats
            if joueur.equipe_id != equipe.pk
            and (not poste_cible or joueur.poste == poste_cible)
        )
        recommandations = list(
            Recommandation.objects.exclude(statut=Recommandation.Statut.REJETEE)
            .select_related("joueur")
            .order_by("-score_compatibilite")
        )
        evaluations_par_joueur = evaluer_rapports_par_joueur(
            RapportScouting.objects.filter(joueur_id__in=candidats_ids)
            .select_related("scout")
            .order_by("joueur_id", "-date_rapport", "-pk")
        )
        postes_par_joueur = {joueur.pk: joueur.poste for joueur in tous_candidats}
        performances_par_joueur = evaluer_performances_par_joueur(
            Performance.objects.filter(
                joueur_id__in=candidats_ids,
                match__valide_par__isnull=False,
            )
            .select_related("match")
            .order_by("joueur_id", "-match__date_heure", "-match_id"),
            postes_par_joueur,
        )
        postes_a_afficher = [
            (poste, label)
            for poste, label in Joueur.Poste.choices
            if not poste_cible or poste == poste_cible
        ]
        postes_a_afficher.sort(
            key=lambda item: (
                profondeur[item[0]]["disponibles"],
                POSTES.index(item[0]),
            )
        )
        groupes_candidats = []
        for poste, label in postes_a_afficher:
            candidats_poste = recommander_joueurs(
                equipe,
                poste,
                tous_candidats,
                recommandations,
                limite=3,
                evaluations_par_joueur=evaluations_par_joueur,
                performances_par_joueur=performances_par_joueur,
            )
            nombre_poste = sum(
                1 for joueur in tous_candidats
                if joueur.equipe_id != equipe.pk and joueur.poste == poste
            )
            disponibles = profondeur[poste]["disponibles"]
            if disponibles == 0:
                raison_besoin = "Aucun joueur disponible à ce poste"
            elif disponibles == 1:
                raison_besoin = "Un seul joueur disponible à ce poste"
            else:
                raison_besoin = f"{disponibles} joueurs disponibles à ce poste"
            groupes_candidats.append({
                "code": poste,
                "label": label,
                "effectif": profondeur[poste]["effectif"],
                "disponibles": disponibles,
                "raison_besoin": raison_besoin,
                "nombre_candidats": nombre_poste,
                "candidats": candidats_poste,
            })

    return render(
        request,
        "scoutApp/recrutement.html",
        {
            "equipes": equipes,
            "equipe": equipe,
            "poste_cible": poste_cible,
            "postes": Joueur.Poste.choices,
            "besoins_postes": besoins_postes,
            "effectif_total": effectif_total,
            "disponibles_total": disponibles_total,
            "nombre_candidats": nombre_candidats,
            "nombre_affiches": sum(
                len(groupe["candidats"]) for groupe in groupes_candidats
            ) if equipe else 0,
            "groupes_candidats": groupes_candidats if equipe else [],
            "comparables": ids_comparables(),
            "statuts_suivi": statuts_suivi(),
            "peut_gerer": peut_gerer_scouting(request.user),
            "joueurs_demo": joueurs_demo(),
        },
    )


@acces_requis(peut_voir_recrutement, "Le recrutement est réservé aux scouts, aux entraîneurs et à la direction.")
def similaires(request):
    """Joueurs similaires : profils les plus proches d'un joueur choisi (scoutApp/similarite.py)."""
    joueurs = list(
        Joueur.objects.filter(is_active=True).select_related("equipe").order_by("equipe__nom", "nom", "prenom")
    )
    cible = None
    joueur_id = request.GET.get("joueur", "").strip()
    if joueur_id:
        if not joueur_id.isdecimal():
            raise Http404
        cible = next((joueur for joueur in joueurs if joueur.pk == int(joueur_id)), None)
        if cible is None:
            raise Http404
    # On ne propose que les joueurs comparables ; un lien direct vers un autre joueur explique pourquoi c'est impossible
    comparables = ids_comparables()
    proposes = [joueur for joueur in joueurs if joueur.pk in comparables]
    return render(request, "scoutApp/similaires.html", {
        "joueurs": proposes,
        "nombre_exclus": len(joueurs) - len(proposes),
        "joueurs_demo": joueurs_demo(),
        "apparitions_min": APPARITIONS_MIN,
        "minutes_min": MINUTES_MIN,
        "cible": cible,
        "analyse": trouver_similaires(cible) if cible else None,
        "peut_gerer": peut_gerer_scouting(request.user),
        "statuts_suivi": statuts_suivi(),
    })


@acces_requis(peut_voir_recrutement, "Le recrutement est réservé aux scouts, aux entraîneurs et à la direction.")
def assistant(request):
    """Page de l'assistant : chercher des joueurs avec une phrase (scoutApp/recherche_ia.py)."""
    return render(request, "scoutApp/assistant.html", {"longueur_message": LONGUEUR_MESSAGE})


@acces_requis(peut_voir_recrutement, "Le recrutement est réservé aux scouts, aux entraîneurs et à la direction.")
@require_POST
def assistant_question(request):
    """Une question de la page de l'assistant. N'enregistre rien."""
    message = request.POST.get("message", "").strip()
    if not message or len(message) > LONGUEUR_MESSAGE:
        return JsonResponse({"erreur": f"Écrivez une demande de {LONGUEUR_MESSAGE} caractères maximum."}, status=400)
    try:
        precedents = json.loads(request.POST.get("filtres") or "{}")
    except (ValueError, RecursionError):
        precedents = {}
    reponse = repondre(message, precedents)
    html = render_to_string("scoutApp/_assistant_reponse.html", {
        "r": reponse, "joueurs_demo": joueurs_demo(), "peut_gerer": peut_gerer_scouting(request.user),
        "statuts_suivi": statuts_suivi(),
    }, request=request)
    return JsonResponse({
        "html": html, "filtres": reponse["filtres"], "compris": reponse["compris"],
        "total": reponse["total"], "source": reponse["source"],
    })


def statuts_suivi():
    """{id du joueur (texte, pour get_item): libellé du statut}, pour les boutons « Suivre » (_suivre.html)."""
    return {str(suivi.joueur_id): suivi.get_statut_display() for suivi in SuiviJoueur.objects.only("joueur_id", "statut")}


def _page_suivi(request, form, status=200):
    suivis = list(SuiviJoueur.objects.select_related("joueur__equipe", "auteur"))
    return render(request, "scoutApp/suivi.html", {
        "form": form,
        "statuts": SuiviJoueur.Statut.choices,
        "colonnes": [
            {"code": code, "label": label, "suivis": [s for s in suivis if s.statut == code]}
            for code, label in SuiviJoueur.Statut.choices
        ],
        "peut_gerer": peut_gerer_scouting(request.user),
    }, status=status)


@acces_requis(peut_voir_recrutement, "Le recrutement est réservé aux scouts, aux entraîneurs et à la direction.")
def suivi(request):
    """US 6.8 : joueurs ciblés, une colonne par statut. ?joueur=ID prépare le formulaire."""
    instance = None
    joueur_id = request.GET.get("joueur", "").strip()
    if joueur_id:
        if not joueur_id.isdecimal():
            raise Http404
        joueur = get_object_or_404(Joueur, pk=joueur_id)
        instance = SuiviJoueur.objects.filter(joueur=joueur).first() or SuiviJoueur(joueur=joueur)
    return _page_suivi(request, SuiviForm(instance=instance))


@acces_requis(peut_gerer_scouting, "Seuls les scouts et l'administrateur peuvent modifier le scouting.")
@require_POST
def suivi_enregistrer(request):
    """Ajoute un joueur au suivi, ou change son statut et sa note s'il y est déjà."""
    joueur_id = request.POST.get("joueur", "")
    instance = SuiviJoueur.objects.filter(joueur_id=joueur_id).first() if joueur_id.isdecimal() else None
    form = SuiviForm(request.POST, instance=instance)
    if not form.is_valid():
        return _page_suivi(request, form, status=400)
    form.instance.auteur = request.user
    enregistre = form.save()
    messages.success(request, f"{enregistre.joueur} : {enregistre.get_statut_display()}.")
    return redirect(f"{reverse('scoutApp:suivi')}#suivi-{enregistre.joueur_id}")


@acces_requis(peut_gerer_scouting, "Seuls les scouts et l'administrateur peuvent modifier le scouting.")
@require_POST
def suivi_retirer(request, pk):
    """Retire le joueur du suivi. Sa fiche et ses rapports sont conservés."""
    retire = get_object_or_404(SuiviJoueur.objects.select_related("joueur"), pk=pk)
    retire.delete()
    messages.success(request, f"{retire.joueur} n'est plus suivi.")
    return redirect("scoutApp:suivi")


class ScoutDetailView(LectureScoutingMixin, DetailView):
    model = Scout
    template_name = "scoutApp/scout_detail.html"


class ScoutCreateView(GestionScoutingMixin, CreateView):
    model = Scout
    form_class = ScoutForm
    template_name = "scoutApp/scout_form.html"
    success_url = reverse_lazy("scoutApp:scout-list")


class ScoutUpdateView(GestionScoutingMixin, UpdateView):
    model = Scout
    form_class = ScoutForm
    template_name = "scoutApp/scout_form.html"
    success_url = reverse_lazy("scoutApp:scout-list")


class ScoutDeleteView(GestionScoutingMixin, DeleteView):
    model = Scout
    template_name = "scoutApp/scout_confirm_delete.html"
    success_url = reverse_lazy("scoutApp:scout-list")


class RapportScoutingListView(LectureScoutingMixin, ListView):
    model = RapportScouting
    template_name = "scoutApp/rapport_list.html"
    context_object_name = "rapports"


class RapportScoutingDetailView(LectureScoutingMixin, DetailView):
    model = RapportScouting
    template_name = "scoutApp/rapport_detail.html"


class RapportScoutingCreateView(GestionScoutingMixin, CreateView):
    model = RapportScouting
    form_class = RapportScoutingForm
    template_name = "scoutApp/rapport_form.html"
    success_url = reverse_lazy("scoutApp:rapport-list")

    def get_initial(self):
        initial = super().get_initial()
        joueur_id = self.request.GET.get("joueur", "").strip()
        if joueur_id.isdecimal():
            joueur = Joueur.objects.filter(pk=int(joueur_id), is_active=True).first()
            if joueur:
                initial["joueur"] = joueur
        return initial


@acces_requis(peut_gerer_scouting, "Seuls les scouts et l'administrateur peuvent modifier le scouting.")
@require_POST
def brouillon_ia(request):
    """Brouillon du champ « Observations » (scoutApp/redaction_ia.py). N'enregistre rien."""
    form = BrouillonIAForm(request.POST)
    if not form.is_valid():
        champ, erreurs = next(iter(form.errors.items()))
        return JsonResponse({"erreur": f"{form.fields[champ].label or champ.replace('_', ' ').capitalize()} : {erreurs[0]}"}, status=400)
    donnees = form.cleaned_data
    texte, source, erreur = rediger(
        donnees["joueur"], {champ: donnees[champ] for champ in NOTES}, donnees["remarques"],
    )
    return JsonResponse({"texte": texte, "source": source, "erreur": erreur})


class RapportScoutingUpdateView(GestionScoutingMixin, UpdateView):
    model = RapportScouting
    form_class = RapportScoutingForm
    template_name = "scoutApp/rapport_form.html"
    success_url = reverse_lazy("scoutApp:rapport-list")


class RapportScoutingDeleteView(GestionScoutingMixin, DeleteView):
    model = RapportScouting
    template_name = "scoutApp/rapport_confirm_delete.html"
    success_url = reverse_lazy("scoutApp:rapport-list")


class RecommandationListView(LectureScoutingMixin, ListView):
    model = Recommandation
    template_name = "scoutApp/recommandation_list.html"
    context_object_name = "recommandations"


class RecommandationDetailView(LectureScoutingMixin, DetailView):
    model = Recommandation
    template_name = "scoutApp/recommandation_detail.html"


class RecommandationCreateView(GestionScoutingMixin, CreateView):
    model = Recommandation
    form_class = RecommandationForm
    template_name = "scoutApp/recommandation_form.html"
    success_url = reverse_lazy("scoutApp:recommandation-list")


class RecommandationUpdateView(GestionScoutingMixin, UpdateView):
    model = Recommandation
    form_class = RecommandationForm
    template_name = "scoutApp/recommandation_form.html"
    success_url = reverse_lazy("scoutApp:recommandation-list")


class RecommandationDeleteView(GestionScoutingMixin, DeleteView):
    model = Recommandation
    template_name = "scoutApp/recommandation_confirm_delete.html"
    success_url = reverse_lazy("scoutApp:recommandation-list")
