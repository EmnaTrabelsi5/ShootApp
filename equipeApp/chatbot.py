"""Assistant Chatbot IA local pour le module Équipes (Admin uniquement).

- Zéro dépendance API externe : fonctionne 100 % avec les vraies données SQLite.
- Simulation exacte avant -> après (Score /100, piliers, profil K-Means) sans modifier la base.
- Actions applicables sur confirmation explicite avec vérification immédiate de résolution d'alerte.
- Aucun export PDF (exclu volontairement).
"""
from django.db import transaction

from entraineurApp.models import Entraineur
from joueurApp.models import Joueur
from presidentApp.models import President
from scoutApp.models import Scout
from scoutApp.services import recommander_joueurs
from staffApp.models import Staff

from .ia import (
    POSTE_LIBELLES,
    POSTES,
    _appliquer_kmeans,
    _calculer_metriques_et_score,
    _collecter_donnees_globales,
    executer_analyse_equipes,
)
from .ia_avancee import analyser_jumeaux_tactiques, calculer_chemin_optimal_milp
from .models import Equipe
from .outils import normalize_text

ACTIONS_AUTORISEES = {
    "assign_president",
    "assign_entraineur",
    "add_staff",
    "add_scout",
    "add_joueur",
}


def _calculer_piliers_virtuels(etat):
    """Recalcule le score /100 et le vecteur K-Means à partir d'un état virtuel (sans toucher la base)."""
    a_pres = 1 if etat["a_president"] else 0
    a_ent = 1 if etat["a_entraineur"] else 0
    nb_staff = etat["nb_staff"]
    nb_scouts = etat["nb_scouts"]
    nb_joueurs = etat["nb_joueurs"]
    nb_dispo = etat["nb_disponibles"]
    postes_tot = etat["postes_tot"]
    postes_dispo = etat["postes_dispo"]

    score_encadrement = (
        (7.0 if a_pres else 0.0)
        + (8.0 if a_ent else 0.0)
        + min(nb_staff, 2) * 2.5
        + min(nb_scouts, 2) * 2.5
    )

    taux_dispo = (nb_dispo / nb_joueurs) if nb_joueurs > 0 else 0.0
    couverture_postes = sum(1 for p in POSTES if postes_tot[p] > 0)
    score_taille = min(nb_joueurs / 11.0, 1.0) * 9.0
    score_sante = taux_dispo * 8.0
    score_postes = sum(
        (1.5 if postes_tot[p] > 0 else 0.0) + (0.5 if postes_dispo[p] > 0 else 0.0)
        for p in POSTES
    )
    score_effectif = min(25.0, score_taille + score_sante + score_postes)

    score_performance = etat["score_performance"]

    score_seances = min(etat["total_seances"] / 12.0, 1.0) * 12.0
    score_scouting = min(nb_scouts, 2) * 1.0 + min(etat["nb_rapports"] + etat["nb_recommandations"], 6) * 1.0
    score_preparation = min(20.0, score_seances + score_scouting)

    score_global = round(
        min(100.0, score_encadrement + score_effectif + score_performance + score_preparation),
        1,
    )

    piliers = {
        "encadrement": round(score_encadrement, 1),
        "effectif": round(score_effectif, 1),
        "performance": round(score_performance, 1),
        "preparation": round(score_preparation, 1),
    }

    vecteur = list(etat["vecteur_base"])
    vecteur[0] = float(a_pres)
    vecteur[1] = float(a_ent)
    vecteur[2] = float(nb_staff)
    vecteur[3] = float(nb_scouts)
    vecteur[4] = float(nb_joueurs)
    vecteur[5] = float(taux_dispo)
    vecteur[6] = float(couverture_postes)

    return score_global, piliers, vecteur


def _etat_depuis_item(item):
    m = item["metriques"]
    return {
        "a_president": bool(m["a_president"]),
        "a_entraineur": bool(m["a_entraineur"]),
        "nb_staff": int(m["nb_staff"]),
        "nb_scouts": int(m["nb_scouts"]),
        "nb_joueurs": int(m["nb_joueurs"]),
        "nb_disponibles": int(m["nb_disponibles"]),
        "postes_tot": dict(m["postes_tot"]),
        "postes_dispo": dict(m["postes_dispo"]),
        "score_performance": float(item["piliers"]["performance"]),
        "total_seances": int(m["total_seances"]),
        "nb_rapports": int(m["nb_rapports"]),
        "nb_recommandations": int(m["nb_recommandations"]),
        "vecteur_base": list(item["vecteur_kmeans"]),
    }


def _appliquer_modification_virtuelle(etat, action_type, poste=None, disponible=True):
    nouvel_etat = {
        **etat,
        "postes_tot": dict(etat["postes_tot"]),
        "postes_dispo": dict(etat["postes_dispo"]),
        "vecteur_base": list(etat["vecteur_base"]),
    }
    if action_type == "assign_president":
        nouvel_etat["a_president"] = True
    elif action_type == "assign_entraineur":
        nouvel_etat["a_entraineur"] = True
    elif action_type == "add_staff":
        nouvel_etat["nb_staff"] += 1
    elif action_type == "add_scout":
        nouvel_etat["nb_scouts"] += 1
    elif action_type == "add_joueur":
        nouvel_etat["nb_joueurs"] += 1
        if disponible:
            nouvel_etat["nb_disponibles"] += 1
        if poste in nouvel_etat["postes_tot"]:
            nouvel_etat["postes_tot"][poste] += 1
            if disponible:
                nouvel_etat["postes_dispo"][poste] += 1
    return nouvel_etat


def _simuler_actions(item_cible, tous_items, modifications):
    """Simule une ou plusieurs modifications sur une copie en mémoire avec K-Means recalculé."""
    etat = _etat_depuis_item(item_cible)
    score_avant = item_cible["score_global"]
    piliers_avant = item_cible["piliers"]
    cluster_avant = item_cible["cluster_label"]

    for mod in modifications:
        etat = _appliquer_modification_virtuelle(
            etat,
            mod["action_type"],
            poste=mod.get("poste"),
            disponible=mod.get("disponible", True),
        )

    score_apres, piliers_apres, vecteur_apres = _calculer_piliers_virtuels(etat)

    copies = []
    cible_copie = None
    for it in tous_items:
        cop = {
            "id": it["id"],
            "score_global": score_apres if it["id"] == item_cible["id"] else it["score_global"],
            "vecteur_kmeans": vecteur_apres if it["id"] == item_cible["id"] else list(it["vecteur_kmeans"]),
        }
        copies.append(cop)
        if it["id"] == item_cible["id"]:
            cible_copie = cop

    _appliquer_kmeans(copies)
    cluster_apres = cible_copie["cluster_label"] if cible_copie else cluster_avant

    deltas_piliers = {
        k: round(piliers_apres[k] - piliers_avant[k], 1)
        for k in ("encadrement", "effectif", "performance", "preparation")
        if abs(piliers_apres[k] - piliers_avant[k]) >= 0.05
    }

    return {
        "score_avant": score_avant,
        "score_apres": score_apres,
        "delta_score": round(score_apres - score_avant, 1),
        "piliers_delta": deltas_piliers,
        "cluster_avant": cluster_avant,
        "cluster_apres": cluster_apres,
        "change_cluster": cluster_avant != cluster_apres,
    }


def _formater_delta(val):
    return f"+{val:.1f} pts" if val >= 0 else f"{val:.1f} pts"


def _construire_action_card(item_cible, tous_items, action_type, target_id, label, badge, raison, confirm_text, poste=None, disponible=True):
    sim = _simuler_actions(
        item_cible,
        tous_items,
        [{"action_type": action_type, "poste": poste, "disponible": disponible}],
    )
    return {
        "action_type": action_type,
        "target_id": int(target_id),
        "equipe_id": int(item_cible["id"]),
        "equipe_nom": item_cible["nom"],
        "label": label,
        "badge": badge,
        "raison": raison,
        "score_avant": sim["score_avant"],
        "score_apres": sim["score_apres"],
        "delta_score": sim["delta_score"],
        "delta_label": _formater_delta(sim["delta_score"]),
        "cluster_avant": sim["cluster_avant"],
        "cluster_apres": sim["cluster_apres"],
        "change_cluster": sim["change_cluster"],
        "piliers_delta": sim["piliers_delta"],
        "confirm_text": confirm_text,
        "exclude_key": f"{action_type}:{target_id}",
    }


