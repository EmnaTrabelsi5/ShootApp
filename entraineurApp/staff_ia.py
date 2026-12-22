"""
Audit IA du staff : analyse les assistants d'un coach principal comme un groupe.

1. preparer_donnees : Python calcule les faits (postes clés couverts, spécialités en double,
   activité de chaque membre). Chaque membre reçoit un code (S1, S2…) et chaque profil libre
   un code (C1, C2…) : aucun nom, e-mail ou téléphone n'est envoyé à Gemini.
2. Gemini interprète ces faits et répond en JSON.
3. verifier : Python contrôle que les codes cités existent, puis remet les vrais noms.
4. Si Gemini échoue ou répond mal, audit_de_secours écrit une analyse avec des règles simples.

Le module lit les séances déjà enregistrées ; il n'en crée et n'en modifie aucune.
"""
import http.client
import json
import re
from collections import Counter
from datetime import timedelta

from django.utils import timezone

from .ia_bilan import ErreurIA, _liste, _phrase, appeler_gemini, lire_json
from .models import Entrainement, Entraineur
from .stats import SPECIALITES_CLES, staff_du_coach

JOURS_ACTIVITE = 30      # l'activité est mesurée sur les 30 derniers jours
NB_MAX_CANDIDATS = 12
CODE = re.compile(r"\b[SC]\d+\b")

CONSIGNE = (
    "Tu es directeur technique d'un club de football. Tu conseilles l'entraîneur principal sur "
    "l'organisation de son staff, en français, avec un ton professionnel et bienveillant. "
    "Tu analyses le staff comme un groupe et tu t'appuies uniquement sur les faits fournis. "
    "Le nombre de séances mesure l'activité enregistrée, pas la compétence : reste prudent. "
    "Désigne toujours les personnes par leur code (S1, C1…), sans deviner leur nom ni leur genre."
)


# ---------------------------------------------------------------------------
# 1. Les faits, calculés en Python
# ---------------------------------------------------------------------------

def _profil(membre):
    return {
        "type": membre.get_type_display() or "Staff",
        "fonction": membre.get_fonction_display() or "Non précisée",
        "specialite": membre.get_specialite_display() or "Non précisée",
    }


def _niveau_activite(nb, moyenne):
    """Compare un membre à la moyenne du staff."""
    if nb == 0:
        return "aucune séance récente"
    if nb >= 3 and nb > 1.5 * moyenne:
        return "très sollicité"
    if nb < 0.5 * moyenne:
        return "peu sollicité"
    return "normale"


def preparer_donnees(principal):
    """Renvoie (faits envoyés à l'IA, {code: Entraineur})."""
    aujourdhui = timezone.localdate()
    debut = aujourdhui - timedelta(days=JOURS_ACTIVITE)
    membres = list(staff_du_coach(principal))
    recentes, a_venir = Counter(), Counter()
    seances = Entrainement.objects.filter(entraineur__in=membres, date__gte=debut)
    for pk, date, statut in seances.values_list("entraineur_id", "date", "statut"):
        if statut == Entrainement.Statut.TERMINE and date <= aujourdhui:
            recentes[pk] += 1
        elif statut == Entrainement.Statut.PLANIFIE and date >= aujourdhui:
            a_venir[pk] += 1
    moyenne = sum(recentes.values()) / len(membres) if membres else 0

    personnes, staff, candidats = {}, [], []
    for i, membre in enumerate(membres, 1):
        personnes[f"S{i}"] = membre
        staff.append({
            "code": f"S{i}", **_profil(membre),
            "seances_30_jours": recentes[membre.pk],
            "seances_a_venir": a_venir[membre.pk],
            "activite": _niveau_activite(recentes[membre.pk], moyenne),
        })

    def couvert(types, specialites, liste):
        return any(m.type in types or m.specialite in specialites for m in liste)

    manquants = [cle for cle in SPECIALITES_CLES if not couvert(cle[1], cle[2], membres)]

    # Profils libres : ceux qui comblent un poste clé manquant passent en premier
    presentes = {m.specialite for m in membres}
    libres = list(
        Entraineur.objects.filter(equipe__isnull=True, staff_de__isnull=True, is_active=True)
        .exclude(type=Entraineur.TypeEntraineur.PRINCIPAL)
        .exclude(fonction__iexact="PRINCIPAL")
        .order_by("nom", "prenom")
    )
    libres.sort(key=lambda c: (
        not any(couvert(types, specialites, [c]) for _, types, specialites in manquants),
        c.specialite in presentes or not c.specialite,
    ))
    for i, candidat in enumerate(libres[:NB_MAX_CANDIDATS], 1):
        personnes[f"C{i}"] = candidat
        candidats.append({
            "code": f"C{i}", **_profil(candidat),
            "comble_un_poste_manquant": any(couvert(t, s, [candidat]) for _, t, s in manquants),
            "apporte_une_nouvelle_specialite": bool(candidat.specialite) and candidat.specialite not in presentes,
        })

    noms_specialites = dict(Entraineur.Specialite.choices)
    doublons = Counter(m.specialite for m in membres if m.specialite)
    return {
        "nombre_de_membres": len(membres),
        "postes_cles_couverts": [c[0] for c in SPECIALITES_CLES if c not in manquants],
        "postes_cles_manquants": [c[0] for c in manquants],
        "specialites_en_double": [noms_specialites.get(s, s) for s, n in doublons.items() if n > 1],
        "specialites_absentes": [lib for code, lib in Entraineur.Specialite.choices
                                 if code not in presentes and code != Entraineur.Specialite.POLYVALENT],
        "moyenne_seances_30_jours": round(moyenne, 1),
        "staff": staff,
        "candidats_libres": candidats,
    }, personnes


