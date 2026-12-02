"""Calculs métier en lecture seule pour le tableau de bord de performance de l'entraîneur."""
from django.db.models import Q
from django.utils import timezone


def calculer_performance_entraineur(coach):
    """
    Calcule les indicateurs de performance d'un entraîneur à partir des modèles existants
    (Match, Entrainement, Seance, Composition, Joueur) sans modifier aucun autre module.
    """
    from competitionApp.models import Match
    from entraineurApp.models import Composition, Entrainement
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
            est_domicile = match.equipe_domicile_id == equipe.pk
            bp = match.score_domicile if est_domicile else match.score_exterieur
            bc = match.score_exterieur if est_domicile else match.score_domicile
            adversaire = match.equipe_exterieur if est_domicile else match.equipe_domicile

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
                    "lieu": "Dom." if est_domicile else "Ext.",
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

    # Séances planifiées (modèle Entrainement lié au coach + lecture seule de training.Seance)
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

    seances_planifiees_total = seances_coach_planifiees + seances_club_planifiees

    # Compositions & performance par dispositif
    compos_qs = Composition.objects.filter(equipe=equipe) if equipe else Composition.objects.filter(entraineur=coach)
    nb_compositions = compos_qs.count()
    stats_dispositifs = []
    dispositifs_map = {}

    for comp in compos_qs.select_related("match"):
        disp = comp.dispositif
        entry = dispositifs_map.setdefault(disp, {"dispositif": disp, "total": 0, "joues": 0, "victoires": 0})
        entry["total"] += 1
        m = comp.match
        if m and m.statut == Match.Statut.TERMINE and m.score_domicile is not None and m.score_exterieur is not None and equipe:
            entry["joues"] += 1
            est_dom = m.equipe_domicile_id == equipe.pk
            bp = m.score_domicile if est_dom else m.score_exterieur
            bc = m.score_exterieur if est_dom else m.score_domicile
            if bp > bc:
                entry["victoires"] += 1

    for entry in dispositifs_map.values():
        entry["taux_victoire"] = round((entry["victoires"] / entry["joues"]) * 100, 1) if entry["joues"] > 0 else 0.0
        stats_dispositifs.append(entry)
    stats_dispositifs.sort(key=lambda x: (-x["taux_victoire"], -x["total"]))

    # Disponibilité du vestiaire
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
        "seances_planifiees_total": seances_planifiees_total,
        "prochaines_seances_coach": prochaines_seances_coach,
        "prochaines_seances_club": prochaines_seances_club,
        "nb_compositions": nb_compositions,
        "stats_dispositifs": stats_dispositifs,
        "effectif_total": effectif_total,
        "joueurs_disponibles": joueurs_disponibles,
        "joueurs_blesses": joueurs_blesses,
        "joueurs_dispenses": joueurs_dispenses,
        "taux_disponibilite": taux_disponibilite,
    }