def _candidats_president(item_cible, tous_items, globaux, exclude_set, limite=3):
    eq = item_cible["equipe"]
    actions = []
    libres = [p for p in globaux["presidents_libres"] if f"assign_president:{p.pk}" not in exclude_set]
    for p in libres:
        duree = f" · en poste depuis {p.date_debut_presidence:%d/%m/%Y}" if p.date_debut_presidence else ""
        actions.append(
            _construire_action_card(
                item_cible,
                tous_items,
                "assign_president",
                p.pk,
                p.nom_complet,
                "Président libre",
                f"Sans équipe actuellement{duree}. Choix prioritaire immédiat.",
                f"Affecter {p.nom_complet} (président libre) à {eq.nom} ?",
            )
        )
        if len(actions) >= limite:
            return actions

    actifs = [
        p for p in globaux["presidents_actifs"]
        if p.pk != eq.president_id
        and f"assign_president:{p.pk}" not in exclude_set
        and all(a["target_id"] != p.pk for a in actions)
    ]
    for p in actifs:
        actions.append(
            _construire_action_card(
                item_cible,
                tous_items,
                "assign_president",
                p.pk,
                p.nom_complet,
                "Président disponible",
                f"Dirige déjà {p.nb_eq} équipe(s) · le moins chargé parmi les présidents actifs.",
                f"Assigner {p.nom_complet} (dirige déjà {p.nb_eq} équipe(s)) à {eq.nom} ?",
            )
        )
        if len(actions) >= limite:
            break
    return actions


def _candidats_entraineur(item_cible, tous_items, globaux, exclude_set, limite=3):
    eq = item_cible["equipe"]
    actuel_coach = getattr(eq, "entraineur", None)
    candidats = [
        e for e in globaux["entraineurs_libres"]
        if f"assign_entraineur:{e.pk}" not in exclude_set
        and (not actuel_coach or e.pk != actuel_coach.pk)
    ]
    actions = []
    for e in candidats[:limite]:
        est_principal = e.type == Entraineur.TypeEntraineur.PRINCIPAL
        type_lbl = e.get_type_display() or "Entraîneur"
        spec_lbl = e.get_specialite_display() or "Polyvalent"
        badge = "Entraîneur principal libre" if est_principal else f"{type_lbl} libre"
        if est_principal:
            raison = f"Profil idéal : entraîneur Principal libre ({spec_lbl})."
        else:
            raison = f"Alternative libre : {type_lbl} · {spec_lbl} (aucun autre coach Principal libre avant lui)."
        suffixe = (
            f" Cela remplacera {actuel_coach.prenom} {actuel_coach.nom}."
            if actuel_coach
            else ""
        )
        actions.append(
            _construire_action_card(
                item_cible,
                tous_items,
                "assign_entraineur",
                e.pk,
                f"{e.prenom} {e.nom}",
                badge,
                raison,
                f"Affecter {e.prenom} {e.nom} ({type_lbl}) comme entraîneur de {eq.nom} ?{suffixe}",
            )
        )
    return actions


def _candidats_staff(item_cible, tous_items, globaux, exclude_set, limite=3):
    eq = item_cible["equipe"]
    staff_ids = item_cible["metriques"]["staff_ids"]
    actions = []
    for s in globaux["staff_actifs"]:
        if s.pk in staff_ids or f"add_staff:{s.pk}" in exclude_set:
            continue
        actions.append(
            _construire_action_card(
                item_cible,
                tous_items,
                "add_staff",
                s.pk,
                f"{s.prenom} {s.nom}",
                "Staff disponible",
                "Membre du staff technique actif prêt à renforcer l'encadrement.",
                f"Ajouter {s.prenom} {s.nom} au staff technique de {eq.nom} ?",
            )
        )
        if len(actions) >= limite:
            break
    return actions


def _candidats_scout(item_cible, tous_items, globaux, exclude_set, limite=3):
    eq = item_cible["equipe"]
    scout_ids = item_cible["metriques"]["scout_ids"]
    actions = []
    for sc in globaux["scouts_actifs"]:
        if sc.pk in scout_ids or f"add_scout:{sc.pk}" in exclude_set:
            continue
        detail = f"{sc.type or 'Scout'} · {sc.specialite_scout or 'Détection'}"
        actions.append(
            _construire_action_card(
                item_cible,
                tous_items,
                "add_scout",
                sc.pk,
                f"{sc.prenom} {sc.nom}",
                "Scout disponible",
                f"{detail} — améliore l'encadrement et la préparation.",
                f"Affecter le scout {sc.prenom} {sc.nom} à {eq.nom} ?",
            )
        )
        if len(actions) >= limite:
            break
    return actions


def _candidats_joueurs(item_cible, tous_items, globaux, exclude_set, poste_cible=None, limite=3):
    eq = item_cible["equipe"]
    candidats_filtres = [
        j for j in globaux["joueurs_candidats"]
        if f"add_joueur:{j.pk}" not in exclude_set
    ]
    recos = recommander_joueurs(
        eq,
        poste_cible,
        candidats_filtres,
        globaux["recommandations"],
        limite=limite,
    )
    joueurs_by_id = {j.pk: j for j in candidats_filtres}
    actions = []
    for r in recos:
        j = joueurs_by_id.get(r["id"])
        if not j:
            continue
        est_libre = j.equipe_id is None
        dispo = j.statut == Joueur.Statut.DISPONIBLE
        badge = f"{j.get_poste_display()} libre" if est_libre else f"{j.get_poste_display()} · autre club"
        score_txt = f" · Score scouting {r['score']}%" if r.get("score") is not None else ""
        if est_libre:
            raison = f"Sans équipe enregistrée · {j.get_statut_display()}{score_txt}."
            confirm_text = f"Affecter {j.prenom} {j.nom} ({j.get_poste_display()}) à {eq.nom} ?"
        else:
            raison = f"Actuellement à {j.equipe} · {j.get_statut_display()}{score_txt}."
            confirm_text = (
                f"Attention : {j.prenom} {j.nom} appartient actuellement à {j.equipe}. "
                f"Confirmer son transfert vers {eq.nom} ?"
            )
        actions.append(
            _construire_action_card(
                item_cible,
                tous_items,
                "add_joueur",
                j.pk,
                f"{j.prenom} {j.nom} ({j.get_poste_display()})",
                badge,
                raison,
                confirm_text,
                poste=j.poste,
                disponible=dispo,
            )
        )
    return actions


def _determiner_besoin(texte_norm, alerte_obj, item_cible):
    """Choisit la catégorie ciblée depuis la question utilisateur, puis l'alerte, puis le besoin le plus urgent."""
    import re

    mots = set(re.findall(r"[a-z0-9]+", texte_norm or ""))
    if any(k in texte_norm for k in ("president", "direction", "dirigeant")):
        return ("president", None)
    if any(k in texte_norm for k in ("entraineur", "coach", "principal")):
        return ("entraineur", None)
    if "staff" in texte_norm:
        return ("staff", None)
    if "scout" in texte_norm or "recruteur" in texte_norm:
        return ("scout", None)
    if "gardien" in texte_norm or "gb" in mots:
        return ("joueur", "GB")
    if "defenseur" in texte_norm or "def" in mots:
        return ("joueur", "DEF")
    if "milieu" in texte_norm or "mil" in mots:
        return ("joueur", "MIL")
    if "attaquant" in texte_norm or "att" in mots:
        return ("joueur", "ATT")
    if "joueur" in texte_norm or "effectif" in texte_norm:
        return ("joueur", None)

    if alerte_obj:
        code = alerte_obj.get("code", "")
        if code == "sans-president":
            return ("president", None)
        if code == "sans-entraineur":
            return ("entraineur", None)
        if code == "sans-gardien":
            return ("joueur", "GB")
        if code == "manque-encadrement":
            return ("staff", None) if item_cible["metriques"]["nb_staff"] == 0 else ("scout", None)
        if code in ("desequilibre-postes", "effectif-vide", "effectif-insuffisant", "taux-blesses", "faible-serie"):
            m = item_cible["metriques"]
            if m["postes_dispo"]["GB"] == 0:
                return ("joueur", "GB")
            for p in ("DEF", "MIL", "ATT"):
                if m["postes_dispo"][p] == 0:
                    return ("joueur", p)
            return ("joueur", None)

    m = item_cible["metriques"]
    if not m["a_president"]:
        return ("president", None)
    if not m["a_entraineur"]:
        return ("entraineur", None)
    if m["postes_dispo"]["GB"] == 0:
        return ("joueur", "GB")
    if m["nb_staff"] == 0:
        return ("staff", None)
    if m["nb_scouts"] == 0:
        return ("scout", None)
    for p in ("DEF", "MIL", "ATT"):
        if m["postes_dispo"][p] == 0:
            return ("joueur", p)
    return ("joueur", None)


