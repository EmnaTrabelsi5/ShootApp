import re
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from equipeApp.models import Equipe

from utilisateurApp.roles import (   # droits d'accès centralisés : chacun voit les joueurs de son équipe
    equipes_assignables, est_direction, joueurs_gerables, joueurs_visibles, peut_gerer_joueurs,
)

from .forms import JoueurForm
from .ia import analyse_effectif, fiche_ia
from .models import Joueur

def gestion_joueurs(vue):
    """Ajouter / modifier / supprimer : réservé au président, à l'entraîneur et à l'admin."""
    @login_required
    @wraps(vue)
    def verifie(request, *args, **kwargs):
        if not peut_gerer_joueurs(request.user):
            messages.error(request, "Ton rôle te permet de consulter l'effectif, pas de le modifier.")
            return redirect("joueurs:liste")
        return vue(request, *args, **kwargs)
    return verifie


# Ordre d'affichage des lignes du vestiaire (gardien -> attaque)
GROUPES = [
    (Joueur.Poste.GARDIEN, "Gardiens", "gardien"),
    (Joueur.Poste.DEFENSEUR, "Défenseurs", "defense"),
    (Joueur.Poste.MILIEU, "Milieux", "milieu"),
    (Joueur.Poste.ATTAQUANT, "Attaquants", "attaque"),
]


def _stats(joueurs):
    """Indicateurs du haut de page, calculés sur tout l'effectif."""
    total = len(joueurs)
    dispo = sum(1 for j in joueurs if j.statut == Joueur.Statut.DISPONIBLE)
    blesses = sum(1 for j in joueurs if j.statut == Joueur.Statut.BLESSE)
    dispenses = sum(1 for j in joueurs if j.statut == Joueur.Statut.DISPENSE)
    ages = [j.age for j in joueurs if j.age is not None]
    return {
        "total": total,
        "dispo": dispo,
        "blesses": blesses,
        "dispenses": dispenses,
        "taux_dispo": round(dispo * 100 / total, 1) if total else 0,
        "age_moyen": round(sum(ages) / len(ages), 1) if ages else None,
        "par_poste": {code: sum(1 for j in joueurs if j.poste == code) for code, _, _ in GROUPES},
    }


def _kg(poids):
    """80.00 -> "80", 72.50 -> "72.5" (sans notation scientifique)."""
    if poids is None:
        return ""
    txt = f"{poids:f}"
    return txt.rstrip("0").rstrip(".") if "." in txt else txt


def _fiche(j):
    """Données d'un joueur pour pré-remplir le panneau de modification (JS)."""
    return {
        "id": j.pk,
        "prenom": j.prenom,
        "nom": j.nom,
        "email": j.email,
        "telephone": j.telephone,
        "date_naissance": j.date_naissance.isoformat() if j.date_naissance else "",
        "nationalite": j.nationalite,
        "poste": j.poste,
        "statut": j.statut,
        "numero_maillot": j.numero_maillot or "",
        "pied_fort": j.pied_fort,
        "taille_cm": j.taille_cm or "",
        "poids_kg": _kg(j.poids_kg),
        "equipe": j.equipe_id or "",
        "equipe_nom": str(j.equipe) if j.equipe_id else "",
        "age": j.age,
        "initiales": j.initiales,
        "poste_label": j.get_poste_display(),
        "statut_label": j.get_statut_display(),
        "pied_label": j.get_pied_fort_display() if j.pied_fort else "",
        "photo": j.photo.url if j.photo else "",
        "modifier": reverse("joueurs:modifier", args=[j.pk]),
        "supprimer": reverse("joueurs:supprimer", args=[j.pk]),
        "ia": reverse("joueurs:fiche_ia", args=[j.pk]),
    }


def _correspond(j, q, poste, statut, equipe=""):
    if poste and j.poste != poste:
        return False
    if statut and j.statut != statut:
        return False
    if equipe and str(j.equipe_id or "aucune") != equipe:
        return False
    if q:
        texte = f"{j.prenom} {j.nom} {j.nationalite} {j.numero_maillot or ''}".lower()
        return q.lower() in texte
    return True


# Tri de la liste « Effectif » (même clés que static/js/effectif.js) ; les valeurs vides vont à la fin
def _vide_en_dernier(v):
    return (v is None or v == "", v if v is not None else 0)


TRIS = {
    "nom": lambda j: (j.nom.lower(), j.prenom.lower()),
    "numero": lambda j: _vide_en_dernier(j.numero_maillot),
    "age": lambda j: _vide_en_dernier(j.age),
    "taille": lambda j: _vide_en_dernier(j.taille_cm),
    "poids": lambda j: _vide_en_dernier(float(j.poids_kg) if j.poids_kg is not None else None),
    "poste": lambda j: ([c for c, _, _ in GROUPES].index(j.poste) if j.poste in Joueur.Poste.values else 9, j.nom.lower()),
    "equipe": lambda j: (j.equipe is None, str(j.equipe or "").lower(), j.nom.lower()),
    "statut": lambda j: (j.statut, j.nom.lower()),
    "pied": lambda j: (not j.pied_fort, j.pied_fort or ""),
    "nationalite": lambda j: (not j.nationalite, (j.nationalite or "").lower()),
}
TRI_LIBELLES = {
    "nom": "Nom", "numero": "Numéro", "age": "Âge", "taille": "Taille", "poids": "Poids",
    "poste": "Poste", "equipe": "Équipe",
}


