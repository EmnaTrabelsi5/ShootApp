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

    filtre = Q(pk=coach.pk) | (Q(equipe__isnull=True) & ~Q(type=Entraineur.TypeEntraineur.PRINCIPAL))
    if coach.equipe_id:
        filtre |= Q(equipe_id=coach.equipe_id)
    return qs.filter(filtre)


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

    victoires = 0
    nuls = 0
    defaites = 0
    buts_pour = 0
    buts_contre = 0
    forme_recente = []
    matchs_a_venir = []

    if equipe is not None:
        matchs_termines = list(
            Match.objects.filter(
                Q(equipe_domicile=equipe) | Q(equipe_exterieur=equipe),
                statut=Match.Statut.TERMINE,
                score_domicile__isnull=False,
                score_exterieur__isnull=False,
            )
            .select_related("equipe_domicile", "equipe_exterieur", "competition")
            .order_by("-date_heure")
        )
        for match in matchs_termines:
            est_dom = match.equipe_domicile_id == equipe.pk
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
                Q(equipe_domicile=equipe) | Q(equipe_exterieur=equipe),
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