def _candidats_selon_besoin(besoin, item_cible, tous_items, globaux, exclude_set, limite=3):
    cat, poste = besoin
    if cat == "president":
        return _candidats_president(item_cible, tous_items, globaux, exclude_set, limite=limite)
    if cat == "entraineur":
        return _candidats_entraineur(item_cible, tous_items, globaux, exclude_set, limite=limite)
    if cat == "staff":
        return _candidats_staff(item_cible, tous_items, globaux, exclude_set, limite=limite)
    if cat == "scout":
        return _candidats_scout(item_cible, tous_items, globaux, exclude_set, limite=limite)
    return _candidats_joueurs(item_cible, tous_items, globaux, exclude_set, poste_cible=poste, limite=limite)


def _libelle_besoin(besoin):
    cat, poste = besoin
    if cat == "president":
        return "président"
    if cat == "entraineur":
        return "entraîneur"
    if cat == "staff":
        return "membre du staff"
    if cat == "scout":
        return "scout"
    if poste:
        return POSTE_LIBELLES.get(poste, poste).lower()
    return "joueur"


def _construire_contexte_complet():
    equipes = list(
        Equipe.objects.select_related("president", "entraineur")
        .prefetch_related("staff", "scouts", "joueurs")
        .order_by("nom")
    )
    globaux = _collecter_donnees_globales()
    items = [_calculer_metriques_et_score(eq, globaux) for eq in equipes]
    _appliquer_kmeans(items)
    analyse = executer_analyse_equipes(est_admin=True)
    return globaux, items, analyse


def _reponse_urgences(analyse):
    par_eq = {}
    for al in analyse.get("alertes", []):
        entry = par_eq.setdefault(
            al["equipe_id"],
            {
                "equipe_id": al["equipe_id"],
                "equipe_nom": al["equipe_nom"],
                "critiques": 0,
                "moyennes": 0,
                "cluster_label": al.get("cluster_label", ""),
                "titres": [],
            },
        )
        if al["priorite"] == "CRITIQUE":
            entry["critiques"] += 1
        else:
            entry["moyennes"] += 1
        entry["titres"].append(al["titre"])

    scores = {c["id"]: c["score_global"] for c in analyse.get("classement", [])}
    urgentes = sorted(
        par_eq.values(),
        key=lambda x: (-x["critiques"], -x["moyennes"], scores.get(x["equipe_id"], 0), x["equipe_nom"]),
    )[:5]

    if not urgentes:
        return {
            "reply": "Tout est propre ! Aucune équipe n'a d'alerte active en ce moment.",
            "actions": [],
            "simulation": None,
            "equipes_suggerees": [],
        }

    lignes = ["Voici les équipes à corriger en priorité :"]
    sugg = []
    for idx, u in enumerate(urgentes, start=1):
        sc = scores.get(u["equipe_id"], 0)
        lignes.append(
            f"{idx}. **{u['equipe_nom']}** ({sc}/100) — {u['critiques']} critique(s), {u['moyennes']} moyenne(s) ({', '.join(u['titres'][:2])})."
        )
        sugg.append({
            "equipe_id": u["equipe_id"],
            "equipe_nom": u["equipe_nom"],
            "label": f"{u['equipe_nom']} ({u['critiques']}C)",
        })

    lignes.append("\nCliquez sur une équipe ci-dessous pour la sélectionner dans le chat.")
    return {
        "reply": "\n".join(lignes),
        "actions": [],
        "simulation": None,
        "equipes_suggerees": sugg,
    }


def _construire_plan_action(item_cible, tous_items, globaux, alertes_eq):
    """Sélectionne la meilleure action par besoin ouvert et calcule le score cumulé."""
    m = item_cible["metriques"]
    etapes = []
    modifications_cumul = []
    deja_types = set()
    deja_exclude = set()

    def ajouter_etape(besoin, titre_alerte, priorite):
        key = besoin
        if key in deja_types:
            return
        cands = _candidats_selon_besoin(besoin, item_cible, tous_items, globaux, deja_exclude, limite=1)
        if not cands:
            return
        deja_types.add(key)
        c = cands[0]
        deja_exclude.add(c["exclude_key"])
        c["etape_titre"] = titre_alerte
        c["etape_priorite"] = priorite
        etapes.append(c)
        poste = None
        dispo = True
        if c["action_type"] == "add_joueur":
            j = Joueur.objects.filter(pk=c["target_id"]).only("poste", "statut").first()
            if j:
                poste = j.poste
                dispo = j.statut == Joueur.Statut.DISPONIBLE
        modifications_cumul.append({"action_type": c["action_type"], "poste": poste, "disponible": dispo})

    for al in alertes_eq:
        code = al["code"]
        if code == "sans-president":
            ajouter_etape(("president", None), al["titre"], al["priorite"])
        elif code == "sans-entraineur":
            ajouter_etape(("entraineur", None), al["titre"], al["priorite"])
        elif code == "sans-gardien":
            ajouter_etape(("joueur", "GB"), al["titre"], al["priorite"])
        elif code == "manque-encadrement":
            if m["nb_staff"] == 0:
                ajouter_etape(("staff", None), "Manque de staff technique", al["priorite"])
            if m["nb_scouts"] == 0:
                ajouter_etape(("scout", None), "Manque de scout", al["priorite"])
        elif code == "desequilibre-postes":
            for p in ("DEF", "MIL", "ATT"):
                if m["postes_dispo"][p] == 0:
                    ajouter_etape(("joueur", p), f"Manque de {POSTE_LIBELLES[p]}", al["priorite"])
        elif code in ("effectif-vide", "effectif-insuffisant", "taux-blesses"):
            ajouter_etape(("joueur", None), al["titre"], al["priorite"])

    # Compléter si l'équipe n'avait pas d'alerte critique mais un manque simple
    if not etapes:
        if not m["a_president"]:
            ajouter_etape(("president", None), "Absence de président", "CRITIQUE")
        if not m["a_entraineur"]:
            ajouter_etape(("entraineur", None), "Absence d'entraîneur", "CRITIQUE")
        if m["nb_staff"] == 0:
            ajouter_etape(("staff", None), "Manque de staff", "MOYENNE")
        if m["nb_scouts"] == 0:
            ajouter_etape(("scout", None), "Manque de scout", "MOYENNE")

    ordre_prio = {"CRITIQUE": 0, "MOYENNE": 1}
    etapes.sort(key=lambda e: (ordre_prio.get(e.get("etape_priorite"), 2), -e["delta_score"]))

    if not etapes:
        return {
            "reply": (
                f"**{item_cible['nom']}** est déjà très bien encadrée ({item_cible['score_global']}/100, "
                f"profil **{item_cible['cluster_label']}**). Aucune action urgente à appliquer."
            ),
            "actions": [],
            "simulation": None,
            "equipes_suggerees": [],
        }

    sim_totale = _simuler_actions(item_cible, tous_items, modifications_cumul)
    lignes = [
        f"Plan d'action complet pour **{item_cible['nom']}** (score actuel : **{item_cible['score_global']}/100**) :"
    ]
    for i, et in enumerate(etapes[:5], start=1):
        lignes.append(
            f"{i}. **{et['etape_titre']}** → proposer **{et['label']}** ({et['delta_label']})."
        )
    if sim_totale["change_cluster"]:
        lignes.append(
            f"\nTotal estimé si tout est appliqué : **{sim_totale['score_avant']} → {sim_totale['score_apres']}/100 "
            f"({_formater_delta(sim_totale['delta_score'])})** et passage de **{sim_totale['cluster_avant']}** à **{sim_totale['cluster_apres']}**."
        )
    else:
        lignes.append(
            f"\nTotal estimé si tout est appliqué : **{sim_totale['score_avant']} → {sim_totale['score_apres']}/100 "
            f"({_formater_delta(sim_totale['delta_score'])})**."
        )
    return {
        "reply": "\n".join(lignes),
        "actions": etapes[:5],
        "simulation": sim_totale,
        "equipes_suggerees": [],
    }


MOTS_AMBIGUS_EQUIPE = {
    "autre", "autres", "premier", "premiere", "meilleur", "meilleure",
    "nouveau", "nouvelle", "meme", "equipe", "equipes", "club", "clubs",
    "plan", "points", "point", "score", "style", "jumeau", "optimal",
    "tout", "tous", "toutes", "general", "bilan", "etat", "test", "fragile", "elite",
}


