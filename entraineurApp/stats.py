"""Calculs métier en lecture seule pour la performance, la visibilité et le rang des entraîneurs."""
from django.db.models import Q
from django.utils import timezone


def adjoints_et_equipe_visibles(coach, queryset=None):
    """
    Retourne le queryset des entraîneurs visibles par un entraîneur connecté :
    - lui-même
    - les entraîneurs affectés à la même équipe (si équipe assignée)
    - les adjoints / spécialistes sans autre équipe (hors entraîneurs principaux d'autres clubs)
    """
    from entraineurApp.models import Entraineur

    qs = queryset if queryset is not None else Entraineur.objects.select_related("equipe").all()
    if coach is None:
        return qs.none()

    # Soi-même, son staff rattaché, et le vivier de profils libres (non rattachés à un autre coach)
    filtre = (
        Q(pk=coach.pk)
        | Q(staff_de_id=coach.pk)
        | (
            Q(equipe__isnull=True)
            & Q(staff_de__isnull=True)
            & ~Q(type=Entraineur.TypeEntraineur.PRINCIPAL)
        )
    )
    if coach.equipe_id:
        filtre |= Q(equipe_id=coach.equipe_id)
    return qs.filter(filtre)


def staff_du_coach(coach):
    """Staff technique rattaché à un entraîneur principal (adjoints et spécialistes)."""
    from entraineurApp.models import Entraineur

    if coach is None:
        return Entraineur.objects.none()
    return Entraineur.objects.select_related("equipe").filter(staff_de_id=coach.pk).order_by("nom", "prenom")


def collegues_du_coach(coach):
    """Les autres membres du staff rattachés au même coach principal (consultation seulement)."""
    from entraineurApp.models import Entraineur

    if coach is None or not coach.staff_de_id:
        return Entraineur.objects.none()
    return staff_du_coach(coach.staff_de).exclude(pk=coach.pk)


def equipe_des_matchs(coach):
    """
    Équipe dont les matchs comptent dans le bilan : celle du coach, sinon celle
    du coach principal dont il fait partie du staff (None pour un profil libre).
    """
    if coach.equipe_id:
        return coach.equipe
    if coach.staff_de_id:
        return coach.staff_de.equipe
    return None