# ---------------------------------------------------------------------------
# 2. L'appel à l'IA et le contrôle de sa réponse
# ---------------------------------------------------------------------------

def construire_prompt(donnees):
    return (
        "Voici les faits sur le staff (format JSON) :\n"
        f"{json.dumps(donnees, ensure_ascii=False, indent=2)}\n\n"
        "Réponds uniquement avec un objet JSON de cette forme :\n"
        "{\n"
        '  "resume": "2 phrases maximum sur l\'équilibre du groupe",\n'
        '  "equilibre": ["1 à 3 forces ou complémentarités du groupe"],\n'
        '  "vigilance": ["1 à 3 manques, doublons ou déséquilibres d\'activité"],\n'
        '  "responsabiliser": {"code": "S…", "raison": "1 phrase"},\n'
        '  "accompagner": {"code": "S…", "raison": "1 phrase"},\n'
        '  "recrutement": {"code": "C…", "raison": "1 phrase"},\n'
        '  "actions": ["2 à 4 actions concrètes pour l\'entraîneur principal"]\n'
        "}\n"
        "« responsabiliser » et « accompagner » désignent deux personnes différentes. "
        'Mets "code": "" si aucun choix n\'est justifié par les faits.'
    )


def _choix(valeur, prefixe, personnes):
    """Personne désignée par l'IA ; {} si elle n'a choisi personne."""
    if not isinstance(valeur, dict):
        return {}
    code, raison = str(valeur.get("code") or "").strip(), _phrase(valeur.get("raison") or "")
    if not code:
        return {}
    if not code.startswith(prefixe) or code not in personnes or not raison:
        raise ErreurIA("L'IA a désigné une personne inconnue.")
    return {"pk": personnes[code].pk, "raison": raison}


def verifier(brut, personnes):
    """Contrôle la réponse, puis remplace les codes par les vrais noms."""
    audit = {
        "resume": _phrase(brut.get("resume") or ""),
        "equilibre": _liste(brut.get("equilibre")),
        "vigilance": _liste(brut.get("vigilance")),
        "actions": _liste(brut.get("actions")),
        "responsabiliser": _choix(brut.get("responsabiliser"), "S", personnes),
        "accompagner": _choix(brut.get("accompagner"), "S", personnes),
        "recrutement": _choix(brut.get("recrutement"), "C", personnes),
    }
    if not audit["resume"] or not audit["actions"]:
        raise ErreurIA("L'audit de l'IA est incomplet.")
    if audit["accompagner"] and audit["accompagner"].get("pk") == audit["responsabiliser"].get("pk"):
        raise ErreurIA("L'IA a choisi deux fois la même personne.")

    def nommer(texte):
        def nom(trouve):
            if trouve[0] not in personnes:
                raise ErreurIA("L'IA a cité une personne inconnue.")
            return f"{personnes[trouve[0]].prenom} {personnes[trouve[0]].nom}"
        return CODE.sub(nom, texte)

    audit["resume"] = nommer(audit["resume"])
    for cle in ("equilibre", "vigilance", "actions"):
        audit[cle] = [nommer(t) for t in audit[cle]]
    for cle in ("responsabiliser", "accompagner", "recrutement"):
        if audit[cle]:
            audit[cle]["raison"] = nommer(audit[cle]["raison"])
    return audit