def _limiter_equipes(form, user):
    """Un entraîneur n'affecte un joueur qu'à sa propre équipe (la direction : à toutes)."""
    form.fields["equipe"].queryset = equipes_assignables(user)
    if not est_direction(user):
        form.fields["equipe"].empty_label = None
        form.fields["equipe"].required = True
    return form


def _equipes_filtre(user, joueurs):
    if est_direction(user):
        return Equipe.objects.order_by("nom")
    return Equipe.objects.filter(pk__in={j.equipe_id for j in joueurs if j.equipe_id}).order_by("nom")


def _render_vestiaire(request, form=None, joueur_edit=None, joueur_suppr=None, status=200):
    """Page Vestiaire : tous les joueurs (visibles par l'utilisateur) sont rendus, les filtres sont
    appliqués côté navigateur (animations) ; sans JavaScript, l'attribut hidden filtre."""
    ordre = {code: i for i, (code, _, _) in enumerate(GROUPES)}
    tous = sorted(
        joueurs_visibles(request.user, Joueur.objects.select_related("equipe")),
        key=lambda j: (ordre.get(j.poste, 9), j.numero_maillot or 100, j.nom),
    )

    q = request.GET.get("q", "").strip()
    poste = request.GET.get("poste", "")
    poste = poste if poste in Joueur.Poste.values else ""
    statut = request.GET.get("statut", "")
    statut = statut if statut in Joueur.Statut.values else ""
    equipe = request.GET.get("equipe", "")
    for j in tous:
        j.visible = _correspond(j, q, poste, statut, equipe)

    stats = _stats(tous)
    css = {code: c for code, _, c in GROUPES}
    repartition = [
        (code, titre, css[code], stats["par_poste"][code],
         round(stats["par_poste"][code] * 100 / stats["total"], 1) if stats["total"] else 0)
        for code, titre, _ in GROUPES
    ]

    if form is None:
        initial = {"statut": Joueur.Statut.DISPONIBLE, "poste": Joueur.Poste.MILIEU}
        if request.GET.get("nouveau_poste") in Joueur.Poste.values:
            initial["poste"] = request.GET["nouveau_poste"]
        form = JoueurForm(initial=initial)
        form_ouvert = request.GET.get("nouveau") == "1"
    else:
        form_ouvert = True
    _limiter_equipes(form, request.user)

    # Numéros déjà pris, par équipe ("" = joueurs sans équipe) : contrôle en direct côté navigateur
    numeros_pris = {}
    for j in tous:
        if j.numero_maillot:
            numeros_pris.setdefault(str(j.equipe_id or ""), []).append([j.numero_maillot, j.pk, f"{j.prenom} {j.nom}"])

    # Liste « Effectif » : triée côté serveur aussi (affichage sans JavaScript)
    tri = request.GET.get("tri", "")
    cle_tri = tri.lstrip("-")
    effectif = list(tous)
    if cle_tri in TRIS:
        effectif.sort(key=TRIS[cle_tri], reverse=tri.startswith("-"))
    else:
        tri = ""

    context = {
        "numeros_pris": numeros_pris,
        "effectif": effectif,
        "equipes": _equipes_filtre(request.user, tous),
        "equipe_active": equipe,
        "tri_actif": tri,
        "tris": [(k, v) for k, v in TRI_LIBELLES.items()],
        "joueurs": tous,
        "fiches": {str(j.pk): _fiche(j) for j in tous},
        "nb_visibles": sum(1 for j in tous if j.visible),
        "stats": stats,
        "repartition": repartition,
        "q": q,
        "poste_actif": poste,
        "statut_actif": statut,
        "statuts": [
            ("DISPONIBLE", "Disponibles", "disponible", stats["dispo"]),
            ("DISPENSE", "Dispensés", "dispense", stats["dispenses"]),
            ("BLESSE", "Blessés", "blesse", stats["blesses"]),
        ],
        "form": form,
        "form_ouvert": form_ouvert,
        "joueur_edit": joueur_edit,
        "form_action": (
            reverse("joueurs:modifier", args=[joueur_edit.pk]) if joueur_edit else reverse("joueurs:ajouter")
        ),
        "joueur_suppr": joueur_suppr,
        "postes_css": css,
        "peut_modifier": peut_gerer_joueurs(request.user),
        # Porte-maillots : un groupe par poste, dans l'ordre gardien -> attaque
        "rail": [
            (code, titre, css[code], [j for j in tous if j.poste == code])
            for code, titre, _ in GROUPES
        ],
    }
    return render(request, "joueurApp/vestiaire.html", context, status=status)


