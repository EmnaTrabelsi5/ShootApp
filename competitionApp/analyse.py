"""Analyse d'un match : tous les chiffres utilisés par l'onglet « Analyse » et par l'IA.

Deux fonctions principales :
- analyser_match(match) : tirs et xG, heatmap, réseau de passes, notes des joueurs, calculés
  à partir des événements StatsBomb. Renvoie None si le match n'a pas de données StatsBomb.
- resume_base(match) : score, événements, indicateurs et performances déjà en base.
  Fonctionne pour tous les matchs.

Repères StatsBomb : le terrain mesure 120 x 80 et CHAQUE équipe attaque toujours vers la droite
(x = 120 est le but adverse). Pour dessiner les deux équipes sur un même terrain, il faut donc
retourner l'équipe à l'extérieur (voir `sur_terrain_commun`).

Le calcul d'un match est gardé dans un fichier (donnees_statsbomb/analyses/<référence>.json) :
on ne le refait pas à chaque affichage de la page.
"""
import json
import re
from collections import Counter
from datetime import date, timedelta

from django.utils import timezone

from . import sources
from .models import CorrespondanceEquipe, Match, SourceDonnees

# À augmenter à chaque changement de calcul : les analyses déjà enregistrées sont alors refaites
VERSION_ANALYSE = 2

LONGUEUR, LARGEUR = 120, 80          # terrain StatsBomb
COLONNES, LIGNES = 12, 8             # heatmap : cases de 10 x 10
PASSES_MIN_LIEN = 3                  # un lien du réseau de passes est gardé à partir de 3 passes
MINUTE_MIN_RESEAU = 30               # avant la 30e minute, un remplacement n'arrête pas le réseau
MINUTES_MIN_NOTE = 15                # pas de note pour un joueur resté moins de 15 minutes
TIRS_AU_BUT = 5                      # numéro de période de la séance de tirs au but
FIN_PERIODE = {1: 45, 2: 90, 3: 105, 4: 120}

# Note sur 10 : chaque joueur part de 6, ses bonnes actions ajoutent des points, ses erreurs en
# retirent. C'est NOTRE formule (pas une note officielle), réglée sur les 160 matchs joués de la
# Premier League 2015/2016. Clé -> (texte affiché, points pour une action).
NOTE_BASE, NOTE_MIN, NOTE_MAX = 6, 3, 10
POIDS_NOTE = {
    "but": ("but", 1.0),
    "passe_decisive": ("passe décisive", 0.7),
    "tir_cadre": ("tir cadré sans but", 0.2),
    "passe_cle": ("passe avant un tir", 0.15),
    "dribble": ("dribble réussi", 0.1),
    "recuperation": ("ballon récupéré", 0.06),
    "precision": ("bonne précision de passe", 0.3),
    "arret": ("arrêt du gardien", 0.25),
    "ballon_perdu": ("ballon perdu", -0.05),
    "faute": ("faute", -0.05),
    "carton_jaune": ("carton jaune", -0.3),
    "carton_rouge": ("carton rouge", -1.5),
    "erreur": ("erreur menant à un tir", -0.5),
    "but_contre_son_camp": ("but contre son camp", -0.8),
    "but_encaisse_gardien": ("but encaissé (gardien)", -0.25),
    "but_encaisse_defenseur": ("but encaissé (défenseur)", -0.1),
}
PRECISION_PASSES = 85                # % de passes réussies pour avoir le bonus de précision…
PASSES_MIN_PRECISION = 15            # … avec au moins 15 passes tentées

ACTIONS_AVEC_BALLON = {"Pass", "Carry", "Ball Receipt*", "Dribble", "Shot"}
TIRS_CADRES = {"Goal", "Saved", "Saved to Post"}
DUELS_GAGNES = {"Won", "Success", "Success In Play", "Success Out"}
ARRETS = {"Shot Saved", "Shot Saved to Post", "Save", "Penalty Saved"}
RESULTATS_TIR = {
    "Goal": "But", "Saved": "Arrêté", "Saved to Post": "Arrêté sur le poteau", "Post": "Poteau",
    "Off T": "Non cadré", "Saved Off Target": "Non cadré", "Wayward": "Non cadré", "Blocked": "Contré",
}


