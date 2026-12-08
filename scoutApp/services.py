"""Détection des candidats et recommandations de recrutement."""

from joueurApp.models import Joueur

POSTES = tuple(Joueur.Poste.values)


def collecter_candidats():
    """Charge les joueurs actifs, y compris ceux affectés à une équipe."""
    return list(
        Joueur.objects.filter(is_active=True)
        .select_related("equipe")
        .order_by("poste", "nom", "prenom")
    )


def analyser_profondeur_effectif(equipe):
    """Compte l'effectif inscrit et les joueurs disponibles pour chaque poste."""
    profondeur = {
        poste: {"effectif": 0, "disponibles": 0}
        for poste in POSTES
    }
    for joueur in equipe.joueurs.all():
        poste = profondeur.get(joueur.poste)
        if poste is None:
            continue
        poste["effectif"] += 1
        if joueur.statut == Joueur.Statut.DISPONIBLE:
            poste["disponibles"] += 1
    return profondeur


def evaluer_rapports_par_joueur(rapports):
    """Résume les rapports récents et leur évolution, sans noter les joueurs sans preuve."""
    resumes = {}
    for rapport in rapports:
        resume = resumes.setdefault(
            rapport.joueur_id,
            {"nombre": 0, "recents": []},
        )
        resume["nombre"] += 1
        if len(resume["recents"]) < 3:
            notes = (
                rapport.evaluation_technique,
                rapport.evaluation_physique,
                rapport.evaluation_tactique,
                rapport.evaluation_mentale,
            )
            resume["recents"].append({
                "moyenne": sum(notes) / len(notes),
                "date": rapport.date_rapport,
                "scout": str(rapport.scout),
            })

    for resume in resumes.values():
        recents = resume["recents"]
        resume["moyenne_recente"] = round(
            sum(rapport["moyenne"] for rapport in recents) / len(recents),
            1,
        )
        resume["derniere_date"] = recents[0]["date"]
        resume["dernier_scout"] = recents[0]["scout"]
        resume["variation"] = None
        if len(recents) > 1:
            resume["variation"] = round(
                recents[0]["moyenne"] - recents[1]["moyenne"],
                1,
            )
        resume.pop("recents")

    return resumes


def evaluer_performances_par_joueur(performances, postes_par_joueur, limite_matchs=10):
    """Résume les dernières performances de matchs validés, sans extrapoler les postes."""
    resumes = {}
    for performance in performances:
        resume = resumes.setdefault(
            performance.joueur_id,
            {"matchs": 0, "apparitions": 0, "minutes": 0, "buts": 0, "passes": 0,
             "tirs": 0, "cartons_jaunes": 0, "cartons_rouges": 0},
        )
        if resume["matchs"] >= limite_matchs:
            continue
        resume["matchs"] += 1
        resume["minutes"] += performance.minutes_jouees
        resume["buts"] += performance.buts
        resume["passes"] += performance.passes_decisives
        resume["tirs"] += performance.tirs
        resume["cartons_jaunes"] += performance.cartons_jaunes
        resume["cartons_rouges"] += performance.cartons_rouges
        if performance.minutes_jouees > 0:
            resume["apparitions"] += 1

    for joueur_id, resume in resumes.items():
        poste = postes_par_joueur.get(joueur_id)
        contribution = resume["buts"] + resume["passes"]
        influence_classement = poste in (Joueur.Poste.MILIEU, Joueur.Poste.ATTAQUANT)
        resume["contributions_par_90"] = (
            round(contribution * 90 / resume["minutes"], 2)
            if resume["minutes"]
            else None
        )
        resume["suffisant"] = (
            influence_classement
            and resume["apparitions"] >= 5
            and resume["minutes"] >= 450
        )
        resume["influence_classement"] = influence_classement
        resume["contributions"] = contribution

    return resumes