def _detecter_equipes_dans_texte(texte_norm, items):
    """Repère les équipes mentionnées par leur nom et retourne (equipes, texte_sans_noms)."""
    import re

    if not texte_norm:
        return [], ""
    trouvees = []
    texte_masque = texte_norm
    suivants_communs = r"(?!(?:\s+(?:choix|entraineur|coach|president|joueur|gardien|staff|scout|option|solution|profil|equipe))\b)"
    for it in sorted(items, key=lambda x: len(normalize_text(x["nom"])), reverse=True):
        nom_norm = normalize_text(it["nom"])
        if len(nom_norm) < 3:
            continue
        if nom_norm in MOTS_AMBIGUS_EQUIPE:
            pattern_amb = (
                r"\b(?:pour|sur|vs|versus|et|equipe)\s+("
                + re.escape(nom_norm)
                + r")(?![a-z0-9])"
                + suivants_communs
            )
            m = re.search(pattern_amb, texte_masque)
            if m:
                trouvees.append(it)
                texte_masque = texte_masque[: m.start(1)] + " " + texte_masque[m.end(1) :]
        else:
            pattern = r"(?<![a-z0-9])" + re.escape(nom_norm) + r"(?![a-z0-9])"
            if re.search(pattern, texte_masque):
                trouvees.append(it)
                texte_masque = re.sub(pattern, " ", texte_masque)
        if len(trouvees) >= 2:
            break
    texte_masque = re.sub(r"\s+", " ", texte_masque).strip()
    return trouvees, texte_masque


def _comparer_deux_equipes(eq_a, eq_b, analyse):
    """Compare deux équipes face à face sur leurs 4 piliers, scores et alertes."""
    cl = {c["id"]: c for c in analyse.get("classement", [])}
    ca, cb = cl.get(eq_a["id"], {}), cl.get(eq_b["id"], {})
    sa, sb = eq_a["score_global"], eq_b["score_global"]
    pa, pb = eq_a["piliers"], eq_b["piliers"]
    gagnant = eq_a if sa >= sb else eq_b
    ecart = round(abs(sa - sb), 1)
    lignes = [
        f"Comparaison **{eq_a['nom']}** vs **{eq_b['nom']}** :",
        f"- **{eq_a['nom']}** : **{sa}/100** (rang #{ca.get('rang', '?')}, *{eq_a['cluster_label']}*) — Enc {pa['encadrement']}/25 · Eff {pa['effectif']}/25 · Perf {pa['performance']}/30 · Prép {pa['preparation']}/20.",
        f"- **{eq_b['nom']}** : **{sb}/100** (rang #{cb.get('rang', '?')}, *{eq_b['cluster_label']}*) — Enc {pb['encadrement']}/25 · Eff {pb['effectif']}/25 · Perf {pb['performance']}/30 · Prép {pb['preparation']}/20.",
        f"\nAvantage : **{gagnant['nom']}** (**+{ecart} pts**)." if ecart > 0 else "\nÉgalité parfaite au score global.",
    ]
    return {
        "reply": "\n".join(lignes),
        "actions": [],
        "simulation": None,
        "equipes_suggerees": [
            {"equipe_id": eq_a["id"], "equipe_nom": eq_a["nom"], "label": eq_a["nom"]},
            {"equipe_id": eq_b["id"], "equipe_nom": eq_b["nom"], "label": eq_b["nom"]},
        ],
    }


def _equipe_plus_urgente(items, analyse):
    """Retourne l'équipe ayant le plus d'alertes critiques puis le plus petit score."""
    par_eq = {}
    for al in analyse.get("alertes", []):
        d = par_eq.setdefault(al["equipe_id"], {"c": 0, "m": 0})
        if al["priorite"] == "CRITIQUE":
            d["c"] += 1
        else:
            d["m"] += 1
    if not par_eq:
        return None
    items_by_id = {it["id"]: it for it in items}
    best_id = sorted(
        par_eq.keys(),
        key=lambda eid: (-par_eq[eid]["c"], -par_eq[eid]["m"], items_by_id[eid]["score_global"], items_by_id[eid]["nom"]),
    )[0]
    return items_by_id.get(best_id)


def _reponse_jumeau_tactique(item_cible=None):
    """Formule la réponse du métier IA #4 (Jumeau tactique & Style de jeu)."""
    eq_id = item_cible["id"] if item_cible else None
    res = analyser_jumeaux_tactiques(equipe_id=eq_id)
    if not res["disponible"]:
        return {
            "reply": "Pas assez de statistiques de matchs enregistrées pour comparer les styles de jeu (minimum 2 équipes requises).",
            "actions": [],
            "batch_actions": None,
            "simulation": None,
            "equipes_suggerees": [],
        }

    if item_cible and res.get("cible"):
        c = res["cible"]
        v = c["valeurs"]
        lignes = [
            f"Style tactique de **{c['equipe_nom']}** (*{c['nb_matchs_stats']} matchs analysés*) :",
            f"- **Profil détecté** : **{c['style']}**.",
            f"- **Chiffres moyens** : Possession **{v['possession']}%** · Tirs **{v['tirs_match']}/m** ({v['precision_tirs']}% cadrés) · "
            f"Passes **{int(v['passes_match'])}/m** ({v['precision_passes']}% réussies) · Fautes **{v['fautes_match']}/m**.",
        ]
        if c["traits"]:
            lignes.append("- **Points marquants** : " + " | ".join(c["traits"][:2]) + ".")

        lignes.append("\n**Jumeaux tactiques les plus proches** :")
        sugg = []
        for idx, j in enumerate(c["jumeaux"], start=1):
            diffs = " ; ".join(j["differences"])
            lignes.append(
                f"{idx}. **{j['equipe_nom']}** — **{j['similarite_pct']}%** de ressemblance (*{j['style']}*)"
                + (f" · Écarts : {diffs}" if diffs else "")
            )
            sugg.append({"equipe_id": j["equipe_id"], "equipe_nom": j["equipe_nom"], "label": f"{j['equipe_nom']} ({j['similarite_pct']}%)"})

        opp = c["style_oppose"]
        lignes.append(f"\nStyle le plus opposé : **{opp['equipe_nom']}** ({opp['similarite_pct']}%).")
        return {
            "reply": "\n".join(lignes),
            "actions": [],
            "batch_actions": None,
            "simulation": None,
            "equipes_suggerees": sugg,
        }

    if item_cible and not res.get("cible"):
        return {
            "reply": f"**{item_cible['nom']}** n'a pas encore de statistiques de matchs pour analyser son style de jeu.",
            "actions": [],
            "batch_actions": None,
            "simulation": None,
            "equipes_suggerees": [],
        }

    # Mode général sur tout le championnat
    lg = res["ligue"]
    tp, to, tpr, tf = lg["top_possession"], lg["top_offensif"], lg["top_pressing"], lg["top_fin_match"]
    lignes = [
        f"Carte des styles de jeu IA sur **{lg['nb_equipes']} équipes** *(PCA 2D : {lg['pca_variance_pct']}% de variance expliquée)* :",
        f"- **Contrôle & Possession** : **{tp['nom']}** ({tp['val']}%).",
        f"- **Volume offensif** : **{to['nom']}** ({to['val']} tirs/match).",
        f"- **Pressing / Engagement** : **{tpr['nom']}** ({tpr['val']} fautes/match).",
        f"- **Force en fin de match (70'+)** : **{tf['nom']}** ({tf['val']}% des buts).",
    ]
    sugg = [
        {"equipe_id": tp["equipe_id"], "equipe_nom": tp["nom"], "label": tp["nom"]},
        {"equipe_id": to["equipe_id"], "equipe_nom": to["nom"], "label": to["nom"]},
    ]
    if lg.get("paire_jumelle"):
        pj = lg["paire_jumelle"]
        lignes.append(f"\n**Paire la plus jumelle** : **{pj['a']}** & **{pj['b']}** (**{pj['similarite_pct']}%** de ressemblance tactique).")
        for eid, nom in ((pj["a_id"], pj["a"]), (pj["b_id"], pj["b"])):
            if all(s["equipe_id"] != eid for s in sugg):
                sugg.append({"equipe_id": eid, "equipe_nom": nom, "label": nom})

    lignes.append("\nCliquez sur une équipe ci-dessous ou demandez *« jumeau tactique de [équipe] »*.")
    return {
        "reply": "\n".join(lignes),
        "actions": [],
        "batch_actions": None,
        "simulation": None,
        "equipes_suggerees": sugg[:4],
    }