# ---------------------------------------------------------------------------
# 1. Retrouver le match StatsBomb d'un match du site
# ---------------------------------------------------------------------------

def reference_competition(competition):
    """Compétition rejouée : « [statsbomb:2:27] » dans la description -> (2, 27), sinon None."""
    trouve = re.search(r"statsbomb:(\d+):(\d+)", competition.description or "")
    return (int(trouve.group(1)), int(trouve.group(2))) if trouve else None


def noms_statsbomb(match):
    """Noms StatsBomb des équipes du match : (domicile, extérieur), None si inconnu."""
    noms = dict(CorrespondanceEquipe.objects.filter(
        source=SourceDonnees.STATSBOMB, equipe_id__in=[match.equipe_domicile_id, match.equipe_exterieur_id]
    ).values_list("equipe_id", "nom_externe"))
    return noms.get(match.equipe_domicile_id), noms.get(match.equipe_exterieur_id)


def trouver_match_statsbomb(match, liste):
    """Le match de `liste` (sources.matchs_statsbomb) qui correspond au match du site, ou None.
    D'abord par son numéro StatsBomb ; sinon, en secours : mêmes équipes et date (décalée)
    la plus proche."""
    if match.reference_statsbomb:
        trouve = next((m for m in liste if m["match_id"] == match.reference_statsbomb), None)
        if trouve:
            return trouve

    domicile, exterieur = noms_statsbomb(match)
    decalage = re.search(r"decalage:(-?\d+)", match.competition.description or "")
    jour = timezone.localtime(match.date_heure).date() - timedelta(days=int(decalage.group(1)) if decalage else 0)

    def ecart(m):
        try:
            return abs((date.fromisoformat(m["date"]) - jour).days)
        except ValueError:
            return 10 ** 6
    candidats = [m for m in liste if m["domicile"] == domicile and m["exterieur"] == exterieur]
    return min(candidats, key=ecart, default=None)


def reference_du_match(match):
    """Numéro StatsBomb du match, ou None (match sans lien avec StatsBomb)."""
    if match.reference_statsbomb:
        return match.reference_statsbomb
    reference = reference_competition(match.competition)
    if reference is None:
        return None
    trouve = trouver_match_statsbomb(match, sources.matchs_statsbomb(*reference))
    return trouve["match_id"] if trouve else None


# ---------------------------------------------------------------------------
# 2. Petits outils de lecture des événements
# ---------------------------------------------------------------------------

def nom_de(dictionnaire, cle):
    """StatsBomb range les textes ainsi : {"type": {"name": "Pass"}}. Renvoie « Pass » ou None."""
    return ((dictionnaire or {}).get(cle) or {}).get("name")


def minute_affichee(evenement):
    """StatsBomb compte les minutes écoulées (45 = 45:xx en 1re période, soit « 45+1 »)."""
    periode = evenement.get("period") or 1
    valeur = int(evenement.get("minute") or 0) + 1
    fin = FIN_PERIODE.get(periode, 120)
    if valeur > fin:
        return fin, min(valeur - fin, 30)
    return valeur, 0


def texte_minute(evenement):
    minute, ajout = minute_affichee(evenement)
    return f"{minute}+{ajout}" if ajout else str(minute)


def en_minutes(horloge):
    """« 67:12 » -> 67."""
    try:
        return int(str(horloge).split(":")[0])
    except (TypeError, ValueError):
        return 0


def en_secondes(horloge):
    """« 67:12 » -> 4032."""
    minutes, _, secondes = str(horloge or "0:0").partition(":")
    return int(minutes) * 60 + int(float(secondes or 0))


def sur_terrain_commun(x, y, exterieur):
    """Position sur un terrain partagé : le domicile attaque à droite, l'extérieur à gauche."""
    return (round(LONGUEUR - x, 1), round(LARGEUR - y, 1)) if exterieur else (x, y)


def nom_joueur(fiche):
    """Nom d'usage s'il existe, sinon nom complet."""
    return fiche.get("player_nickname") or fiche.get("player_name") or "Joueur"