def recommander_joueurs(
    equipe,
    poste_cible,
    candidats,
    recommandations,
    limite=4,
    evaluations_par_joueur=None,
    performances_par_joueur=None,
):
    """Classe par besoin d'effectif puis rapports récents si des évaluations sont fournies."""
    utiliser_rapports_pour_le_classement = evaluations_par_joueur is not None
    evaluations_par_joueur = evaluations_par_joueur or {}
    performances_par_joueur = performances_par_joueur or {}
    profondeur = analyser_profondeur_effectif(equipe)
    disponibles_par_poste = {
        poste: details["disponibles"]
        for poste, details in profondeur.items()
    }

    candidats = [
        joueur
        for joueur in candidats
        if joueur.equipe_id != equipe.pk
        and (not poste_cible or joueur.poste == poste_cible)
    ]
    candidats_par_id = {joueur.pk for joueur in candidats}

    recommandations_par_joueur = {}
    for recommandation in sorted(
        recommandations,
        key=lambda r: -r.score_compatibilite,
    ):
        if recommandation.joueur_id in candidats_par_id:
            recommandations_par_joueur.setdefault(recommandation.joueur_id, recommandation)

    if utiliser_rapports_pour_le_classement:
        def cle_rapports(joueur):
            evaluation = evaluations_par_joueur.get(joueur.pk, {})
            nombre_rapports = evaluation.get("nombre", 0)
            rapports_suffisants = nombre_rapports >= 2
            performance = performances_par_joueur.get(joueur.pk, {})
            performance_suffisante = performance.get("suffisant", False)
            return (
                disponibles_par_poste.get(joueur.poste, 0),
                POSTES.index(joueur.poste) if joueur.poste in POSTES else len(POSTES),
                -(int(rapports_suffisants) + int(performance_suffisante)),
                not rapports_suffisants,
                -evaluation.get("moyenne_recente", 0) if rapports_suffisants else 0,
                -nombre_rapports if rapports_suffisants else 0,
                not performance_suffisante,
                -performance.get("contributions_par_90", 0) if performance_suffisante else 0,
                joueur.nom.casefold(),
                joueur.prenom.casefold(),
            )

        candidats.sort(key=cle_rapports)
    else:
        candidats.sort(
            key=lambda joueur: (
                disponibles_par_poste.get(joueur.poste, 0),
                POSTES.index(joueur.poste) if joueur.poste in POSTES else len(POSTES),
                joueur.pk not in recommandations_par_joueur,
                -recommandations_par_joueur[joueur.pk].score_compatibilite
                if joueur.pk in recommandations_par_joueur
                else 0,
                joueur.nom.casefold(),
                joueur.prenom.casefold(),
            )
        )

    resultat = []
    for joueur in candidats[:limite]:
        if joueur.equipe_id:
            categorie = "Joueur d'une autre équipe"
            detail = f"Équipe actuelle : {joueur.equipe} · disponibilité de transfert inconnue"
        else:
            categorie = "Joueur sans équipe enregistrée"
            detail = "Aucune équipe enregistrée · statut contractuel à confirmer"

        if poste_cible:
            detail += f" · Poste demandé : {joueur.get_poste_display()}"
        else:
            detail += (
                f" · Besoin d'effectif : {disponibles_par_poste.get(joueur.poste, 0)} "
                f"joueur(s) disponible(s) à ce poste"
            )
        detail += f" · Statut sportif : {joueur.get_statut_display().lower()}"

        recommandation = recommandations_par_joueur.get(joueur.pk)
        score = None
        if recommandation:
            score = round(recommandation.score_compatibilite, 1)
            detail += f" · Évaluation scout existante : {score:.1f}%"
            if recommandation.justification:
                detail += f" — {recommandation.justification[:90]}"

        resultat.append({
            "id": joueur.pk,
            "categorie": categorie,
            "titre": f"{joueur.prenom} {joueur.nom} ({joueur.get_poste_display()})",
            "detail": detail,
            "score": score,
            "has_score": recommandation is not None,
            "nom": f"{joueur.prenom} {joueur.nom}",
            "initiales": joueur.initiales,
            "poste": joueur.get_poste_display(),
            "statut_sportif": joueur.get_statut_display(),
            "statut_css": joueur.statut_css,
            "equipe_actuelle": str(joueur.equipe) if joueur.equipe_id else "",
            "sans_equipe": joueur.equipe_id is None,
            "disponibles_equipe": disponibles_par_poste.get(joueur.poste, 0),
            "age": joueur.age,
            "nationalite": joueur.nationalite,
            "pied_fort": joueur.get_pied_fort_display() if joueur.pied_fort else "",
            "taille_cm": joueur.taille_cm,
            "justification": recommandation.justification if recommandation else "",
            "rapport": evaluations_par_joueur.get(joueur.pk),
            "performance": performances_par_joueur.get(joueur.pk),
        })

    return resultat