def calculer_performance_entraineur(coach):
    """
    Calcule les indicateurs de performance d'un entraîneur en lecture seule
    à partir de Match (competitionApp), Entrainement (entraineurApp), Seance (training) et Joueur (joueurApp).
    """
    from competitionApp.models import Match
    from entraineurApp.models import Entrainement
    from joueurApp.models import Joueur

    now = timezone.now()
    today = timezone.localdate()
    equipe = coach.equipe
    club = equipe_des_matchs(coach)   # un assistant partage les matchs de son coach principal

    victoires = 0
    nuls = 0
    defaites = 0
    buts_pour = 0
    buts_contre = 0
    forme_recente = []
    matchs_a_venir = []

    if club is not None:
        matchs_termines = list(
            Match.objects.filter(
                Q(equipe_domicile=club) | Q(equipe_exterieur=club),
                statut=Match.Statut.TERMINE,
                score_domicile__isnull=False,
                score_exterieur__isnull=False,
            )
            .select_related("equipe_domicile", "equipe_exterieur", "competition")
            .order_by("-date_heure")
        )
        for match in matchs_termines:
            est_dom = match.equipe_domicile_id == club.pk
            bp = match.score_domicile if est_dom else match.score_exterieur
            bc = match.score_exterieur if est_dom else match.score_domicile
            adversaire = match.equipe_exterieur if est_dom else match.equipe_domicile

            buts_pour += bp
            buts_contre += bc

            if bp > bc:
                victoires += 1
                issue = "V"
            elif bp == bc:
                nuls += 1
                issue = "N"
            else:
                defaites += 1
                issue = "D"

            if len(forme_recente) < 5:
                forme_recente.append({
                    "issue": issue,
                    "adversaire": adversaire.nom,
                    "score": f"{bp}-{bc}",
                    "lieu": "Dom." if est_dom else "Ext.",
                    "date": match.date_heure,
                })

        matchs_a_venir = list(
            Match.objects.filter(
                Q(equipe_domicile=club) | Q(equipe_exterieur=club),
                statut=Match.Statut.PROGRAMME,
                date_heure__gte=now,
            )
            .select_related("equipe_domicile", "equipe_exterieur", "competition")
            .order_by("date_heure")[:5]
        )

    matchs_joues = victoires + nuls + defaites
    taux_victoire = round((victoires / matchs_joues) * 100, 1) if matchs_joues > 0 else 0.0
    taux_nul = round((nuls / matchs_joues) * 100, 1) if matchs_joues > 0 else 0.0
    taux_defaite = round((defaites / matchs_joues) * 100, 1) if matchs_joues > 0 else 0.0
    points = victoires * 3 + nuls
    points_par_match = round(points / matchs_joues, 2) if matchs_joues > 0 else 0.0
    diff_buts = buts_pour - buts_contre
    diff_buts_str = f"+{diff_buts}" if diff_buts > 0 else str(diff_buts)

    seances_coach_planifiees = Entrainement.objects.filter(
        entraineur=coach, statut=Entrainement.Statut.PLANIFIE
    ).count()
    seances_coach_terminees = Entrainement.objects.filter(
        entraineur=coach, statut=Entrainement.Statut.TERMINE
    ).count()
    prochaines_seances_coach = list(
        Entrainement.objects.filter(
            entraineur=coach,
            statut=Entrainement.Statut.PLANIFIE,
            date__gte=today,
        ).order_by("date", "heure_debut")[:5]
    )

    seances_club_planifiees = 0
    prochaines_seances_club = []
    try:
        from training.models import Seance

        seances_club_planifiees = Seance.objects.filter(date__gte=today).count()
        prochaines_seances_club = list(
            Seance.objects.filter(date__gte=today).order_by("date", "heure_debut")[:5]
        )
    except Exception:
        pass

    effectif_total = 0
    joueurs_disponibles = 0
    joueurs_blesses = 0
    joueurs_dispenses = 0
    if equipe is not None:
        qs_j = Joueur.objects.filter(equipe=equipe)
        effectif_total = qs_j.count()
        joueurs_disponibles = qs_j.filter(statut=Joueur.Statut.DISPONIBLE).count()
        joueurs_blesses = qs_j.filter(statut=Joueur.Statut.BLESSE).count()
        joueurs_dispenses = qs_j.filter(statut=Joueur.Statut.DISPENSE).count()

    taux_disponibilite = round((joueurs_disponibles / effectif_total) * 100, 1) if effectif_total > 0 else 0.0

    return {
        "coach": coach,
        "equipe": equipe,
        "club": club,
        "matchs_joues": matchs_joues,
        "victoires": victoires,
        "nuls": nuls,
        "defaites": defaites,
        "taux_victoire": taux_victoire,
        "taux_nul": taux_nul,
        "taux_defaite": taux_defaite,
        "points": points,
        "points_par_match": points_par_match,
        "buts_pour": buts_pour,
        "buts_contre": buts_contre,
        "diff_buts": diff_buts,
        "diff_buts_str": diff_buts_str,
        "forme_recente": forme_recente,
        "matchs_a_venir": matchs_a_venir,
        "seances_coach_planifiees": seances_coach_planifiees,
        "seances_coach_terminees": seances_coach_terminees,
        "seances_club_planifiees": seances_club_planifiees,
        "seances_planifiees_total": seances_coach_planifiees + seances_club_planifiees,
        "prochaines_seances_coach": prochaines_seances_coach,
        "prochaines_seances_club": prochaines_seances_club,
        "effectif_total": effectif_total,
        "joueurs_disponibles": joueurs_disponibles,
        "joueurs_blesses": joueurs_blesses,
        "joueurs_dispenses": joueurs_dispenses,
        "taux_disponibilite": taux_disponibilite,
    }