# ---------------------------------------------------------------------------
# 3. Les calculs (aucun accès à la base ni à Internet : faciles à tester)
# ---------------------------------------------------------------------------

def calculer_tirs(evenements, equipes, noms):
    """Liste des tirs. `equipes` : {nom StatsBomb: "domicile" | "exterieur"}."""
    tirs = []
    for e in evenements:
        if nom_de(e, "type") != "Shot":
            continue
        cote, details = equipes[nom_de(e, "team")], e["shot"]
        x, y = e["location"][:2]
        x_commun, y_commun = sur_terrain_commun(x, y, cote == "exterieur")
        resultat = nom_de(details, "outcome")
        joueur = e.get("player") or {}
        tirs.append({
            "cote": cote,
            "joueur_id": joueur.get("id"),
            "joueur": noms.get(joueur.get("id")) or joueur.get("name", ""),
            "minute": texte_minute(e),
            "xg": round(details.get("statsbomb_xg") or 0, 3),
            "x": x, "y": y,                              # l'équipe attaque vers la droite
            "x_commun": x_commun, "y_commun": y_commun,  # les deux équipes sur un même terrain
            "resultat": RESULTATS_TIR.get(resultat, resultat),
            "but": resultat == "Goal",
            "cadre": resultat in TIRS_CADRES,
            "penalty": nom_de(details, "type") == "Penalty",
        })
    return tirs


def calculer_indicateurs(evenements, equipe, tirs):
    """Totaux d'une équipe. `tirs` : seulement les tirs de cette équipe."""
    passes = [e for e in evenements if nom_de(e, "type") == "Pass" and nom_de(e, "team") == equipe]
    # « Own Goal For » : but contre son camp de l'adversaire, compté pour l'équipe qui en profite
    offerts = sum(1 for e in evenements if nom_de(e, "type") == "Own Goal For" and nom_de(e, "team") == equipe)
    return {
        "buts": sum(t["but"] for t in tirs) + offerts,
        "xg": round(sum(t["xg"] for t in tirs), 2),
        "tirs": len(tirs),
        "tirs_cadres": sum(t["cadre"] for t in tirs),
        "passes": len(passes),
        "passes_reussies": sum("outcome" not in e["pass"] for e in passes),
        "plus_grosse_occasion": max(tirs, key=lambda t: t["xg"], default=None),
    }