def _reponse_chemin_optimal(item_cible=None, items=None):
    """Formule la réponse du métier IA #6 (Stratège Chemin Optimal via MILP)."""
    if item_cible:
        opt = calculer_chemin_optimal_milp(item_cible["id"], _simuler_actions, _construire_action_card)
        if not opt or not opt["etapes"]:
            return {
                "reply": (
                    f"**{item_cible['nom']}** ({item_cible['score_global']}/100, **{item_cible['cluster_label']}**) "
                    f"est déjà au maximum atteignable avec les candidats disponibles."
                ),
                "actions": [],
                "batch_actions": None,
                "simulation": None,
                "equipes_suggerees": [],
            }

        etapes = opt["etapes"]
        lignes = [
            f"Chemin optimal IA (**MILP**) pour **{opt['equipe_nom']}** (*actuel : {opt['score_avant']}/100 · {opt['cluster_avant']}*) :"
        ]
        pal = opt.get("palier_montee")
        if pal:
            lignes.append(
                f"- **Changement de groupe le plus rapide** : en **{pal['nb_etapes']} action(s)** → **{pal['score_apres']}/100** (**{pal['cluster_apres']}**)."
            )

        lignes.append(f"\n**Combinaison optimale complète ({len(etapes)} action(s)) :**")
        for idx, et in enumerate(etapes, start=1):
            lignes.append(f"{idx}. **{et['label']}** ({et['badge']}) → {et['delta_label']}")

        gain_str = _formater_delta(opt["delta_score"])
        lignes.append(
            f"\nRésultat optimal estimé : **{opt['score_avant']} → {opt['score_apres']}/100 ({gain_str})** · "
            f"Profil : **{opt['cluster_apres']}**."
        )

        batch = None
        if len(etapes) >= 2:
            batch = {
                "equipe_id": opt["equipe_id"],
                "equipe_nom": opt["equipe_nom"],
                "label": f"Tout appliquer ({len(etapes)} actions · {gain_str})",
                "confirm_text": (
                    f"Appliquer les {len(etapes)} actions du chemin optimal sur {opt['equipe_nom']} "
                    f"({opt['score_avant']} → {opt['score_apres']}/100) ?"
                ),
                "actions": [
                    {"action_type": et["action_type"], "target_id": et["target_id"]}
                    for et in etapes
                ],
            }

        return {
            "reply": "\n".join(lignes),
            "actions": etapes,
            "batch_actions": batch,
            "simulation": {
                "score_avant": opt["score_avant"],
                "score_apres": opt["score_apres"],
                "delta_score": opt["delta_score"],
                "cluster_avant": opt["cluster_avant"],
                "cluster_apres": opt["cluster_apres"],
                "change_cluster": opt["change_cluster"],
            },
            "equipes_suggerees": [],
        }

    # Mode général : comparer les meilleurs chemins de montée via MILP sur les équipes non-Élite
    candidats_eq = sorted([it for it in (items or []) if it["cluster_css"] != "elite"], key=lambda x: x["score_global"])
    # Prendre un mix des plus fragiles + des plus proches du niveau supérieur
    deja_ids = set()
    echantillon = []
    for lst in (candidats_eq[:3], sorted(candidats_eq, key=lambda x: -x["score_global"])[:3]):
        for it in lst:
            if it["id"] not in deja_ids:
                deja_ids.add(it["id"])
                echantillon.append(it)

    resultats = []
    for it in echantillon:
        opt = calculer_chemin_optimal_milp(it["id"], _simuler_actions, _construire_action_card)
        if opt and opt["etapes"]:
            resultats.append(opt)

    if not resultats:
        return {
            "reply": "Aucune combinaison d'optimisation supplémentaire trouvée avec les ressources libres actuelles.",
            "actions": [],
            "batch_actions": None,
            "simulation": None,
            "equipes_suggerees": [],
        }

    resultats.sort(key=lambda r: (0 if r.get("palier_montee") else 1, -r["delta_score"], r["score_avant"]))
    lignes = ["Meilleurs chemins optimaux (**MILP**) calculés sur vos équipes :"]
    sugg = []
    for r in resultats[:4]:
        pal = r.get("palier_montee")
        pal_txt = f" · monte **{pal['cluster_apres']}** dès {pal['nb_etapes']} action(s)" if pal else ""
        lignes.append(
            f"- **{r['equipe_nom']}** : **{r['score_avant']} → {r['score_apres']}/100 ({_formater_delta(r['delta_score'])})** "
            f"en {len(r['etapes'])} action(s){pal_txt}."
        )
        sugg.append({"equipe_id": r["equipe_id"], "equipe_nom": r["equipe_nom"], "label": f"Optimiser {r['equipe_nom']}"})

    lignes.append("\nCliquez sur une équipe ci-dessous pour afficher et appliquer son chemin optimal complet.")
    return {
        "reply": "\n".join(lignes),
        "actions": [],
        "batch_actions": None,
        "simulation": None,
        "equipes_suggerees": sugg,
    }