def calculer_score_et_rang(perf):
    """
    Calcule une note globale sur 100 et un rang lisible adaptés au profil :
    - Avec équipe : 60 % performance en match (taux victoire + PPM) + 40 % séances.
    - Sans équipe (adjoint, gardiens, préparateur) : basé sur l'activité séances.
    """
    equipe = perf.get("equipe")
    matchs_joues = perf.get("matchs_joues", 0)
    taux_victoire = perf.get("taux_victoire", 0.0)
    ppm = perf.get("points_par_match", 0.0)
    nb_seances_coach = perf.get("seances_coach_planifiees", 0) + perf.get("seances_coach_terminees", 0)

    if equipe is not None:
        if matchs_joues == 0 and nb_seances_coach == 0:
            return {
                "score": 0,
                "rang": "Nouveau",
                "rang_css": "is-new",
                "mode": "Équipe",
            }
        ppm_pct = min(100.0, (ppm / 3.0) * 100.0)
        perf_match = (0.7 * taux_victoire) + (0.3 * ppm_pct) if matchs_joues > 0 else 0.0
        activite = min(100.0, nb_seances_coach * 10.0)
        score = int(round(min(100.0, max(0.0, 0.6 * perf_match + 0.4 * activite))))
        mode = "Équipe & Séances"
    else:
        if nb_seances_coach == 0:
            return {
                "score": 0,
                "rang": "Staff · Nouveau",
                "rang_css": "is-new",
                "mode": "Staff",
            }
        score = int(round(min(100.0, nb_seances_coach * 12.5)))
        mode = "Activité Staff"

    if score >= 75:
        rang, rang_css = "Tacticien Élite", "is-elite"
    elif score >= 50:
        rang, rang_css = "Confirmé", "is-confirmed"
    else:
        rang, rang_css = "En progression", "is-progress"

    return {
        "score": score,
        "rang": rang,
        "rang_css": rang_css,
        "mode": mode,
    }


# ---------------------------------------------------------------------------
# US 4.5 — Évolution mensuelle & bilan Domicile / Extérieur
# ---------------------------------------------------------------------------

MOIS_COURTS = ("Jan", "Fév", "Mar", "Avr", "Mai", "Juin", "Juil", "Août", "Sep", "Oct", "Nov", "Déc")

# Géométrie de la courbe SVG (viewBox fixe, rendu responsive via width: 100 %)
SVG_LARGEUR = 640
SVG_HAUTEUR = 240
SVG_MARGE_G = 44
SVG_MARGE_D = 20
SVG_MARGE_H = 18
SVG_MARGE_B = 36


def _bilan_lieu_vide():
    return {"matchs": 0, "victoires": 0, "nuls": 0, "defaites": 0, "buts_pour": 0, "buts_contre": 0}


def _finaliser_bilan_lieu(bilan):
    matchs = bilan["matchs"]
    bilan["taux_victoire"] = round(bilan["victoires"] / matchs * 100, 1) if matchs else 0.0
    bilan["points"] = bilan["victoires"] * 3 + bilan["nuls"]
    diff = bilan["buts_pour"] - bilan["buts_contre"]
    bilan["diff_buts"] = diff
    bilan["diff_buts_str"] = f"+{diff}" if diff > 0 else str(diff)
    return bilan


def _geometrie_courbe(mois):
    """Pré-calcule les coordonnées SVG (score /100 et taux de victoire) pour chaque mois."""
    zone_l = SVG_LARGEUR - SVG_MARGE_G - SVG_MARGE_D
    zone_h = SVG_HAUTEUR - SVG_MARGE_H - SVG_MARGE_B
    bas = SVG_MARGE_H + zone_h
    n = len(mois)

    def x_de(i):
        if n == 1:
            return SVG_MARGE_G + zone_l / 2
        return SVG_MARGE_G + zone_l * i / (n - 1)

    def y_de(valeur):
        return bas - zone_h * max(0.0, min(100.0, float(valeur))) / 100.0

    points_score, points_taux = [], []
    for i, m in enumerate(mois):
        x = round(x_de(i), 1)
        m["x"] = x
        m["y_score"] = round(y_de(m["score"]), 1)
        m["y_taux"] = round(y_de(m["taux_victoire"]), 1)
        m["y_score_txt"] = round(m["y_score"] - 9, 1)
        points_score.append(f"{x},{m['y_score']}")
        points_taux.append(f"{x},{m['y_taux']}")

    grille = [
        {"valeur": v, "y": round(y_de(v), 1), "y_txt": round(y_de(v) + 4, 1)} for v in (0, 25, 50, 75, 100)
    ]
    aire_score = ""
    if n:
        aire_score = (
            f"{mois[0]['x']},{bas} " + " ".join(points_score) + f" {mois[-1]['x']},{bas}"
        )
    return {
        "largeur": SVG_LARGEUR,
        "hauteur": SVG_HAUTEUR,
        "x_min": SVG_MARGE_G,
        "x_max": SVG_LARGEUR - SVG_MARGE_D,
        "x_txt": SVG_MARGE_G - 8,
        "y_bas": bas,
        "y_labels": bas + 22,
        "grille": grille,
        "points_score": " ".join(points_score),
        "points_taux": " ".join(points_taux),
        "aire_score": aire_score,
    }