def calculer_heatmap(evenements, equipe):
    """Où l'équipe joue avec le ballon : 8 lignes de 12 cases, en % (total = 100)."""
    cases = [[0] * COLONNES for _ in range(LIGNES)]
    total = 0
    for e in evenements:
        if nom_de(e, "type") not in ACTIONS_AVEC_BALLON or nom_de(e, "team") != equipe or "location" not in e:
            continue
        x, y = e["location"][:2]
        colonne = max(0, min(int(x // 10), COLONNES - 1))    # x = 120 va dans la dernière case
        ligne = max(0, min(int(y // 10), LIGNES - 1))
        cases[ligne][colonne] += 1
        total += 1

    def part(nombre):
        return round(nombre * 100 / total, 2) if total else 0

    tiers = {nom: part(sum(sum(ligne[debut:debut + 4]) for ligne in cases))
             for nom, debut in [("défensif", 0), ("milieu", 4), ("offensif", 8)]}
    return {
        "cases": [[part(n) for n in ligne] for ligne in cases],
        "tiers": tiers,
        "tiers_principal": max(tiers, key=tiers.get) if total else None,
    }


def calculer_reseau(evenements, equipe, fiches):
    """Réseau de passes des 11 titulaires, jusqu'au premier remplacement de l'équipe : ensuite,
    les joueurs et les positions changent et le dessin deviendrait faux.
    Exception : un remplacement avant la 30e minute laisserait trop peu de passes. On continue
    alors jusqu'au suivant, et le remplaçant prend la place du joueur sorti."""
    titulaires, positions, liens = [], {}, Counter()
    places = {}                              # {id du remplaçant: id du titulaire remplacé}
    jusqu_a = None
    for e in evenements:
        if nom_de(e, "team") != equipe:
            continue
        type_ = nom_de(e, "type")
        if type_ == "Starting XI":
            titulaires = [j["player"]["id"] for j in e["tactics"]["lineup"]]
        elif type_ == "Substitution":
            if (e.get("period") or 1) > 1 or e["minute"] >= MINUTE_MIN_RESEAU:
                jusqu_a = texte_minute(e)
                break
            sorti = e["player"]["id"]
            places[e["substitution"]["replacement"]["id"]] = places.get(sorti, sorti)
        elif type_ == "Pass":
            passeur = (e.get("player") or {}).get("id")
            receveur = (e["pass"].get("recipient") or {}).get("id")
            passeur, receveur = places.get(passeur, passeur), places.get(receveur, receveur)
            if passeur in titulaires:
                positions.setdefault(passeur, []).append(e["location"][:2])
                if "outcome" not in e["pass"] and receveur in titulaires and receveur != passeur:
                    liens[tuple(sorted((passeur, receveur)))] += 1

    passes = Counter()                       # passes données + reçues par joueur
    for (a, b), nombre in liens.items():
        passes[a] += nombre
        passes[b] += nombre
    remplacants = {titulaire: nom_joueur(fiches.get(entre, {})) for entre, titulaire in places.items()}
    joueurs = [{
        "id": j,
        "nom": nom_joueur(fiches.get(j, {})),
        "remplacant": remplacants.get(j),
        "numero": fiches.get(j, {}).get("jersey_number"),
        "x": round(sum(p[0] for p in positions[j]) / len(positions[j]), 1),
        "y": round(sum(p[1] for p in positions[j]) / len(positions[j]), 1),
        "passes": passes[j],
    } for j in titulaires if j in positions]
    return {
        "jusqu_a": jusqu_a,                  # None : aucun remplacement
        "joueurs": joueurs,
        "liens": [{"de": a, "vers": b, "nombre": n}
                  for (a, b), n in liens.most_common() if n >= PASSES_MIN_LIEN],
        "joueur_central": max(joueurs, key=lambda j: j["passes"], default=None) if passes else None,
    }


def compter_actions(evenements):
    """{id du joueur: nombre de chaque action de POIDS_NOTE}, sans les buts encaissés ni la précision."""
    compte = {}
    for e in evenements:
        c = compte.setdefault((e.get("player") or {}).get("id"), Counter())
        type_ = nom_de(e, "type")
        if type_ == "Shot":
            resultat = nom_de(e["shot"], "outcome")
            if resultat == "Goal":
                c["but"] += 1
            elif resultat in TIRS_CADRES:
                c["tir_cadre"] += 1
        elif type_ == "Pass":
            c["passes"] += 1
            c["passes_reussies"] += "outcome" not in e["pass"]
            c["passe_decisive"] += bool(e["pass"].get("goal_assist"))
            c["passe_cle"] += bool(e["pass"].get("shot_assist"))
        elif type_ == "Dribble":
            c["dribble"] += nom_de(e.get("dribble"), "outcome") == "Complete"
        elif type_ == "Ball Recovery":
            c["recuperation"] += not (e.get("ball_recovery") or {}).get("recovery_failure")
        elif type_ in ("Interception", "Duel"):
            c["recuperation"] += nom_de(e.get(type_.lower()), "outcome") in DUELS_GAGNES
        elif type_ in ("Dispossessed", "Miscontrol"):
            c["ballon_perdu"] += 1
        elif type_ == "Goal Keeper":
            c["arret"] += nom_de(e.get("goalkeeper"), "type") in ARRETS
        elif type_ == "Error":
            c["erreur"] += 1
        elif type_ == "Own Goal Against":
            c["but_contre_son_camp"] += 1
        elif type_ in ("Foul Committed", "Bad Behaviour"):
            c["faute"] += type_ == "Foul Committed"
            carton = nom_de(e.get("foul_committed") or e.get("bad_behaviour"), "card")
            c["carton_jaune"] += carton == "Yellow Card"
            c["carton_rouge"] += carton in ("Second Yellow", "Red Card")
    return compte


def sur_le_terrain(positions, evenement):
    """Le joueur était-il sur le terrain à ce moment ? On compare (période, temps), car la
    1re mi-temps peut finir à 47:00 alors que la 2e commence à 45:00."""
    moment = (evenement.get("period") or 1,
              int(evenement.get("minute") or 0) * 60 + int(evenement.get("second") or 0))
    entree, sortie = positions[0], positions[-1]
    if moment < (entree.get("from_period") or 1, en_secondes(entree.get("from"))):
        return False
    return not sortie.get("to") or moment <= (sortie.get("to_period") or 2, en_secondes(sortie["to"]))


def noter(actions):
    """(note, détail) à partir du nombre de chaque action. Le détail explique la note."""
    detail = [{"action": texte, "nombre": actions[cle], "points": round(actions[cle] * points, 2)}
              for cle, (texte, points) in POIDS_NOTE.items() if actions[cle]]
    note = max(NOTE_MIN, min(NOTE_BASE + sum(d["points"] for d in detail), NOTE_MAX))
    # Arrondi « comme à l'école » : 6,35 -> 6,4 (round() de Python donnerait parfois 6,3)
    return (round(note * 100) + 5) // 10 / 10, detail


def calculer_joueurs(evenements, equipe, composition):
    """Joueurs de l'équipe entrés en jeu, du mieux noté au moins bien noté."""
    fin = max((int(e.get("minute") or 0) for e in evenements), default=90) + 1
    buts_encaisses = [e for e in evenements if
                      (nom_de(e, "type") == "Shot" and nom_de(e["shot"], "outcome") == "Goal"
                       and nom_de(e, "team") != equipe)
                      or (nom_de(e, "type") == "Own Goal Against" and nom_de(e, "team") == equipe)]
    compte = compter_actions(evenements)
    joueurs = []
    for fiche in composition:
        positions = fiche.get("positions") or []
        if not positions:                    # resté sur le banc
            continue
        actions = Counter(compte.get(fiche["player_id"], {}))
        if actions["passes"] >= PASSES_MIN_PRECISION:
            actions["precision"] = int(actions["passes_reussies"] * 100 / actions["passes"] >= PRECISION_PASSES)
        poste = positions[0].get("position") or ""
        encaisses = sum(sur_le_terrain(positions, e) for e in buts_encaisses)
        if poste == "Goalkeeper":
            actions["but_encaisse_gardien"] = encaisses
        elif "Back" in poste:
            actions["but_encaisse_defenseur"] = encaisses

        sortie = positions[-1].get("to")
        minutes = max(0, (en_minutes(sortie) if sortie else fin) - en_minutes(positions[0].get("from")))
        note, detail = noter(actions) if minutes >= MINUTES_MIN_NOTE else (None, [])
        joueurs.append({
            "id": fiche["player_id"], "nom": nom_joueur(fiche), "numero": fiche.get("jersey_number"),
            "titulaire": positions[0].get("start_reason") == "Starting XI",
            "minutes": minutes, "note": note, "detail": detail,
        })
    return sorted(joueurs, key=lambda j: (j["note"] is None, -(j["note"] or 0), -j["minutes"]))


def calculer_analyse(evenements, compositions, nom_domicile, nom_exterieur):
    """Tous les chiffres d'un match, dans un dictionnaire enregistrable en JSON."""
    # La séance de tirs au but n'est pas du jeu : on l'exclut de tous les calculs
    evenements = sorted((e for e in evenements if e.get("period") != TIRS_AU_BUT), key=lambda e: e.get("index", 0))
    equipes = {nom_domicile: "domicile", nom_exterieur: "exterieur"}
    composition = {bloc["team_name"]: bloc.get("lineup") or [] for bloc in compositions}
    fiches = {j["player_id"]: j for joueurs in composition.values() for j in joueurs}
    noms = {cle: nom_joueur(fiche) for cle, fiche in fiches.items()}

    tirs = calculer_tirs(evenements, equipes, noms)
    analyse = {"version": VERSION_ANALYSE, "tirs": tirs}
    for equipe, cote in equipes.items():
        analyse[cote] = {
            "nom": equipe,
            "indicateurs": calculer_indicateurs(evenements, equipe, [t for t in tirs if t["cote"] == cote]),
            "heatmap": calculer_heatmap(evenements, equipe),
            "reseau": calculer_reseau(evenements, equipe, fiches),
            "joueurs": calculer_joueurs(evenements, equipe, composition.get(equipe, [])),
        }
    notes = [{"cote": cote, "id": j["id"], "nom": j["nom"], "note": j["note"]}
             for cote in equipes.values() for j in analyse[cote]["joueurs"] if j["note"] is not None]
    analyse["joueur_cle"] = max(notes, key=lambda j: j["note"], default=None)
    return analyse


# ---------------------------------------------------------------------------
# 4. Les deux fonctions utilisées par les pages et par l'IA
# ---------------------------------------------------------------------------

def fichier_analyse(reference):
    return sources.DOSSIER_LOCAL / "analyses" / f"{int(reference)}.json"


def lire_analyse(reference):
    """Analyse déjà enregistrée, ou None (absente, abîmée ou calculée avec une ancienne version)."""
    try:
        analyse = json.loads(fichier_analyse(reference).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return analyse if isinstance(analyse, dict) and analyse.get("version") == VERSION_ANALYSE else None


def analyser_match(match, forcer=False):
    """Analyse StatsBomb du match, ou None s'il n'est pas terminé ou n'a pas de données StatsBomb.
    Lève sources.ErreurSource si les données existent mais sont injoignables."""
    if match.statut != Match.Statut.TERMINE:     # ne jamais dévoiler un match pas encore joué
        return None
    reference = reference_du_match(match)
    if reference is None:
        return None
    analyse = None if forcer else lire_analyse(reference)
    if analyse is not None:
        return analyse

    domicile, exterieur = noms_statsbomb(match)
    compositions = sources.compositions_statsbomb(reference)
    if {bloc.get("team_name") for bloc in compositions} != {domicile, exterieur}:
        return None                              # le fichier ne concerne pas ces deux équipes
    try:
        evenements = json.loads(sources.evenements_statsbomb(reference)["contenu"].decode("utf-8"))
    except ValueError:
        raise sources.ErreurSource("La réponse de StatsBomb n'est pas un JSON valide.")
    analyse = calculer_analyse(evenements, compositions, domicile, exterieur)
    sources.ecrire_fichier(fichier_analyse(reference), json.dumps(analyse, ensure_ascii=False).encode("utf-8"))
    return analyse


def resume_base(match):
    """Ce que la base sait du match, même sans StatsBomb (ex. compétitions tunisiennes)."""
    def nom(joueur):
        return f"{joueur.prenom} {joueur.nom}".strip() if joueur else None

    champs = ["possession", "tirs", "tirs_cadres", "passes", "passes_reussies", "corners", "fautes"]
    indicateurs = {s.equipe_id: {champ: getattr(s, champ) for champ in champs} for s in match.statistiques.all()}
    return {
        "competition": match.competition.nom,
        "date": timezone.localtime(match.date_heure).strftime("%d/%m/%Y"),
        "statut": match.get_statut_display(),
        "domicile": {"nom": match.equipe_domicile.nom, "score": match.score_domicile,
                     "indicateurs": indicateurs.get(match.equipe_domicile_id)},
        "exterieur": {"nom": match.equipe_exterieur.nom, "score": match.score_exterieur,
                      "indicateurs": indicateurs.get(match.equipe_exterieur_id)},
        "evenements": [{
            "minute": f"{e.minute}+{e.minute_additionnelle}" if e.minute_additionnelle else str(e.minute),
            "type": e.get_type_evenement_display(), "equipe": e.equipe.nom,
            "joueur": nom(e.joueur), "joueur_entrant": nom(e.joueur_entrant), "description": e.description,
        } for e in match.evenements.select_related("equipe", "joueur", "joueur_entrant")],
        "performances": [{
            "joueur": nom(p.joueur), "equipe": p.joueur.equipe.nom if p.joueur.equipe else None,
            "titulaire": p.titulaire, "minutes": p.minutes_jouees, "buts": p.buts,
            "passes_decisives": p.passes_decisives, "tirs": p.tirs,
            "cartons_jaunes": p.cartons_jaunes, "cartons_rouges": p.cartons_rouges,
        } for p in match.performances.select_related("joueur__equipe").order_by("-titulaire", "pk")],
    }