def _reponse_generale(texte_norm, intent_clean, items, globaux, analyse, exclude_set):
    """Répond à toute question générale sur l'ensemble des équipes (sans équipe obligatoire)."""
    stats_al = analyse.get("stats_alertes", {"critiques": 0, "moyennes": 0, "total": 0})
    classement = analyse.get("classement", [])
    leader = analyse.get("meilleure_equipe")

    # 0a. Jumeau tactique & Style de jeu (#4)
    if intent_clean == "jumeau_tactique" or (
        intent_clean != "chemin_optimal"
        and any(k in texte_norm for k in ("jumeau", "ressembl", "style de jeu", "style tactique", "meme jeu", "profil tactique", "adn tactique"))
    ):
        return _reponse_jumeau_tactique(None)

    # 0b. Chemin optimal MILP (#6)
    if intent_clean == "chemin_optimal" or any(
        k in texte_norm for k in (
            "chemin optimal", "combinaison optimale", "optimal", "optimis", "passer elite",
            "passer en elite", "monter de groupe", "objectif elite", "meilleure combinaison", "plus court chemin",
        )
    ):
        return _reponse_chemin_optimal(None, items)

    # 1. Urgences / équipe à traiter en premier
    if intent_clean == "urgences" or any(
        k in texte_norm for k in ("quelle equipe", "en premier", "plus urgente", "commencer par", "top urgence", "priorite")
    ):
        return _reponse_urgences(analyse)

    # 2. Meilleure équipe / classement / top
    if any(k in texte_norm for k in ("meilleur", "top", "classement", "leader", "premiere", "champion", "elite")):
        lignes = []
        if leader:
            lignes.append(
                f"La meilleure équipe actuelle est **{leader['nom']}** (**{leader['score_global']}/100**, profil **{leader['cluster_label']}**)."
            )
        top5 = classement[:5]
        if top5:
            lignes.append("\nTop 5 du classement :")
            for c in top5:
                lignes.append(f"{c['rang']}. **{c['nom']}** — **{c['score_global']}/100** (*{c['cluster_label']}*)")
        return {"reply": "\n".join(lignes), "actions": [], "simulation": None, "equipes_suggerees": []}

    # 3. Sans président
    if "president" in texte_norm:
        sans_pres = [it for it in items if not it["metriques"]["a_president"]]
        if not sans_pres:
            return {"reply": "Toutes les équipes ont un président assigné.", "actions": [], "simulation": None, "equipes_suggerees": []}
        noms = ", ".join(it["nom"] for it in sans_pres[:8]) + ("…" if len(sans_pres) > 8 else "")
        pres_libres = globaux["presidents_libres"]
        extra = (
            f"\nPrésident libre disponible : **{pres_libres[0].nom_complet}**."
            if pres_libres
            else "\nAucun président libre actuellement : vous pouvez affecter le moins chargé ou en créer un."
        )
        return {
            "reply": f"**{len(sans_pres)} équipe(s)** n'ont pas de président : {noms}.{extra}",
            "actions": [],
            "simulation": None,
            "equipes_suggerees": [{"equipe_id": it["id"], "equipe_nom": it["nom"], "label": it["nom"]} for it in sans_pres[:4]],
        }

    # 4. Sans entraîneur
    if "entraineur" in texte_norm or "coach" in texte_norm:
        sans_coach = [it for it in items if not it["metriques"]["a_entraineur"]]
        if not sans_coach:
            return {"reply": "Toutes les équipes ont un entraîneur assigné.", "actions": [], "simulation": None, "equipes_suggerees": []}
        noms = ", ".join(it["nom"] for it in sans_coach[:8]) + ("…" if len(sans_coach) > 8 else "")
        coachs = globaux["entraineurs_libres"][:3]
        coach_txt = ", ".join(f"**{e.prenom} {e.nom}** ({e.get_type_display() or 'Entraîneur'})" for e in coachs)
        return {
            "reply": f"**{len(sans_coach)} équipe(s)** n'ont pas d'entraîneur : {noms}." + (f"\nEntraîneurs libres prioritaires : {coach_txt}." if coach_txt else ""),
            "actions": [],
            "simulation": None,
            "equipes_suggerees": [{"equipe_id": it["id"], "equipe_nom": it["nom"], "label": it["nom"]} for it in sans_coach[:4]],
        }

    # 5. Sans gardien / sans staff / sans scout
    if "gardien" in texte_norm or "gb" in texte_norm.split():
        sans_gb = [it for it in items if it["metriques"]["postes_dispo"]["GB"] == 0]
        if not sans_gb:
            return {"reply": "Toutes les équipes disposent d'au moins un gardien disponible.", "actions": [], "simulation": None, "equipes_suggerees": []}
        return {
            "reply": f"**{len(sans_gb)} équipe(s)** n'ont aucun gardien disponible : " + ", ".join(it["nom"] for it in sans_gb[:8]) + ".",
            "actions": [],
            "simulation": None,
            "equipes_suggerees": [{"equipe_id": it["id"], "equipe_nom": it["nom"], "label": it["nom"]} for it in sans_gb[:4]],
        }

    if "staff" in texte_norm or "scout" in texte_norm:
        cible_staff = "staff" in texte_norm
        sans = [it for it in items if (it["metriques"]["nb_staff"] == 0 if cible_staff else it["metriques"]["nb_scouts"] == 0)]
        libelle = "membre du staff" if cible_staff else "scout"
        if not sans:
            return {"reply": f"Toutes les équipes ont au moins un {libelle}.", "actions": [], "simulation": None, "equipes_suggerees": []}
        return {
            "reply": f"**{len(sans)} équipe(s)** n'ont aucun {libelle} : " + ", ".join(it["nom"] for it in sans[:8]) + ".",
            "actions": [],
            "simulation": None,
            "equipes_suggerees": [{"equipe_id": it["id"], "equipe_nom": it["nom"], "label": it["nom"]} for it in sans[:4]],
        }

    # 6. Équipes fragiles / faibles
    if any(k in texte_norm for k in ("fragile", "faible", "pire", "en danger", "critique", "mauvaise")):
        fragiles = [it for it in items if it["cluster_css"] == "fragile"]
        fragiles.sort(key=lambda x: (x["score_global"], x["nom"]))
        if not fragiles:
            return {"reply": "Aucune équipe n'est actuellement classée « Sous-encadrée / Fragile ».", "actions": [], "simulation": None, "equipes_suggerees": []}
        lignes = [f"**{len(fragiles)} équipe(s)** sont classées **Sous-encadrée / Fragile** (score le plus bas en premier) :"]
        for it in fragiles[:6]:
            lignes.append(f"- **{it['nom']}** ({it['score_global']}/100)")
        return {
            "reply": "\n".join(lignes),
            "actions": [],
            "simulation": None,
            "equipes_suggerees": [{"equipe_id": it["id"], "equipe_nom": it["nom"], "label": it["nom"]} for it in fragiles[:4]],
        }

    # 7. Boutons rapides en mode général (réponses bien distinctes pour chaque bouton !)
    urgente = _equipe_plus_urgente(items, analyse)
    if intent_clean == "qui_choisir":
        pres_libres = globaux["presidents_libres"][:3]
        coachs_libres = globaux["entraineurs_libres"][:4]
        lignes = ["Profils libres immédiatement disponibles pour renforcer vos équipes :"]
        if pres_libres:
            lignes.append(
                "- **Présidents libres** : " + ", ".join(f"**{p.nom_complet}**" for p in pres_libres) + "."
            )
        else:
            lignes.append("- **Présidents libres** : aucun (tous dirigent déjà une équipe).")
        if coachs_libres:
            lignes.append(
                "- **Entraîneurs libres (priorité Principal)** : "
                + ", ".join(f"**{e.prenom} {e.nom}** ({e.get_type_display() or 'Entraîneur'})" for e in coachs_libres)
                + "."
            )
        else:
            lignes.append("- **Entraîneurs libres** : aucun actuellement.")
        lignes.append(
            f"- **Ressources actives** : {len(globaux['staff_actifs'])} staff · {len(globaux['scouts_actifs'])} scouts."
        )
        lignes.append("\nCliquez sur **Équipe** (en bas) pour voir et appliquer une recommandation ciblée.")
        sugg = (
            [{"equipe_id": urgente["id"], "equipe_nom": urgente["nom"], "label": f"Cibler {urgente['nom']}"}]
            if urgente
            else []
        )
        return {
            "reply": "\n".join(lignes),
            "actions": [],
            "simulation": None,
            "equipes_suggerees": sugg,
        }

    if intent_clean == "simulation" or any(k in texte_norm for k in ("combien", "point", "gagne", "simul")):
        # Afficher les meilleurs gains rapides toutes équipes confondues
        gains = []
        for it in sorted(items, key=lambda x: x["score_global"])[:8]:
            m = it["metriques"]
            mods = []
            if not m["a_president"]:
                mods.append({"action_type": "assign_president"})
            if not m["a_entraineur"]:
                mods.append({"action_type": "assign_entraineur"})
            if mods:
                sim = _simuler_actions(it, items, mods)
                gains.append((sim["delta_score"], it, sim))
        gains.sort(key=lambda x: (-x[0], x[1]["score_global"]))
        if gains:
            lignes = ["Meilleurs gains rapides possibles sur l'ensemble des équipes (simulation sans modification) :"]
            sugg = []
            for delta, it, sim in gains[:4]:
                lignes.append(f"- **{it['nom']}** : **{sim['score_avant']} → {sim['score_apres']}/100 (+{delta:.1f} pts)**")
                sugg.append({"equipe_id": it["id"], "equipe_nom": it["nom"], "label": f"{it['nom']} (+{delta:.0f} pts)"})
            return {"reply": "\n".join(lignes), "actions": [], "simulation": None, "equipes_suggerees": sugg}

    if intent_clean == "plan_action" and urgente:
        alertes_u = [a for a in analyse.get("alertes", []) if a["equipe_id"] == urgente["id"]]
        res = _construire_plan_action(urgente, items, globaux, alertes_u)
        res["reply"] = f"*(Mode général : priorité n°1 détectée sur **{urgente['nom']}**)*\n" + res["reply"]
        return res

    # 8. Bilan global par défaut (fonctionne toujours pour toute question générale : "résumé", "combien d'équipes", etc.)
    nb_sans_pres = sum(1 for it in items if not it["metriques"]["a_president"])
    nb_sans_coach = sum(1 for it in items if not it["metriques"]["a_entraineur"])
    nb_fragiles = sum(1 for it in items if it["cluster_css"] == "fragile")
    nb_elite = sum(1 for it in items if it["cluster_css"] == "elite")
    nb_prog = sum(1 for it in items if it["cluster_css"] == "progression")
    lignes = [
        f"Vue d'ensemble des **{len(items)} équipes** :",
        f"- Profils : **{nb_elite} Élite structurée** · **{nb_prog} En progression** · **{nb_fragiles} Sous-encadrée / Fragile**.",
        f"- Alertes actives : **{stats_al['critiques']} critique(s)** et **{stats_al['moyennes']} moyenne(s)**.",
        f"- Direction : **{nb_sans_pres}** équipe(s) sans président · **{nb_sans_coach}** sans entraîneur.",
    ]
    if leader:
        lignes.append(f"- Meilleure équipe : **{leader['nom']}** (**{leader['score_global']}/100**).")
    lignes.append("\nPosez une question précise (ex. *« équipes sans président »*, *« compare Arsenal et Chelsea »*, ou *« qui choisir pour Aston Villa ? »*).")
    return {
        "reply": "\n".join(lignes),
        "actions": [],
        "simulation": None,
        "equipes_suggerees": [],
    }