def calculer_evolution_entraineur(coach, nb_mois=6):
    """
    Historique mensuel (6 derniers mois ayant des matchs ou des séances) et bilan Domicile / Extérieur.

    Lecture seule : Match (competitionApp) pour l'équipe du coach, Entrainement (entraineurApp)
    pour ses séances (hors séances annulées). Le score mensuel /100 réutilise la formule
    de calculer_score_et_rang appliquée aux seules données du mois.
    """
    from competitionApp.models import Match
    from entraineurApp.models import Entrainement

    equipe = getattr(coach, "equipe", None)
    club = equipe_des_matchs(coach)
    par_mois = {}

    def bucket(annee, mois):
        cle = (annee, mois)
        if cle not in par_mois:
            par_mois[cle] = {
                "annee": annee, "num_mois": mois,
                "matchs": 0, "victoires": 0, "nuls": 0, "defaites": 0,
                "buts_pour": 0, "buts_contre": 0, "seances": 0,
            }
        return par_mois[cle]

    domicile = _bilan_lieu_vide()
    exterieur = _bilan_lieu_vide()

    if club is not None:
        matchs = Match.objects.filter(
            Q(equipe_domicile=club) | Q(equipe_exterieur=club),
            statut=Match.Statut.TERMINE,
            score_domicile__isnull=False,
            score_exterieur__isnull=False,
        ).only("date_heure", "equipe_domicile_id", "equipe_exterieur_id", "score_domicile", "score_exterieur")

        for match in matchs:
            est_dom = match.equipe_domicile_id == club.pk
            bp = match.score_domicile if est_dom else match.score_exterieur
            bc = match.score_exterieur if est_dom else match.score_domicile
            issue = "victoires" if bp > bc else ("nuls" if bp == bc else "defaites")

            lieu = domicile if est_dom else exterieur
            lieu["matchs"] += 1
            lieu[issue] += 1
            lieu["buts_pour"] += bp
            lieu["buts_contre"] += bc

            d = timezone.localtime(match.date_heure) if timezone.is_aware(match.date_heure) else match.date_heure
            b = bucket(d.year, d.month)
            b["matchs"] += 1
            b[issue] += 1
            b["buts_pour"] += bp
            b["buts_contre"] += bc

    seances = Entrainement.objects.filter(entraineur=coach).exclude(
        statut=Entrainement.Statut.ANNULE
    ).values_list("date", flat=True)
    for d in seances:
        bucket(d.year, d.month)["seances"] += 1

    cles = sorted(par_mois)[-nb_mois:]
    mois = []
    for cle in cles:
        b = par_mois[cle]
        nb = b["matchs"]
        b["taux_victoire"] = round(b["victoires"] / nb * 100, 1) if nb else 0.0
        b["points_par_match"] = round((b["victoires"] * 3 + b["nuls"]) / nb, 2) if nb else 0.0
        perf_mois = {
            "equipe": equipe,
            "matchs_joues": nb,
            "taux_victoire": b["taux_victoire"],
            "points_par_match": b["points_par_match"],
            "seances_coach_planifiees": b["seances"],
            "seances_coach_terminees": 0,
        }
        b["score"] = calculer_score_et_rang(perf_mois)["score"]
        b["mois"] = MOIS_COURTS[b["num_mois"] - 1]
        b["label"] = f"{b['mois']} {b['annee']}"
        mois.append(b)

    courbe = _geometrie_courbe(mois)

    tendance = 0
    if len(mois) >= 2:
        tendance = mois[-1]["score"] - mois[0]["score"]

    return {
        "mois": mois,
        "courbe": courbe,
        "domicile": _finaliser_bilan_lieu(domicile),
        "exterieur": _finaliser_bilan_lieu(exterieur),
        "a_des_donnees": bool(mois),
        "a_des_matchs": (domicile["matchs"] + exterieur["matchs"]) > 0,
        "tendance": tendance,
        "tendance_str": f"+{tendance}" if tendance > 0 else str(tendance),
    }


# ---------------------------------------------------------------------------
# US 4.6 — Recommandations & suggestions staff (100 % Python, sans API externe)
# ---------------------------------------------------------------------------

