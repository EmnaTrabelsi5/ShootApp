"""
Règles métier de la composition d'équipe (sans dépendance aux vues HTTP).

Le navigateur n'est jamais cru sur parole : toutes les règles sont revérifiées ici
avant d'écrire en base.
"""
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from competitionApp.models import Match
from joueurApp.models import Joueur

from .models import Composition, JoueurComposition

NB_TITULAIRES = 11
NB_REMPLACANTS_MAX = 9
NOM_PAR_DEFAUT = "Feuille de match"


class CompositionInvalide(Exception):
    """Levée quand les données reçues ne respectent pas les règles de la composition."""

    def __init__(self, erreurs, status=400):
        self.erreurs = list(erreurs)
        self.status = status
        super().__init__(" / ".join(self.erreurs))


def _entier(valeur):
    if isinstance(valeur, bool):
        return None
    try:
        return int(valeur)
    except (TypeError, ValueError):
        return None


def _pourcentage(valeur, defaut=50.0):
    try:
        v = float(valeur)
    except (TypeError, ValueError):
        return defaut
    if v != v:  # NaN
        return defaut
    return min(100.0, max(0.0, v))


def nom_complet(joueur):
    return f"{joueur.prenom} {joueur.nom}".strip()


# ---------------------------------------------------------------------------
# Lecture : données envoyées à l'éditeur et à la liste
# ---------------------------------------------------------------------------
def fiche_joueur(j):
    """Un joueur du vestiaire, tel que l'éditeur (composition.js) le consomme."""
    return {
        "id": j.pk,
        "prenom": j.prenom,
        "nom": j.nom,
        "numero": j.numero_maillot,
        "poste": j.poste,
        "poste_label": j.get_poste_display(),
        "statut": j.statut,
        "statut_label": j.get_statut_display(),
        "age": j.age,
        "pied": j.get_pied_fort_display() if j.pied_fort else "",
        "taille": j.taille_cm,
        "photo": j.photo.url if j.photo else "",
    }


def etat_composition(compo):
    """État enregistré d'une composition, pour pré-remplir l'éditeur."""
    lignes = list(compo.joueurs_compo.all())
    return {
        "id": compo.pk,
        "nom": compo.nom,
        "dispositif": compo.dispositif,
        "match": compo.match_id,
        "capitaine": compo.capitaine_id,
        "penalty": compo.tireur_penalty_id,
        "coup_franc": compo.tireur_coup_franc_id,
        "notes": compo.notes_tactiques,
        "maj": timezone.localtime(compo.date_mise_a_jour).strftime("%d/%m à %H:%M"),
        "titulaires": [
            {"joueur": l.joueur_id, "slot": l.slot_index} for l in lignes if l.est_titulaire
        ],
        "remplacants": [
            {"joueur": l.joueur_id, "slot": l.slot_index} for l in lignes if not l.est_titulaire
        ],
    }


def apercu_terrain(compo):
    """Points (x, y, poste) des titulaires, pour la miniature de terrain de la liste."""
    return [
        {"x": l.position_x, "y": l.position_y, "poste": l.joueur.poste_css}
        for l in compo.joueurs_compo.all()
        if l.est_titulaire
    ]


def matchs_selectionnables(equipe, compo=None):
    """Matchs à venir de l'équipe (+ celui déjà lié à la composition éditée)."""
    matchs = list(
        Match.objects.filter(
            Q(equipe_domicile=equipe) | Q(equipe_exterieur=equipe),
            statut=Match.Statut.PROGRAMME,
            date_heure__gte=timezone.now(),
        )
        .select_related("equipe_domicile", "equipe_exterieur")
        .order_by("date_heure")
    )
    if compo is not None and compo.match_id and compo.match not in matchs:
        matchs.insert(0, compo.match)
    return matchs