def traiter_message_chat(equipe_id=None, alerte_id=None, intent=None, message="", exclude_ids=None):
    """Répond à une question générale ou ciblée sur une équipe (sans équipe obligatoire)."""
    exclude_set = set(exclude_ids or [])
    texte = (message or "").strip()
    texte_norm = normalize_text(texte)
    intent_clean = (intent or "").strip().lower()

    # Salutations simples : répondre poliment sans déverser des recommandations
    if not intent_clean and texte_norm in ("bonjour", "salut", "hello", "bonsoir", "hey", "hi", "merci", "ok", "aide", "help"):
        if texte_norm == "merci":
            return {
                "reply": "Avec plaisir ! Posez-moi une autre question quand vous voulez.",
                "actions": [],
                "simulation": None,
                "equipes_suggerees": [],
            }
        return {
            "reply": (
                "Bonjour ! Vous pouvez poser une question générale sur toutes les équipes "
                "(ex. *« équipes sans président »*, *« meilleure équipe »*, *« compare Arsenal et Chelsea »*) "
                "ou cliquer sur un bouton rapide ci-dessous."
            ),
            "actions": [],
            "simulation": None,
            "equipes_suggerees": [],
        }

    globaux, items, analyse = _construire_contexte_complet()
    if not items:
        return {
            "reply": "Aucune équipe n'est enregistrée dans la base pour le moment.",
            "actions": [],
            "simulation": None,
            "equipes_suggerees": [],
        }

    # Détection automatique de 1 ou 2 équipes citées dans la question (et retrait de leur nom pour le routage)
    equipes_citees, texte_sans_noms = _detecter_equipes_dans_texte(texte_norm, items)
    texte_intent = texte_sans_noms if equipes_citees else texte_norm
    if len(equipes_citees) >= 2 and any(k in texte_intent for k in ("compare", "compar", "versus", "vs", "difference", "ou ")):
        return _comparer_deux_equipes(equipes_citees[0], equipes_citees[1], analyse)

    demande_globale = intent_clean == "urgences" or any(
        k in texte_intent for k in (
            "quelle equipe", "quelles equipes", "en premier", "plus urgente", "commencer par",
            "top urgence", "toutes les equipes", "en general", "vue globale", "resume global",
            "combien d'equipes", "combien d equipes", "bilan global",
        )
    )
    if demande_globale and not equipes_citees:
        return _reponse_generale(texte_intent, intent_clean, items, globaux, analyse, exclude_set)

    # Priorité : équipe nommée dans la question -> sinon équipe de l'alerte active -> sinon mode général !
    item_cible = None
    if equipes_citees:
        item_cible = equipes_citees[0]
    elif equipe_id:
        item_cible = next((it for it in items if it["id"] == int(equipe_id)), None)

    if not item_cible:
        return _reponse_generale(texte_intent, intent_clean, items, globaux, analyse, exclude_set)

    alertes_eq = [a for a in analyse.get("alertes", []) if a["equipe_id"] == item_cible["id"]]
    alerte_obj = next((a for a in alertes_eq if alerte_id and a["id"] == alerte_id), None)
    classement_entry = next((c for c in analyse.get("classement", []) if c["id"] == item_cible["id"]), None)

    # 0a. Jumeau tactique & Style de jeu (#4)
    if intent_clean == "jumeau_tactique" or (
        intent_clean != "chemin_optimal"
        and any(k in texte_intent for k in ("jumeau", "ressembl", "style de jeu", "style tactique", "meme jeu", "profil tactique", "adn tactique"))
    ):
        return _reponse_jumeau_tactique(item_cible)

    # 0b. Chemin optimal MILP (#6)
    if intent_clean == "chemin_optimal" or any(
        k in texte_intent for k in (
            "chemin optimal", "combinaison optimale", "optimal", "optimis", "passer elite",
            "passer en elite", "monter de groupe", "objectif elite", "meilleure combinaison", "plus court chemin",
        )
    ):
        return _reponse_chemin_optimal(item_cible, items)

    # 1. Plan d'action complet
    if intent_clean == "plan_action" or any(
        k in texte_intent for k in ("plan", "etape", "feuille de route", "tout corriger", "plan d'action", "complet")
    ):
        return _construire_plan_action(item_cible, items, globaux, alertes_eq)

    # 2. Pourquoi cette équipe est fragile / classement / écart
    if intent_clean == "pourquoi" or any(
        k in texte_intent for k in ("pourquoi", "classement", "rang", "retard", "ecart", "bilan", "etat")
    ) and "lui" not in texte_intent:
        leader = analyse.get("meilleure_equipe")
        p = item_cible["piliers"]
        rang = classement_entry["rang"] if classement_entry else "?"
        ecart = classement_entry["ecart_global"] if classement_entry else 0
        lignes = [
            f"**{item_cible['nom']}** est classée **#{rang}/{len(items)}** avec **{item_cible['score_global']}/100** "
            f"(profil **{item_cible['cluster_label']}**).",
            f"Détail : Encadrement **{p['encadrement']}/25** · Effectif **{p['effectif']}/25** · "
            f"Performance **{p['performance']}/30** · Préparation **{p['preparation']}/20**.",
        ]
        if leader and leader["id"] != item_cible["id"]:
            lignes.append(f"Écart avec le leader **{leader['nom']}** : **-{ecart} pts**.")
        if alertes_eq:
            lignes.append(f"Alertes actives ({len(alertes_eq)}) : " + ", ".join(a["titre"] for a in alertes_eq[:4]) + ".")
        else:
            lignes.append("Aucune alerte active sur cette équipe.")
        lignes.append("\nCliquez sur **Qui choisir ?** ou **Plan d'action complet** pour voir des solutions.")
        return {
            "reply": "\n".join(lignes),
            "actions": [],
            "simulation": None,
            "equipes_suggerees": [],
        }

    # 3. Simulation ("Combien de points je gagne ?")
    if intent_clean == "simulation" or any(
        k in texte_intent for k in ("combien", "point", "gagne", "simul", "impact", "si j", "evolu", "monte")
    ):
        besoin = _determiner_besoin(texte_intent, alerte_obj, item_cible)
        actions = _candidats_selon_besoin(besoin, item_cible, items, globaux, set(), limite=1)
        if not actions:
            return _construire_plan_action(item_cible, items, globaux, alertes_eq)
        a = actions[0]
        piliers_txt = ", ".join(
            f"{k.capitalize()} {'+' if v >= 0 else ''}{v:.1f}"
            for k, v in a["piliers_delta"].items()
        ) or "aucune variation immédiate"
        ligne_cluster = (
            f" Le profil passerait de **{a['cluster_avant']}** à **{a['cluster_apres']}** !"
            if a["change_cluster"]
            else f" Le profil resterait **{a['cluster_apres']}**."
        )
        reply = (
            f"Simulation pour **{item_cible['nom']}** (ajout de **{a['label']}** — {a['badge']}) :\n"
            f"Score : **{a['score_avant']} → {a['score_apres']}/100 ({a['delta_label']})**.\n"
            f"Détail des piliers : {piliers_txt}.{ligne_cluster}\n\n"
            f"*(Aucune modification enregistrée tant que vous ne cliquez pas sur **Appliquer**.)*"
        )
        return {
            "reply": reply,
            "actions": [a],
            "simulation": {
                "score_avant": a["score_avant"],
                "score_apres": a["score_apres"],
                "delta_score": a["delta_score"],
                "piliers_delta": a["piliers_delta"],
                "cluster_avant": a["cluster_avant"],
                "cluster_apres": a["cluster_apres"],
                "change_cluster": a["change_cluster"],
            },
            "equipes_suggerees": [],
        }

    # 4. Comparaison / "Pourquoi lui ?" / "Qui choisir ?" / "Autre choix ?"
    besoin = _determiner_besoin(texte_intent, alerte_obj, item_cible)
    lbl_besoin = _libelle_besoin(besoin)
    veux_autre = any(k in texte_intent for k in ("autre", "differ", "suivant", "deuxieme"))
    veux_compare = any(k in texte_intent for k in ("compare", "compar", "difference", "versus", "vs"))
    veux_pourquoi_lui = "pourquoi lui" in texte_intent or "pourquoi ce" in texte_intent

    actions = _candidats_selon_besoin(besoin, item_cible, items, globaux, exclude_set if veux_autre else set(), limite=3)
    if not actions and veux_autre:
        actions = _candidats_selon_besoin(besoin, item_cible, items, globaux, set(), limite=3)
        if actions:
            return {
                "reply": f"Il n'y a plus d'autre **{lbl_besoin}** disponible en dehors des profils déjà proposés. Voici à nouveau les meilleures options :",
                "actions": actions,
                "simulation": None,
                "equipes_suggerees": [],
            }

    if not actions:
        return {
            "reply": (
                f"Aucun candidat **{lbl_besoin}** disponible n'a été trouvé pour **{item_cible['nom']}**. "
                f"Essayez **Plan d'action complet** pour voir les autres améliorations possibles."
            ),
            "actions": [],
            "simulation": None,
            "equipes_suggerees": [],
        }

    if veux_compare and len(actions) >= 2:
        c1, c2 = actions[0], actions[1]
        reply = (
            f"Comparaison pour **{item_cible['nom']}** ({lbl_besoin}) :\n"
            f"- **Option 1 — {c1['label']}** ({c1['badge']}) : {c1['raison']} Gain estimé : **{c1['delta_label']}**.\n"
            f"- **Option 2 — {c2['label']}** ({c2['badge']}) : {c2['raison']} Gain estimé : **{c2['delta_label']}**.\n\n"
            f"Recommandation : **{c1['label']}** reste en tête."
        )
        return {
            "reply": reply,
            "actions": [c1, c2],
            "simulation": None,
            "equipes_suggerees": [],
        }

    if veux_pourquoi_lui:
        c1 = actions[0]
        reply = (
            f"Pourquoi **{c1['label']}** pour **{item_cible['nom']}** ?\n"
            f"{c1['raison']} En l'appliquant, le score passerait de **{c1['score_avant']} à {c1['score_apres']}/100 ({c1['delta_label']})**."
        )
        return {
            "reply": reply,
            "actions": [c1],
            "simulation": None,
            "equipes_suggerees": [],
        }

    intro = (
        f"Voici d'autres profils **{lbl_besoin}** pour **{item_cible['nom']}** :"
        if veux_autre
        else f"Voici mes meilleures recommandations ({lbl_besoin}) pour **{item_cible['nom']}** :"
    )
    if alerte_obj and not veux_autre:
        intro = f"Pour l'alerte **« {alerte_obj['titre']} »** de **{item_cible['nom']}**, voici mes recommandations ({lbl_besoin}) :"

    return {
        "reply": intro + "\nCliquez sur **Appliquer cette solution** pour l'enregistrer (avec confirmation).",
        "actions": actions,
        "simulation": None,
        "equipes_suggerees": [],
    }