SPECIALITES_CLES = (
    # (libellé, types compatibles, spécialités compatibles)
    ("Entraîneur Adjoint", ("ADJOINT",), ("TACTIQUE",)),
    ("Entraîneur des Gardiens", ("GARDIENS",), ("GARDIENS",)),
    ("Préparateur Physique", ("PREPARATEUR_PHYSIQUE",), ("PREPARATION_PHYSIQUE", "REATHLETISATION")),
    ("Analyste Vidéo & Données", ("ANALYSTE",), ("ANALYSE_VIDEO",)),
)

ORDRE_NIVEAUX = {"alerte": 0, "conseil": 1, "positif": 2}


def _url(nom, *args):
    from django.urls import NoReverseMatch, reverse

    try:
        return reverse(nom, args=args)
    except NoReverseMatch:
        return ""


def _normaliser_adjoints(coach, adjoints_list):
    """
    Staff pris en compte : la liste fournie (Entraineur ou dicts {"coach", "perf"} du dashboard),
    sinon le staff rattaché au coach (Entraineur.staff_de).
    """
    if adjoints_list is None:
        adjoints_list = list(staff_du_coach(coach))
    items = []
    for item in adjoints_list:
        if isinstance(item, dict):
            membre = item.get("coach")
            perf = item.get("perf")
        else:
            membre, perf = item, None
        if membre is None or membre.pk == coach.pk:
            continue
        items.append((membre, perf))
    return items


def _url_creation_preremplie(types, specialites, coach):
    from urllib.parse import urlencode

    base = _url("entraineur:creer")
    if not base:
        return ""
    params = {"type": types[0], "specialite": specialites[0]}
    params["fonction"] = "PREPARATEUR" if types[0] in ("GARDIENS", "PREPARATEUR_PHYSIQUE") else "ADJOINT"
    return f"{base}?{urlencode(params)}"


def _fiche_candidat(c):
    return {
        "pk": c.pk,
        "nom": f"{c.prenom} {c.nom}",
        "initiales": c.initiales,
        "photo_url": c.photo.url if getattr(c, "photo", None) else "",
        "type": c.get_type_display() or "Staff",
        "specialite": c.get_specialite_display() or "Polyvalent",
        "age": c.age,
        "telephone": c.telephone,
        "url": _url("entraineur:detail", c.pk),
        "recruter_url": _url("entraineur:recruter", c.pk),
    }


def dirige_un_staff(coach):
    """Entraîneur principal (type ou fonction) : c'est lui qui constitue son staff."""
    from entraineurApp.models import Entraineur

    if coach is None:
        return False
    return coach.type == Entraineur.TypeEntraineur.PRINCIPAL or (coach.fonction or "").upper() == "PRINCIPAL"


def _profils_libres(types, specialites, exclus, limite=2):
    from entraineurApp.models import Entraineur

    return list(
        Entraineur.objects.filter(equipe__isnull=True, staff_de__isnull=True)
        .filter(Q(type__in=types) | Q(specialite__in=specialites))
        .exclude(type=Entraineur.TypeEntraineur.PRINCIPAL)
        .exclude(pk__in=exclus)
        .order_by("nom", "prenom")[:limite]
    )