@login_required
def liste_joueurs(request):
    return _render_vestiaire(request)


@login_required
def casiers(request):
    """Les casiers : une porte par joueur, rangés du gardien à l'attaque."""
    ordre = {code: i for i, (code, _, _) in enumerate(GROUPES)}
    tous = sorted(
        joueurs_visibles(request.user, Joueur.objects.select_related("equipe")),
        key=lambda j: (ordre.get(j.poste, 9), j.numero_maillot or 100, j.nom),
    )
    css = {code: c for code, _, c in GROUPES}
    return render(request, "joueurApp/casiers.html", {
        "joueurs": tous,
        "fiches": {str(j.pk): _fiche(j) for j in tous},
        "groupes": [(code, titre, css[code], [j for j in tous if j.poste == code]) for code, titre, _ in GROUPES],
        "peut_modifier": peut_gerer_joueurs(request.user),
        "retour_label": "Retour aux casiers",
    })


@gestion_joueurs
@require_http_methods(["GET", "POST"])
def ajouter_joueur(request):
    if request.method == "GET":
        # Sans JavaScript : la page s'ouvre avec la popup d'ajout
        return _render_vestiaire(request, form=JoueurForm(initial={"statut": Joueur.Statut.DISPONIBLE}))
    form = _limiter_equipes(JoueurForm(request.POST, request.FILES), request.user)
    if form.is_valid():
        joueur = form.save()
        messages.success(request, f"{joueur} a rejoint le vestiaire.")
        return redirect(f"{reverse('joueurs:liste')}#joueur-{joueur.pk}")
    return _render_vestiaire(request, form=form, status=400)


@gestion_joueurs
@require_http_methods(["GET", "POST"])
def modifier_joueur(request, pk):
    joueur = get_object_or_404(joueurs_gerables(request.user), pk=pk)
    if request.method == "POST":
        form = _limiter_equipes(JoueurForm(request.POST, request.FILES, instance=joueur), request.user)
        if form.is_valid():
            joueur = form.save()
            messages.success(request, f"Fiche de {joueur} mise à jour.")
            return redirect(f"{reverse('joueurs:liste')}#joueur-{joueur.pk}")
        return _render_vestiaire(request, form=form, joueur_edit=joueur, status=400)
    return _render_vestiaire(request, form=JoueurForm(instance=joueur), joueur_edit=joueur)


# ?q=...&poste=... : uniquement des caractères de query string, jamais une autre adresse
RETOUR_VALIDE = re.compile(r"(\?[\w%+.=&-]*)?")


@gestion_joueurs
@require_POST
def supprimer_selection(request):
    """Suppression de plusieurs joueurs (cases à cocher de la liste « Effectif »).
    Les identifiants inconnus ou invalides sont ignorés ; tout se fait dans une transaction."""
    ids = {int(v) for v in request.POST.getlist("ids") if v.strip().isdigit()}
    with transaction.atomic():
        joueurs = list(joueurs_gerables(request.user, Joueur.objects.select_for_update()).filter(pk__in=ids))
        for j in joueurs:
            j.delete()
    n = len(joueurs)
    if n:
        messages.success(request, f"{n} joueur{'s' if n > 1 else ''} supprimé{'s' if n > 1 else ''}.")
    else:
        messages.error(request, "Aucun joueur supprimé : la sélection était vide ou déjà retirée.")
    # Retour à la liste avec les mêmes filtres (seulement une query string, jamais une autre adresse)
    retour = request.POST.get("retour", "")
    if not RETOUR_VALIDE.fullmatch(retour):
        retour = ""
    return redirect(f"{reverse('joueurs:liste')}{retour}#effectif")


@gestion_joueurs
@require_http_methods(["GET", "POST"])
def supprimer_joueur(request, pk):
    joueur = get_object_or_404(joueurs_gerables(request.user), pk=pk)
    if request.method == "POST":
        nom = str(joueur)
        joueur.delete()
        messages.success(request, f"{nom} a été retiré de l'effectif.")
        return redirect("joueurs:liste")
    # Sans JavaScript : la page s'ouvre avec la confirmation
    return _render_vestiaire(request, joueur_suppr=joueur)


@login_required
@require_GET
def fiche_ia_json(request, pk):
    """Bloc IA de la fiche (forme, fatigue, remplaçants), chargé par static/js/fiche_ia.js.
    Seuls les joueurs que l'utilisateur peut voir sont accessibles."""
    joueur = get_object_or_404(joueurs_visibles(request.user, Joueur.objects.select_related("equipe")), pk=pk)
    return JsonResponse(fiche_ia(joueur))


@login_required
@require_GET
def analyse_ia_json(request):
    """Analyse IA de la forme et de la fatigue de tous les joueurs visibles."""
    return JsonResponse(analyse_effectif(joueurs_visibles(request.user, Joueur.objects.select_related("equipe"))))
