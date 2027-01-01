import json

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods

from competitionApp.adversaire import SUSPENDU, absences, derniers_matchs, famille_jouee, postes_occupes, suspendus
from competitionApp.models import Match
from equipeApp.models import Equipe
from joueurApp.models import Joueur
from utilisateurApp.permissions import lecture_entraineurs_required
from utilisateurApp.roles import peut_gerer_entraineurs

from .formations import FORMATIONS, get_formation_slots
from .models import Composition, CompositionSlot, Entraineur


def _retour_et_fil(request, compo):
    """D'où vient-on ? (adresse, texte du bouton) et le fil d'Ariane de l'éditeur.
    « ?retour=… » (envoyé par la page « Préparer le match ») est accepté seulement s'il mène à ce site."""
    retour = request.GET.get("retour", "")
    fil = []
    if compo and compo.match_id:
        m = compo.match
        fil = [("Matchs", reverse("competitionApp:match_list")),
               (f"{m.equipe_domicile.nom} – {m.equipe_exterieur.nom}", m.get_absolute_url())]
    if retour and retour.startswith("/") and url_has_allowed_host_and_scheme(
            retour, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        if compo and compo.match_id and "preparer" in retour:
            fil.append(("Préparer le match", retour))
            return retour, "Retour à la préparation", fil
        return retour, "Retour", fil
    if compo and compo.match_id:
        return compo.match.get_absolute_url(), "Retour au match", fil
    return reverse("entraineur:composition_liste"), "Mes compositions", fil


def _coach_et_direction(user):
    coach = Entraineur.objects.select_related("equipe").filter(pk=user.pk).first()
    return coach, peut_gerer_entraineurs(user)


def _a_acces_composition(user, compo):
    coach, est_direction = _coach_et_direction(user)
    if est_direction:
        return True
    if not coach or not coach.equipe_id:
        return False
    return compo.equipe_id == coach.equipe_id


def _entier(valeur):
    """Nombre entier positif, ou None si la valeur reçue n'en est pas un."""
    try:
        nombre = int(valeur)
    except (TypeError, ValueError, OverflowError):
        return None
    return nombre if 0 < nombre < 2**63 else None


def _matchs_de(equipe):
    """Tous les matchs de l'équipe, à domicile ou à l'extérieur."""
    return Match.objects.select_related("equipe_domicile", "equipe_exterieur").filter(
        Q(equipe_domicile=equipe) | Q(equipe_exterieur=equipe))


def _deja_validee(equipe, match, sauf=None):
    """L'autre composition déjà validée par cette équipe pour ce match (ou None)."""
    if match is None:
        return None
    return Composition.objects.filter(
        equipe=equipe, match=match, statut=Composition.Statut.VALIDEE, deleted_at__isnull=True,
    ).exclude(pk=sauf).first()


@lecture_entraineurs_required
def composition_liste(request):
    """Liste filtrable, triable et paginée des compositions (hors corbeille)."""
    coach, est_direction = _coach_et_direction(request.user)

    qs = (
        Composition.objects.filter(deleted_at__isnull=True)
        .select_related("equipe", "match", "match__equipe_domicile", "match__equipe_exterieur", "cree_par")
        .prefetch_related("slots__joueur")
    )

    if est_direction:
        equipes = Equipe.objects.all().order_by("nom")
        equipe_id = request.GET.get("equipe") or ""
        if equipe_id.isdigit():
            qs = qs.filter(equipe_id=int(equipe_id))
    elif coach and coach.equipe_id:
        equipes = Equipe.objects.filter(pk=coach.equipe_id)
        equipe_id = str(coach.equipe_id)
        qs = qs.filter(equipe_id=coach.equipe_id)
    else:
        equipes = Equipe.objects.none()
        equipe_id = ""
        qs = qs.none()

    statut = request.GET.get("statut") or ""
    if statut in dict(Composition.Statut.choices):
        qs = qs.filter(statut=statut)

    dispositif = request.GET.get("dispositif") or ""
    if dispositif in dict(Composition.Dispositif.choices):
        qs = qs.filter(dispositif=dispositif)

    match_id = request.GET.get("match") or ""
    if match_id.isdigit():
        qs = qs.filter(match_id=int(match_id))

    q = (request.GET.get("q") or "").strip()
    if q:
        qs = qs.filter(nom__icontains=q)

    date_debut = request.GET.get("date_debut") or ""
    if date_debut:
        qs = qs.filter(created_at__date__gte=date_debut)

    date_fin = request.GET.get("date_fin") or ""
    if date_fin:
        qs = qs.filter(created_at__date__lte=date_fin)

    tri = request.GET.get("tri") or "recentes"
    if tri == "nom":
        qs = qs.order_by("nom", "-updated_at")
    elif tri == "statut":
        qs = qs.order_by("statut", "-updated_at")
    else:
        qs = qs.order_by("-updated_at")

    paginator = Paginator(qs, 9)
    page_obj = paginator.get_page(request.GET.get("page"))

    # Préparer les mini-terrains (points) pour chaque carte
    for c in page_obj:
        formation_map = {s["poste_code"]: s for s in get_formation_slots(c.dispositif)}
        slots_all = list(c.slots.all())
        titulaires = [s for s in slots_all if s.est_titulaire]
        banc = [s for s in slots_all if not s.est_titulaire]
        c.nb_titulaires = len(titulaires)
        c.nb_banc = len(banc)
        c.mini_dots = [
            {
                "x": formation_map[s.poste_code]["x"],
                "y": formation_map[s.poste_code]["y"],
                "cap": s.role == CompositionSlot.RoleSpecifique.CAPITAINE,
            }
            for s in titulaires
            if s.poste_code in formation_map
        ]

    matchs = Match.objects.select_related("equipe_domicile", "equipe_exterieur").all()
    if not est_direction and coach and coach.equipe_id:
        matchs = matchs.filter(Q(equipe_domicile_id=coach.equipe_id) | Q(equipe_exterieur_id=coach.equipe_id))
    matchs = matchs[:30]

    params_sans_page = request.GET.copy()
    params_sans_page.pop("page", None)

    return render(request, "entraineurApp/composition_liste.html", {
        "page_obj": page_obj,
        "compositions": page_obj,
        "equipes": equipes,
        "matchs": matchs,
        "statuts": Composition.Statut.choices,
        "dispositifs": Composition.Dispositif.choices,
        "filtres": {
            "equipe": equipe_id,
            "statut": statut,
            "dispositif": dispositif,
            "match": match_id,
            "q": q,
            "date_debut": date_debut,
            "date_fin": date_fin,
            "tri": tri,
        },
        "querystring": params_sans_page.urlencode(),
        "est_direction": est_direction,
    })


@lecture_entraineurs_required
def composition_editer(request, pk=None):
    """Éditeur tactique (terrain + banc + rôles + autosave + export)."""
    coach, est_direction = _coach_et_direction(request.user)

    compo = None
    if pk is not None:
        compo = get_object_or_404(Composition, pk=pk, deleted_at__isnull=True)
        if not _a_acces_composition(request.user, compo):
            return HttpResponseForbidden("Accès refusé : cette composition appartient à une autre équipe.")

    if est_direction:
        equipes = Equipe.objects.all().order_by("nom")
    elif coach and coach.equipe_id:
        equipes = Equipe.objects.filter(pk=coach.equipe_id)
    else:
        equipes = Equipe.objects.none()

    if compo and compo.equipe:
        equipe_active = compo.equipe
    elif coach and coach.equipe:
        equipe_active = coach.equipe
    else:
        # Nouvelle composition : la direction choisit l'équipe (?equipe=...), sinon la première
        equipe_active = equipes.filter(pk=_entier(request.GET.get("equipe"))).first() or equipes.first()

    if not est_direction and not equipe_active:
        messages.error(request, "Aucune équipe affectée à votre profil pour créer une composition.")
        return redirect("entraineur:composition_liste")

    # Seulement les joueurs de l'équipe : si elle n'en a aucun, la liste est vide
    joueurs_qs = Joueur.objects.filter(equipe=equipe_active).order_by("numero_maillot", "nom")

    # Seulement les matchs à jouer de l'équipe (et le match déjà lié, même s'il est passé depuis)
    matchs_qs = _matchs_de(equipe_active).filter(
        Q(statut=Match.Statut.PROGRAMME) | Q(pk=compo.match_id if compo else None)).order_by("date_heure")
    prochain = matchs_qs.filter(statut=Match.Statut.PROGRAMME).first()
    absents = absences(equipe_active)
    expulses = suspendus(equipe_active, prochain) if prochain else set()
    # Poste vraiment joué aux derniers matchs s'il est connu (StatsBomb), sinon celui de la fiche
    postes = postes_occupes(derniers_matchs(equipe_active, prochain)) if prochain else {}
    joueurs = []
    for j in joueurs_qs:
        j.poste = famille_jouee(j, postes)[0] or "MIL"          # pour l'affichage : rien n'est enregistré
        joueurs.append(j)

    joueurs_data = [
        {
            "id": j.pk,
            "nom": f"{j.prenom} {j.nom}",
            "court": (j.nom or j.prenom or "JOU").upper()[:11],
            "numero": j.numero_maillot or "-",
            "poste": j.poste,
            "poste_label": j.get_poste_display(),
            "photo": j.photo.url if getattr(j, "photo", None) else "",
            "initiales": f"{(j.prenom or '')[:1]}{(j.nom or '')[:1]}".upper() or "J",
            "absence": absents.get(j.pk, ""),
            "suspension": SUSPENDU if j.pk in expulses else "",     # compte seulement si un match est choisi
        }
        for j in joueurs
    ]

    slots_init = []
    if compo:
        for s in compo.slots.select_related("joueur").all():
            slots_init.append({
                "poste_code": s.poste_code,
                "joueur_id": s.joueur_id,
                "est_titulaire": s.est_titulaire,
                "ordre_banc": s.ordre_banc,
                "role": s.role or "",
            })

    match_info = None
    if compo and compo.match:
        m = compo.match
        adv = m.equipe_exterieur.nom if equipe_active and m.equipe_domicile_id == equipe_active.pk else m.equipe_domicile.nom
        match_info = {
            "adversaire": adv,
            "date": timezone.localtime(m.date_heure).strftime("%d/%m/%Y %H:%M"),
            "competition": m.competition.nom if m.competition else "",
        }

    url_retour, libelle_retour, fil = _retour_et_fil(request, compo)
    return render(request, "entraineurApp/composition_editer.html", {
        "compo": compo,
        "url_retour": url_retour,
        "libelle_retour": libelle_retour,
        "fil_ariane": fil,
        "dispositifs": Composition.Dispositif.choices,
        "formations_json": json.dumps(FORMATIONS),
        "roles_json": json.dumps([
            {"code": code, "label": label}
            for code, label in CompositionSlot.RoleSpecifique.choices
        ]),
        "equipes": equipes,
        "equipe_active": equipe_active,
        "matchs": matchs_qs,
        "match_info_json": json.dumps(match_info),
        "joueurs_json": json.dumps(joueurs_data),
        "slots_init_json": json.dumps(slots_init),
        "est_direction": est_direction,
    })


@lecture_entraineurs_required
@require_http_methods(["POST"])
def composition_sauvegarder_json(request, pk=None):
    """Endpoint unique JSON de sauvegarde (Brouillon ou Validée) dans transaction.atomic()."""
    try:
        data = json.loads(request.body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "errors": ["Payload JSON invalide."]}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({"ok": False, "errors": ["Payload JSON invalide."]}, status=400)

    coach, est_direction = _coach_et_direction(request.user)
    compo_id = pk or data.get("id")
    compo = None
    if compo_id:
        compo = Composition.objects.filter(pk=_entier(compo_id), deleted_at__isnull=True).first()
        if compo is None:
            return JsonResponse({"ok": False, "errors": ["Composition introuvable."]}, status=404)
        if not _a_acces_composition(request.user, compo):
            return JsonResponse({"ok": False, "errors": ["Accès refusé pour cette équipe."]}, status=403)

    if est_direction:
        equipe_id = data.get("equipe_id")
        equipe_obj = Equipe.objects.filter(pk=_entier(equipe_id)).first() if equipe_id else (compo.equipe if compo else Equipe.objects.first())
    else:
        equipe_obj = coach.equipe if coach else None

    if not equipe_obj:
        return JsonResponse({"ok": False, "errors": ["Aucune équipe valide associée."]}, status=403)

    nom = str(data.get("nom") or "").strip()[:120] or "Feuille de match"
    dispositif = data.get("dispositif") or Composition.Dispositif.D433
    if not isinstance(dispositif, str) or dispositif not in FORMATIONS:
        return JsonResponse({"ok": False, "errors": ["Dispositif tactique inconnu."]}, status=400)

    statut = data.get("statut") or Composition.Statut.BROUILLON
    if statut not in Composition.Statut.values:
        return JsonResponse({"ok": False, "errors": ["Statut invalide."]}, status=400)

    consignes = str(data.get("consignes") or "").strip()

    # Le match doit être un match de l'équipe, et encore à jouer (sauf s'il était déjà lié)
    match_id, match_obj = data.get("match_id"), None
    if match_id:
        match_obj = _matchs_de(equipe_obj).filter(pk=_entier(match_id)).first()
        if match_obj is None:
            return JsonResponse({"ok": False, "errors": [f"Ce match n'est pas un match de {equipe_obj.nom}."]}, status=400)
        deja_lie = compo is not None and compo.match_id == match_obj.pk
        if match_obj.statut != Match.Statut.PROGRAMME and not deja_lie:
            return JsonResponse({"ok": False, "errors": ["Choisissez un match programmé : celui-ci n'est plus à jouer."]}, status=400)

    slots_raw = data.get("slots") or []
    if not isinstance(slots_raw, list) or not all(isinstance(item, dict) for item in slots_raw):
        return JsonResponse({"ok": False, "errors": ["Liste des joueurs invalide."]}, status=400)
    effectif = {j.pk: f"{j.prenom} {j.nom}".strip() for j in Joueur.objects.filter(equipe=equipe_obj)}
    formation_codes = {s["poste_code"] for s in get_formation_slots(dispositif)}
    valid_roles = {c for c, _ in CompositionSlot.RoleSpecifique.choices}

    errors = []
    seen_joueurs = set()
    seen_postes = set()
    cleaned_slots = []
    capitaines = []
    titulaires_count = 0
    banc_count = 0
    has_gb_slot = False

    for item in slots_raw:
        poste_code = str(item.get("poste_code") or "").strip()
        est_titulaire = bool(item.get("est_titulaire", True))
        role = str(item.get("role") or "").strip()
        joueur_id = _entier(item.get("joueur_id"))
        if joueur_id is None:
            continue

        if joueur_id in seen_joueurs:
            errors.append("Un joueur ne peut pas être placé deux fois (titulaire + remplaçant ou doublon).")
            continue
        if joueur_id not in effectif:
            autre = Joueur.objects.filter(pk=joueur_id).first()
            errors.append(f"{autre.prenom} {autre.nom} ne joue pas à {equipe_obj.nom}." if autre
                          else f"Joueur #{joueur_id} introuvable.")
            continue

        if est_titulaire:
            if poste_code not in formation_codes:
                errors.append(f"Poste invalide pour {dispositif} : {poste_code}.")
                continue
            ordre_banc = None
            titulaires_count += 1
            if poste_code == "GB":
                has_gb_slot = True
        else:
            banc_count += 1
            if banc_count > 9:
                errors.append("Le banc ne peut pas dépasser 9 remplaçants.")
                continue
            ordre_banc = _entier(item.get("ordre_banc") or banc_count)
            if ordre_banc is None or ordre_banc > 9:
                errors.append("L'ordre du banc doit être un nombre de 1 à 9.")
                continue
            poste_code = f"BANC_{ordre_banc}"
            if role in (CompositionSlot.RoleSpecifique.CAPITAINE, CompositionSlot.RoleSpecifique.VICE_CAPITAINE):
                errors.append("Le capitaine et le vice-capitaine doivent obligatoirement être titulaires.")
                continue

        # Vérifié ici, une fois le poste final connu : deux remplaçants ne peuvent pas avoir le même ordre
        if poste_code in seen_postes:
            errors.append(f"Le poste {poste_code} est occupé deux fois.")
            continue

        if role not in valid_roles:
            role = ""
        if role == CompositionSlot.RoleSpecifique.CAPITAINE:
            capitaines.append(joueur_id)

        seen_joueurs.add(joueur_id)
        seen_postes.add(poste_code)
        cleaned_slots.append({
            "poste_code": poste_code,
            "joueur_id": joueur_id,
            "est_titulaire": est_titulaire,
            "ordre_banc": ordre_banc,
            "role": role,
        })

    if len(capitaines) > 1:
        errors.append("Il ne peut y avoir qu'un seul capitaine.")

    if statut == Composition.Statut.VALIDEE:
        if titulaires_count != 11:
            errors.append(f"La composition validée doit contenir exactement 11 titulaires (actuellement {titulaires_count}/11).")
        if not has_gb_slot:
            errors.append("Un gardien (poste GB) doit être placé dans le onze titulaire.")
        if len(capitaines) != 1:
            errors.append("Un capitaine doit être désigné parmi les 11 titulaires.")
        autre = _deja_validee(equipe_obj, match_obj, sauf=compo.pk if compo else None)
        if autre:
            errors.append(f"« {autre.nom} » est déjà validée pour ce match : remettez-la d'abord en brouillon.")
        # Match déjà joué : l'état actuel des joueurs ne compte plus
        if match_obj is None or match_obj.statut == Match.Statut.PROGRAMME:
            absents = absences(equipe_obj, match_obj)
            errors += [f"{effectif[s['joueur_id']]} n'est pas disponible : {absents[s['joueur_id']]}."
                       for s in cleaned_slots if s["joueur_id"] in absents]

    if errors:
        return JsonResponse({"ok": False, "errors": list(dict.fromkeys(errors))}, status=400)

    with transaction.atomic():
        if compo is None:
            compo = Composition.objects.create(
                nom=nom,
                equipe=equipe_obj,
                entraineur=coach,
                cree_par=request.user,
                match=match_obj,
                dispositif=dispositif,
                statut=statut,
                consignes=consignes,
                notes_tactiques=consignes,
            )
        else:
            compo.nom = nom
            compo.equipe = equipe_obj
            compo.match = match_obj
            compo.dispositif = dispositif
            compo.statut = statut
            compo.consignes = consignes
            compo.notes_tactiques = consignes
            compo.save()

        compo.slots.all().delete()
        CompositionSlot.objects.bulk_create([
            CompositionSlot(composition=compo, **s)
            for s in cleaned_slots
        ])

    return JsonResponse({
        "ok": True,
        "id": compo.pk,
        "statut": compo.statut,
        "statut_label": compo.get_statut_display(),
        "saved_at": timezone.localtime(compo.updated_at).strftime("%H:%M"),
        "edit_url": reverse("entraineur:composition_editer", kwargs={"pk": compo.pk}),
    })


@lecture_entraineurs_required
@require_http_methods(["POST"])
def composition_dupliquer(request, pk):
    """Duplique une composition existante en brouillon."""
    source = get_object_or_404(Composition, pk=pk, deleted_at__isnull=True)
    if not _a_acces_composition(request.user, source):
        return HttpResponseForbidden("Accès refusé.")

    coach, _ = _coach_et_direction(request.user)
    with transaction.atomic():
        copie = Composition.objects.create(
            nom=f"Copie de {source.nom}"[:120],
            equipe=source.equipe,
            entraineur=coach or source.entraineur,
            cree_par=request.user,
            match=source.match,
            dispositif=source.dispositif,
            statut=Composition.Statut.BROUILLON,
            consignes=source.consignes,
            notes_tactiques=source.consignes,
        )
        CompositionSlot.objects.bulk_create([
            CompositionSlot(
                composition=copie,
                poste_code=s.poste_code,
                joueur_id=s.joueur_id,
                est_titulaire=s.est_titulaire,
                ordre_banc=s.ordre_banc,
                role=s.role,
            )
            for s in source.slots.all()
        ])

    messages.success(request, f"Composition dupliquée : « {copie.nom} ».")
    return redirect("entraineur:composition_editer", pk=copie.pk)


@lecture_entraineurs_required
@require_http_methods(["POST"])
def composition_supprimer(request, pk):
    """Suppression douce (deleted_at) avec support JSON pour toast Annuler."""
    compo = get_object_or_404(Composition, pk=pk, deleted_at__isnull=True)
    if not _a_acces_composition(request.user, compo):
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({"ok": False, "error": "Accès refusé."}, status=403)
        return HttpResponseForbidden("Accès refusé.")

    compo.deleted_at = timezone.now()
    compo.save(update_fields=["deleted_at"])

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({
            "ok": True,
            "nom": compo.nom,
            "restore_url": reverse("entraineur:composition_restaurer", kwargs={"pk": compo.pk}),
        })
    messages.success(request, f"Composition « {compo.nom} » placée dans la corbeille.")
    return redirect("entraineur:composition_liste")


@lecture_entraineurs_required
@require_http_methods(["POST"])
def composition_restaurer(request, pk):
    """Annule une suppression douce (toast Annuler 8 secondes)."""
    compo = get_object_or_404(Composition, pk=pk, deleted_at__isnull=False)
    if not _a_acces_composition(request.user, compo):
        return JsonResponse({"ok": False, "error": "Accès refusé."}, status=403)

    compo.deleted_at = None
    # Une autre composition a été validée entre-temps pour ce match : celle-ci revient en brouillon
    if compo.statut == Composition.Statut.VALIDEE and _deja_validee(compo.equipe, compo.match, sauf=compo.pk):
        compo.statut = Composition.Statut.BROUILLON
    compo.save(update_fields=["deleted_at", "statut"])
    return JsonResponse({"ok": True, "nom": compo.nom})