def generer_suggestions_coach(coach, perf, adjoints_list=None):
    """
    Recommandations STAFF (100 % Python) : quels entraîneurs / spécialistes recruter.
    - poste clé manquant (adjoint, gardiens, préparateur physique, analyste) :
      profils libres (sans club) proposés avec bouton « Recruter », sinon
      formulaire de création pré-rempli ;
    - forme en baisse (≥ 2 défaites récentes ou taux < 45 %) : renfort conseillé
      (analyste vidéo, préparation mentale, adjoint tactique) ;
    - mise en avant positive : staff complet, dynamique Tacticien Élite (score ≥ 75).
    Retourne une liste de dicts : niveau, titre, detail, action_url, action_label (+ candidats).
    """
    if coach is None or not dirige_un_staff(coach):
        return []
    perf = perf or {}
    suggestions = []
    adjoints = _normaliser_adjoints(coach, adjoints_list)
    staff = [coach] + [m for m, _ in adjoints]
    staff_ids = {m.pk for m in staff}
    deja_proposes = set(staff_ids)

    # 1) Postes clés manquants dans le staff
    manquants = 0
    for libelle, types, specialites in SPECIALITES_CLES:
        if any(m.type in types or m.specialite in specialites for m in staff if m.pk != coach.pk):
            continue
        manquants += 1
        candidats = _profils_libres(types, specialites, deja_proposes)
        deja_proposes.update(c.pk for c in candidats)
        url_creation = _url_creation_preremplie(types, specialites, coach)
        if candidats:
            noms = " et ".join(f"{c.prenom} {c.nom}" for c in candidats)
            pluriel = len(candidats) > 1
            suggestions.append({
                "niveau": "conseil",
                "titre": f"Profil suggéré : {libelle}",
                "detail": f"Votre staff n'a pas d'{libelle.lower()}" if libelle[0] in "AEÉIOU" else f"Votre staff n'a pas de {libelle.lower()}",
                "action_url": url_creation,
                "action_label": "Créer un autre profil",
                "candidats": [_fiche_candidat(c) for c in candidats],
            })
            suggestions[-1]["detail"] += f". {noms} {'sont libres' if pluriel else 'est libre'} (sans club) et compatible{'s' if pluriel else ''}."
        else:
            suggestions.append({
                "niveau": "alerte",
                "titre": f"Poste à pourvoir : {libelle}",
                "detail": f"Aucun {libelle.lower()} dans votre staff et aucun profil libre compatible n'est disponible. "
                          "Créez le profil : le formulaire est pré-rempli.",
                "action_url": url_creation,
                "action_label": "Ajouter un profil",
            })

    # 2) Forme en baisse : renforcer le staff
    matchs_joues = perf.get("matchs_joues", 0) or 0
    taux = perf.get("taux_victoire", 0.0) or 0.0
    defaites_recentes = sum(1 for f in perf.get("forme_recente", []) if f.get("issue") == "D")
    if matchs_joues > 0 and (defaites_recentes >= 2 or taux < 45):
        if defaites_recentes >= 2:
            cause = f"{defaites_recentes} défaites sur les {len(perf.get('forme_recente', []))} derniers matchs"
        else:
            cause = f"taux de victoire de {taux} % (< 45 %)"
        renforts = _profils_libres(
            ("ANALYSTE", "PERFORMANCE"), ("ANALYSE_VIDEO", "PREPARATION_MENTALE", "TACTIQUE"), deja_proposes
        )
        suggestions.append({
            "niveau": "alerte",
            "titre": "Forme en baisse : renforcer le staff",
            "detail": f"Dynamique fragile ({cause}). Un renfort en analyse vidéo ou en préparation mentale "
                      "aide à corriger l'organisation défensive et la confiance du groupe.",
            "action_url": _url_creation_preremplie(("ANALYSTE",), ("ANALYSE_VIDEO",), coach) if not renforts else _url("entraineur:liste"),
            "action_label": "Ajouter un profil" if not renforts else "Voir tous les profils",
            "candidats": [_fiche_candidat(c) for c in renforts],
        })

    # 3) Points forts
    if manquants == 0:
        suggestions.append({
            "niveau": "positif",
            "titre": "Staff complet",
            "detail": f"Adjoint, gardiens, préparation physique et analyse : les {len(SPECIALITES_CLES)} postes clés sont couverts "
                      f"({len(staff) - 1} membre{'s' if len(staff) > 2 else ''} dans votre staff).",
            "action_url": "",
            "action_label": "",
        })
    evaluation = calculer_score_et_rang(perf) if perf else {"score": 0}
    if evaluation.get("score", 0) >= 75:
        suggestions.append({
            "niveau": "positif",
            "titre": "Dynamique Tacticien Élite",
            "detail": f"Score de {evaluation['score']}/100 : votre staff obtient des résultats au plus haut niveau. Stabilisez ce groupe.",
            "action_url": _url("entraineur:detail", coach.pk),
            "action_label": "Voir le bilan",
        })

    suggestions.sort(key=lambda s: ORDRE_NIVEAUX.get(s["niveau"], 9))
    return suggestions


def resume_suggestions(suggestions):
    """Compteurs par niveau pour l'en-tête du bloc de recommandations."""
    resume = {"alerte": 0, "conseil": 0, "positif": 0, "total": len(suggestions)}
    for sug in suggestions:
        if sug.get("niveau") in resume:
            resume[sug["niveau"]] += 1
    return resume