# ---------------------------------------------------------------------------
# Écriture : validation + enregistrement atomique
# ---------------------------------------------------------------------------
def enregistrer_composition(coach, data):
    """
    Crée ou met à jour la composition décrite par `data` (dict issu du JSON du navigateur)
    pour l'équipe de `coach`. Retourne la Composition, ou lève CompositionInvalide.
    """
    equipe = coach.equipe
    if equipe is None:
        raise CompositionInvalide(["Aucune équipe ne vous est affectée."], status=403)
    if not isinstance(data, dict):
        raise CompositionInvalide(["Données illisibles."])

    brut_titulaires = data.get("titulaires")
    brut_remplacants = data.get("remplacants")
    if not isinstance(brut_titulaires, list) or not isinstance(brut_remplacants, list):
        raise CompositionInvalide(["Données illisibles."])

    # --- 1. Structure ------------------------------------------------------
    erreurs = []

    dispositif = data.get("dispositif")
    if dispositif not in Composition.Dispositif.values:
        erreurs.append("Dispositif tactique inconnu.")

    titulaires = {}  # slot (1..11) -> infos
    for ligne in brut_titulaires:
        if not isinstance(ligne, dict):
            erreurs.append("Ligne de titulaire invalide.")
            break
        slot = _entier(ligne.get("slot_index"))
        joueur_id = _entier(ligne.get("joueur_id"))
        if slot is None or not 1 <= slot <= NB_TITULAIRES or joueur_id is None or slot in titulaires:
            erreurs.append("Position de titulaire invalide.")
            break
        titulaires[slot] = {
            "joueur_id": joueur_id,
            "poste_tactique": str(ligne.get("poste_tactique") or "")[:10],
            "x": _pourcentage(ligne.get("x")),
            "y": _pourcentage(ligne.get("y")),
        }
    if not erreurs and len(titulaires) != NB_TITULAIRES:
        erreurs.append(f"Il faut exactement {NB_TITULAIRES} titulaires.")

    remplacants = []  # (ordre demandé, joueur_id)
    for ligne in brut_remplacants:
        joueur_id = _entier(ligne.get("joueur_id")) if isinstance(ligne, dict) else None
        if joueur_id is None:
            erreurs.append("Ligne de remplaçant invalide.")
            break
        ordre = _entier(ligne.get("slot_index"))
        remplacants.append((ordre if ordre is not None else 999, joueur_id))
    remplacants.sort()
    if len(remplacants) > NB_REMPLACANTS_MAX:
        erreurs.append(f"Pas plus de {NB_REMPLACANTS_MAX} remplaçants.")

    if erreurs:
        raise CompositionInvalide(erreurs)

    ids_titulaires = [titulaires[s]["joueur_id"] for s in sorted(titulaires)]
    ids_remplacants = [joueur_id for _, joueur_id in remplacants]
    tous = ids_titulaires + ids_remplacants
    if len(set(tous)) != len(tous):
        raise CompositionInvalide(["Un joueur ne peut apparaître qu'une seule fois dans la composition."])

    # --- 2. Règles métier -----------------------------------------------------
    joueurs = {j.pk: j for j in Joueur.objects.filter(pk__in=tous, equipe=equipe)}
    if any(i not in joueurs for i in tous):
        erreurs.append("Certains joueurs ne font pas partie de votre effectif.")
    else:
        indisponibles = [
            nom_complet(joueurs[i]) for i in tous if joueurs[i].statut != Joueur.Statut.DISPONIBLE
        ]
        if indisponibles:
            erreurs.append("Joueur(s) indisponible(s) : " + ", ".join(indisponibles) + ".")
        if joueurs[titulaires[1]["joueur_id"]].poste != Joueur.Poste.GARDIEN:
            erreurs.append("Le poste n°1 doit être tenu par un gardien.")

    roles = {}
    for cle, champ in (
        ("capitaine", "capitaine_id"),
        ("tireur_penalty", "penalty_id"),
        ("tireur_coup_franc", "coup_franc_id"),
    ):
        valeur = data.get(champ)
        if valeur in (None, ""):
            roles[cle] = None
            continue
        joueur_id = _entier(valeur)
        if joueur_id is None or joueur_id not in ids_titulaires:
            erreurs.append("Le capitaine et les tireurs doivent faire partie des titulaires.")
            break
        roles[cle] = joueur_id

    match = None
    match_id = data.get("match_id")
    if match_id not in (None, ""):
        mid = _entier(match_id)
        if mid is not None:
            match = Match.objects.filter(
                Q(equipe_domicile=equipe) | Q(equipe_exterieur=equipe), pk=mid
            ).first()
        if match is None:
            erreurs.append("Le match sélectionné ne concerne pas votre équipe.")

    if erreurs:
        raise CompositionInvalide(erreurs)

    nom = str(data.get("nom") or "").strip()[:120] or NOM_PAR_DEFAUT
    notes = str(data.get("notes") or "").strip()[:2000]

    # --- 3. Enregistrement atomique ------------------------------------------
    with transaction.atomic():
        compo_id = _entier(data.get("id"))
        if compo_id:
            compo = Composition.objects.filter(pk=compo_id, equipe=equipe).first()
            if compo is None:
                raise CompositionInvalide(["Composition introuvable."], status=404)
        else:
            compo = Composition(equipe=equipe, entraineur=coach)

        compo.nom = nom
        compo.dispositif = dispositif
        compo.match = match
        compo.capitaine_id = roles["capitaine"]
        compo.tireur_penalty_id = roles["tireur_penalty"]
        compo.tireur_coup_franc_id = roles["tireur_coup_franc"]
        compo.notes_tactiques = notes
        compo.save()

        compo.joueurs_compo.all().delete()
        lignes = [
            JoueurComposition(
                composition=compo,
                joueur_id=infos["joueur_id"],
                est_titulaire=True,
                slot_index=slot,
                poste_tactique=infos["poste_tactique"],
                position_x=infos["x"],
                position_y=infos["y"],
            )
            for slot, infos in sorted(titulaires.items())
        ]
        lignes += [
            JoueurComposition(
                composition=compo,
                joueur_id=joueur_id,
                est_titulaire=False,
                slot_index=ordre,
            )
            for ordre, joueur_id in enumerate(ids_remplacants, start=1)
        ]
        JoueurComposition.objects.bulk_create(lignes)

    return compo


def dupliquer_composition(compo, coach):
    """Copie une composition (sans le match lié) pour en faire une variante."""
    with transaction.atomic():
        copie = Composition.objects.create(
            nom=f"{compo.nom} (copie)"[:120],
            equipe=compo.equipe,
            entraineur=coach,
            match=None,
            dispositif=compo.dispositif,
            capitaine_id=compo.capitaine_id,
            tireur_penalty_id=compo.tireur_penalty_id,
            tireur_coup_franc_id=compo.tireur_coup_franc_id,
            notes_tactiques=compo.notes_tactiques,
        )
        JoueurComposition.objects.bulk_create(
            [
                JoueurComposition(
                    composition=copie,
                    joueur_id=l.joueur_id,
                    est_titulaire=l.est_titulaire,
                    slot_index=l.slot_index,
                    poste_tactique=l.poste_tactique,
                    position_x=l.position_x,
                    position_y=l.position_y,
                )
                for l in compo.joueurs_compo.all()
            ]
        )
    return copie