# ---------------------------------------------------------------------------
# 3. Audit de secours (sans IA)
# ---------------------------------------------------------------------------

def audit_de_secours(d):
    """Même format que la réponse de l'IA (avec les codes), écrit avec des règles simples."""
    staff = d["staff"]
    couverts, manquants = d["postes_cles_couverts"], d["postes_cles_manquants"]
    total = len(couverts) + len(manquants)
    equilibre, vigilance, actions = [], [], []

    if couverts:
        equilibre.append(f"Postes clés couverts : {', '.join(couverts)}.")
    if manquants:
        vigilance.append(f"Postes clés à pourvoir : {', '.join(manquants)}.")
    if d["specialites_en_double"]:
        vigilance.append(f"Spécialités en double : {', '.join(d['specialites_en_double'])}.")
        actions.append("Préciser le rôle de chacun quand deux membres ont la même spécialité.")

    charges = [m for m in staff if m["activite"] == "très sollicité"]
    calmes = [m for m in staff if m["activite"] in ("peu sollicité", "aucune séance récente")]
    if charges:
        vigilance.append(f"Très sollicité(s) ces 30 derniers jours : {', '.join(m['code'] for m in charges)}.")
    if calmes:
        vigilance.append(f"Peu d'activité enregistrée : {', '.join(m['code'] for m in calmes)}.")
        actions.append("Faire le point avec les membres peu sollicités sur leur rôle.")
    if staff and not charges and not calmes:
        equilibre.append("L'activité est bien répartie entre les membres.")

    accompagner = min(calmes, key=lambda m: m["seances_30_jours"]) if calmes else None
    actifs = [m for m in staff if m["activite"] == "normale" and m["seances_30_jours"] > 0]
    responsabiliser = max(actifs, key=lambda m: m["seances_30_jours"]) if actifs else None
    utiles = [c for c in d["candidats_libres"] if c["comble_un_poste_manquant"]] or [
        c for c in d["candidats_libres"] if c["apporte_une_nouvelle_specialite"]]
    recrue = utiles[0] if utiles else None
    if recrue:
        actions.append(f"Étudier le profil de {recrue['code']} ({recrue['specialite']}).")
    actions.append("Refaire cet audit après chaque changement dans le staff.")

    def choix(personne, raison):
        return {"code": personne["code"], "raison": raison} if personne else {}

    return {
        "resume": f"Staff de {len(staff)} membre(s) : {len(couverts)} poste(s) clé(s) couvert(s) sur {total}.",
        "equilibre": equilibre,
        "vigilance": vigilance,
        "responsabiliser": choix(responsabiliser, "Activité régulière, sans surcharge par rapport au groupe."),
        "accompagner": choix(accompagner, "Activité enregistrée nettement plus faible que celle du groupe."),
        "recrutement": choix(recrue, "Comble un poste clé manquant." if recrue and recrue["comble_un_poste_manquant"]
                             else "Apporte une spécialité absente du staff."),
        "actions": actions,
    }


def generer_audit(principal):
    """Renvoie (audit, source, erreur), comme generer_bilan."""
    donnees, personnes = preparer_donnees(principal)
    try:
        audit = verifier(lire_json(appeler_gemini(construire_prompt(donnees), CONSIGNE)), personnes)
        source, erreur = "gemini", ""
    except (ErreurIA, OSError, http.client.HTTPException, ValueError) as err:
        audit, source = verifier(audit_de_secours(donnees), personnes), "secours"
        erreur = str(err) if isinstance(err, ErreurIA) else "connexion à Gemini interrompue"
    audit["membres"] = sorted(p.pk for code, p in personnes.items() if code.startswith("S"))
    return audit, source, erreur