def _executer_action_unitaire(equipe, action_type, target_id):
    """Applique une action unitaire sur une équipe (à appeler dans une transaction atomique)."""
    if action_type == "assign_president":
        pres = President.objects.filter(pk=target_id, is_active=True).first()
        if not pres:
            return None, "Président introuvable ou inactif.", 404
        equipe.president = pres
        equipe.save(update_fields=["president"])
        return f"{pres.nom_complet} est maintenant le président de {equipe.nom}.", None, 200

    if action_type == "assign_entraineur":
        coach = Entraineur.objects.filter(pk=target_id, is_active=True).first()
        if not coach:
            return None, "Entraîneur introuvable ou inactif.", 404
        ancien = Entraineur.objects.filter(equipe=equipe).exclude(pk=coach.pk).first()
        if ancien:
            ancien.equipe = None
            ancien.save(update_fields=["equipe"])
        coach.equipe = equipe
        coach.save(update_fields=["equipe"])
        return f"{coach.prenom} {coach.nom} est maintenant l'entraîneur de {equipe.nom}.", None, 200

    if action_type == "add_staff":
        membre = Staff.objects.filter(pk=target_id, is_active=True).first()
        if not membre:
            return None, "Membre du staff introuvable ou inactif.", 404
        equipe.staff.add(membre)
        return f"{membre.prenom} {membre.nom} a été ajouté au staff de {equipe.nom}.", None, 200

    if action_type == "add_scout":
        scout = Scout.objects.filter(pk=target_id, is_active=True).first()
        if not scout:
            return None, "Scout introuvable ou inactif.", 404
        equipe.scouts.add(scout)
        return f"{scout.prenom} {scout.nom} a été affecté comme scout de {equipe.nom}.", None, 200

    if action_type == "add_joueur":
        joueur = Joueur.objects.filter(pk=target_id, is_active=True).first()
        if not joueur:
            return None, "Joueur introuvable ou inactif.", 404
        if joueur.equipe_id != equipe.pk:
            numeros_pris = set(
                equipe.joueurs.exclude(numero_maillot__isnull=True).values_list("numero_maillot", flat=True)
            )
            if joueur.numero_maillot is not None and joueur.numero_maillot in numeros_pris:
                joueur.numero_maillot = next((n for n in range(1, 100) if n not in numeros_pris), None)
            joueur.equipe = equipe
            joueur.save(update_fields=["equipe", "numero_maillot"])
        return f"{joueur.prenom} {joueur.nom} ({joueur.get_poste_display()}) a rejoint {equipe.nom}.", None, 200

    return None, "Action non autorisée.", 400


def _finaliser_reponse_application(equipe, action_labels, score_avant, cluster_avant, alertes_avant_eq, alerte_id=None):
    analyse_apres = executer_analyse_equipes(est_admin=True)
    entry_apres = next((c for c in analyse_apres.get("classement", []) if c["id"] == equipe.pk), None)
    score_apres = entry_apres["score_global"] if entry_apres else score_avant
    cluster_apres = entry_apres["cluster_label"] if entry_apres else cluster_avant
    delta = round(score_apres - score_avant, 1)
    alertes_apres_eq = {a["id"] for a in analyse_apres.get("alertes", []) if a["equipe_id"] == equipe.pk}

    resolues = sorted(alertes_avant_eq - alertes_apres_eq)
    alerte_resolue = bool(alerte_id and alerte_id in resolues) or bool(resolues and not alerte_id)

    resume_score = f"Score : **{score_avant} → {score_apres}/100 ({_formater_delta(delta)})**"
    if cluster_avant != cluster_apres:
        resume_score += f" · Profil : **{cluster_avant} → {cluster_apres}**"

    if len(action_labels) == 1:
        corps = action_labels[0]
        fin = "Alerte résolue !" if alerte_resolue else ""
    else:
        corps = f"{len(action_labels)} actions appliquées pour {equipe.nom} :" + "".join(
            f"\n- {lbl}" for lbl in action_labels
        )
        fin = f"{len(resolues)} alerte(s) résolue(s) !" if resolues else ""

    msg_final = f"C'est fait ! {corps}\n{resume_score}" + (f"\n{fin}" if fin else "")
    return {
        "ok": True,
        "message": msg_final,
        "score_avant": score_avant,
        "score_apres": score_apres,
        "delta_score": delta,
        "cluster_avant": cluster_avant,
        "cluster_apres": cluster_apres,
        "alerte_resolue": alerte_resolue,
        "alertes_resolues": resolues,
        "analyse": analyse_apres,
    }, 200


def appliquer_action_chat(equipe_id, action_type, target_id, alerte_id=None):
    """Applique atomiquement une recommandation validée par l'Admin et recalcule l'analyse IA."""
    return appliquer_lot_chat(
        equipe_id=equipe_id,
        actions_list=[{"action_type": action_type, "target_id": target_id}],
        alerte_id=alerte_id,
    )


def appliquer_lot_chat(equipe_id, actions_list, alerte_id=None):
    """Applique atomiquement une ou plusieurs recommandations (chemin optimal) et recalcule l'analyse IA."""
    if not actions_list:
        return {"ok": False, "error": "Aucune action fournie."}, 400
    for act in actions_list:
        if act.get("action_type") not in ACTIONS_AUTORISEES:
            return {"ok": False, "error": "Action non autorisée."}, 400

    equipe = (
        Equipe.objects.select_related("president", "entraineur")
        .prefetch_related("staff", "scouts", "joueurs")
        .filter(pk=equipe_id)
        .first()
    )
    if not equipe:
        return {"ok": False, "error": "Équipe introuvable."}, 404

    analyse_avant = executer_analyse_equipes(est_admin=True)
    entry_avant = next((c for c in analyse_avant.get("classement", []) if c["id"] == equipe.pk), None)
    score_avant = entry_avant["score_global"] if entry_avant else 0.0
    cluster_avant = entry_avant["cluster_label"] if entry_avant else ""
    alertes_avant_eq = {a["id"] for a in analyse_avant.get("alertes", []) if a["equipe_id"] == equipe.pk}

    labels = []
    with transaction.atomic():
        for act in actions_list:
            lbl, err, code = _executer_action_unitaire(equipe, act["action_type"], int(act["target_id"]))
            if err:
                transaction.set_rollback(True)
                return {"ok": False, "error": err}, code
            labels.append(lbl)

    return _finaliser_reponse_application(
        equipe, labels, score_avant, cluster_avant, alertes_avant_eq, alerte_id=alerte_id
    )
