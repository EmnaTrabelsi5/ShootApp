"""Rapport de l'analyste IA : un texte court écrit à partir des chiffres du match.

Les étapes (generer_rapport les enchaîne) :
1. preparer_donnees : on rassemble les chiffres DÉJÀ calculés par analyse.py. Les joueurs reçoivent
   un code (J1, J2…) : aucun nom de joueur n'est envoyé à Gemini.
2. Gemini rédige le rapport et répond en JSON.
3. verifier : Python contrôle la réponse (joueurs et minutes qui existent, exactement
   3 recommandations…), puis remet les vrais noms.
4. Si Gemini ne répond pas, ou répond mal : rapport_de_secours écrit un texte simple en Python.
5. Le rapport est enregistré en base : ouvrir la page n'appelle jamais Gemini.
6. voix.py crée une fois sa lecture en MP3 (voix naturelle « Denise »), si Internet le permet.
"""
import hashlib
import http.client
import json
import re
from collections import Counter

from django.utils import timezone

from entraineurApp.ia_bilan import ErreurIA, appeler_gemini, lire_json

from .analyse import analyser_match, resume_base
from .dessins import nombre_fr, phrase_occasions
from .models import RapportAnalyseIA
from .voix import creer_audio

COTES = ("domicile", "exterieur")
NB_RECOMMANDATIONS = 3
MOMENTS_MAX = 10             # on en demande 5 à Gemini ; le rapport de secours liste tous les buts
MEILLEURS_TIRS = 8           # on envoie seulement les plus grosses occasions
LIENS_ENVOYES = 3            # et les paires de joueurs qui se sont fait le plus de passes
LONGUEURS = {"titre": 120, "resume": 1200, "phrase": 400}      # nombre maximal de caractères

CONSIGNE = (
    "Tu es l'analyste vidéo d'un club de football. Tu écris en français, avec des mots simples, "
    "pour un entraîneur. Tu t'appuies uniquement sur les données fournies : n'invente aucun chiffre, "
    "aucun joueur, aucune action, aucune cause (météo, fatigue, tactique) qui n'y figure pas. "
    "Si une donnée manque, n'en parle pas."
)
FORMAT = """Réponds uniquement avec un objet JSON de cette forme :
{
  "titre": "une phrase courte, comme un titre de journal",
  "resume": "3 à 5 phrases : le score, pourquoi ce résultat, ce que disent les chiffres",
  "moments_cles": [{"minute": "34", "texte": "une phrase"}],
  "joueur_cle": {"joueur": "J4", "raison": "une phrase"},
  "recommandations": [{"equipe": "domicile", "texte": "une action concrète à l'entraînement"}]
}
Règles :
- Les joueurs sont désignés par un code (J1, J2…). Écris le code seul, comme un prénom : « J4 marque ».
- resume : explique le résultat, ne récite pas tous les chiffres (3 ou 4 suffisent). Ni date, ni nom de compétition.
- moments_cles : 5 au maximum, dans l'ordre, avec une minute recopiée des données. Choisis les buts, les penalties,
  les cartons rouges et les grosses occasions. Pas de remplacement ni de carton jaune. Liste vide si rien d'important.
- joueur_cle : recopie le joueur_cle des données et explique pourquoi. S'il vaut null, réponds null.
- recommandations : exactement 3, chacune appuyée sur un chiffre ; "equipe" vaut "domicile" ou "exterieur" ;
  au moins une pour chaque équipe. Chacune propose un travail précis et différent des deux autres.
- Écris les nombres à la française : 2,06 et non 2.06.
- xG = nombre de buts qu'une équipe marque en moyenne avec ses occasions."""


# ---------------------------------------------------------------------------
# 1. Les données envoyées
# ---------------------------------------------------------------------------

class Codes:
    """Donne un code à chaque joueur : « Riyad Mahrez » -> « J3 », toujours le même."""

    def __init__(self):
        self.par_nom = {}
        self.noms = {}                       # {"J3": "Riyad Mahrez"}, pour remettre les vrais noms

    def code(self, nom):
        if not nom:
            return None
        cle = nom.strip().casefold()
        if cle not in self.par_nom:
            self.par_nom[cle] = f"J{len(self.par_nom) + 1}"
            self.noms[self.par_nom[cle]] = nom.strip()
        return self.par_nom[cle]


def preparer_evenements(base, codes):
    """Les événements sans leur description libre (elle peut contenir des noms).
    On en garde seulement deux informations : le passeur décisif et le but contre son camp."""
    evenements = []
    for e in base["evenements"]:
        propre = {"minute": e["minute"], "type": e["type"], "equipe": e["equipe"]}
        if e["joueur"]:
            propre["joueur"] = codes.code(e["joueur"])
        if e["joueur_entrant"]:
            propre["joueur_entrant"] = codes.code(e["joueur_entrant"])
        passeur = re.fullmatch(r"Passe décisive : (.+)", e["description"].strip())
        if passeur:
            propre["passe_decisive"] = codes.code(passeur.group(1))
        if e["description"].startswith("But contre son camp"):
            propre["type"] = "But contre son camp de l'adversaire, compté pour cette équipe"
        evenements.append(propre)
    return evenements


def preparer_equipe(bloc, codes):
    """Résumé d'une équipe à partir de l'analyse StatsBomb."""
    noms = {j["id"]: j["nom"] for j in bloc["reseau"]["joueurs"]}
    central = bloc["reseau"]["joueur_central"]
    return {
        "indicateurs": {k: v for k, v in bloc["indicateurs"].items() if k != "plus_grosse_occasion"},
        "part_du_jeu_par_zone_pct": bloc["heatmap"]["tiers"],
        "joueur_le_plus_implique_dans_les_passes": codes.code(central["nom"]) if central else None,
        "meilleures_connexions": [{
            "joueurs": [codes.code(noms.get(lien["de"])), codes.code(noms.get(lien["vers"]))],
            "passes": lien["nombre"],
        } for lien in bloc["reseau"]["liens"][:LIENS_ENVOYES]],
        "joueurs": [{
            "joueur": codes.code(j["nom"]), "titulaire": j["titulaire"], "minutes": j["minutes"],
            "note_sur_10": j["note"], "actions": {d["action"]: d["nombre"] for d in j["detail"]},
        } for j in bloc["joueurs"]],
    }


def choisir_joueur_cle(base, analyse):
    """Le joueur clé est choisi par Python, jamais par l'IA : le même que sur la carte de l'onglet.
    Sans StatsBomb : le meilleur buteur (à égalité : passes décisives, puis équipe gagnante)."""
    if analyse:
        return analyse["joueur_cle"]["nom"] if analyse["joueur_cle"] else None
    buts, equipes, passes = Counter(), {}, Counter()
    for e in base["evenements"]:
        if e["type"] in ("But", "Penalty") and e["joueur"]:
            buts[e["joueur"]] += 1
            equipes[e["joueur"]] = e["equipe"]
    for p in base["performances"]:
        passes[p["joueur"]] += p["passes_decisives"]
    scores = {base[cote]["nom"]: base[cote]["score"] or 0 for cote in COTES}
    return max(buts, key=lambda j: (buts[j], passes[j], scores.get(equipes[j], 0)), default=None)


def preparer_donnees(match, analyse):
    """(données à envoyer, {code: vrai nom}). `analyse` vaut None pour un match sans StatsBomb."""
    base, codes = resume_base(match), Codes()
    donnees = {
        "competition": base["competition"],
        "date": base["date"],
        "domicile": {"nom": base["domicile"]["nom"], "buts": base["domicile"]["score"]},
        "exterieur": {"nom": base["exterieur"]["nom"], "buts": base["exterieur"]["score"]},
        "evenements": preparer_evenements(base, codes),
    }
    for cote in COTES:
        saisis = {k: v for k, v in (base[cote]["indicateurs"] or {}).items() if v is not None}
        if analyse:
            donnees[cote].update(preparer_equipe(analyse[cote], codes))
            if "possession" in saisis:       # le seul chiffre que l'analyse ne calcule pas
                donnees[cote]["indicateurs"]["possession"] = saisis["possession"]
        else:
            donnees[cote]["indicateurs"] = saisis
    if analyse:
        donnees["meilleures_occasions"] = [{
            "minute": t["minute"], "equipe": donnees[t["cote"]]["nom"], "joueur": codes.code(t["joueur"]),
            "xg": round(t["xg"], 2), "resultat": t["resultat"], "penalty": t["penalty"],
        } for t in sorted(analyse["tirs"], key=lambda t: -t["xg"])[:MEILLEURS_TIRS]]
    else:
        donnees["performances"] = [{**p, "joueur": codes.code(p["joueur"])} for p in base["performances"]]
    donnees["joueur_cle"] = codes.code(choisir_joueur_cle(base, analyse))
    return donnees, codes.noms


def calculer_empreinte(donnees, noms):
    """Signature des chiffres : si elle change, le rapport enregistré n'est plus à jour."""
    texte = json.dumps([donnees, noms], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# 2. Contrôler la réponse et remettre les vrais noms
# ---------------------------------------------------------------------------

def remettre_les_noms(texte, noms):
    """« Le but de J4 » -> « Le but d'Andy King ». Un code inconnu = un joueur inventé."""
    def remplacer(trouve):
        mot, nom = trouve["mot"], noms.get(trouve["code"])
        if nom is None:
            raise ErreurIA("L'IA a cité un joueur qui n'a pas joué ce match.")
        if not mot:
            return nom
        if nom[0].lower() in "aeiouàâéèêëîïôöü":       # de Andy -> d'Andy, que Andy -> qu'Andy
            return f"{mot[:-1]}'{nom}"
        return f"{mot} {nom}"
    return re.sub(r"(?:\b(?P<mot>[Dd]e|[Qq]ue)\s+)?\b(?P<code>J\d+)\b", remplacer, texte)


def verifier(brut, donnees, noms):
    """Contrôle chaque champ du rapport. Lève ErreurIA si quelque chose manque ou est inventé."""
    def texte(valeur, maximum):
        if not isinstance(valeur, str) or not valeur.strip():
            raise ErreurIA("Le rapport de l'IA est incomplet.")
        propre = remettre_les_noms(valeur.strip(), noms)
        propre = re.sub(r"(?<![\d.])(\d+)\.(\d+)(?![\d.])", r"\1,\2", propre)      # 2.06 -> 2,06
        if len(propre) > maximum:
            raise ErreurIA("Le rapport de l'IA est trop long.")
        return propre

    def liste(cle):
        valeur = brut.get(cle)
        if not isinstance(valeur, list) or not all(isinstance(v, dict) for v in valeur):
            raise ErreurIA("Le rapport de l'IA n'a pas la forme demandée.")
        return valeur

    minutes = {e["minute"] for e in donnees["evenements"] + donnees.get("meilleures_occasions", [])}
    moments = []
    for moment in liste("moments_cles")[:MOMENTS_MAX]:
        minute = str(moment.get("minute", "")).strip(" '’")
        if minute not in minutes:
            raise ErreurIA("L'IA a cité une minute où rien n'est enregistré.")
        moments.append({"minute": minute, "texte": texte(moment.get("texte"), LONGUEURS["phrase"])})

    joueur_cle = None
    if donnees["joueur_cle"]:
        propose = brut.get("joueur_cle")
        if not isinstance(propose, dict) or propose.get("joueur") != donnees["joueur_cle"]:
            raise ErreurIA("L'IA n'a pas gardé le joueur clé calculé.")
        joueur_cle = {"nom": noms[donnees["joueur_cle"]],
                      "raison": texte(propose.get("raison"), LONGUEURS["phrase"])}

    recommandations = liste("recommandations")
    if len(recommandations) != NB_RECOMMANDATIONS or {str(r.get("equipe")) for r in recommandations} != set(COTES):
        raise ErreurIA("L'IA n'a pas donné 3 recommandations pour les deux équipes.")
    return {
        "titre": texte(brut.get("titre"), LONGUEURS["titre"]),
        "resume": texte(brut.get("resume"), LONGUEURS["resume"]),
        "moments_cles": moments,
        "joueur_cle": joueur_cle,
        "recommandations": [{
            "cote": r["equipe"], "equipe": donnees[r["equipe"]]["nom"],
            "texte": texte(r.get("texte"), LONGUEURS["phrase"]),
        } for r in recommandations],
    }


def demander_a_gemini(donnees, noms):
    """Le rapport rédigé par Gemini et vérifié. Lève ErreurIA dans tous les cas d'échec."""
    prompt = f"Données du match (JSON) :\n{json.dumps(donnees, ensure_ascii=False)}\n\n{FORMAT}"
    try:
        reponse = appeler_gemini(prompt, CONSIGNE)
    except (OSError, ValueError, http.client.HTTPException) as err:   # connexion coupée, réponse illisible…
        raise ErreurIA("L'API Gemini n'a pas répondu correctement.") from err
    return verifier(lire_json(reponse), donnees, noms)


# ---------------------------------------------------------------------------
# 3. Rapport de secours (sans IA)
# ---------------------------------------------------------------------------

def pluriel(nombre, mot):
    """(2, "but") -> « 2 buts »."""
    return f"{nombre} {mot}{'s' if nombre > 1 else ''}"


def conseils_equipe(donnees, cote):
    """Conseils pour une équipe, du plus précis au plus général, avec des règles simples."""
    equipe, autre = donnees[cote], donnees["exterieur" if cote == "domicile" else "domicile"]
    i, adverse = equipe["indicateurs"], autre["indicateurs"]
    cartons = sum(e["type"].startswith("Carton") and e["equipe"] == equipe["nom"] for e in donnees["evenements"])
    conseils = []
    if equipe["buts"] is not None and i.get("xg", 0) - equipe["buts"] >= 0.8:
        conseils.append(f"Travailler la finition : {pluriel(equipe['buts'], 'but')} pour {nombre_fr(i['xg'])} xG.")
    if adverse.get("xg", 0) >= 1.5:
        conseils.append(f"Mieux protéger la surface : les occasions adverses valaient {nombre_fr(adverse['xg'])} xG.")
    if i.get("tirs", 0) >= 6 and i.get("tirs_cadres", i["tirs"]) * 3 < i["tirs"]:
        conseils.append(f"Améliorer la précision des tirs : {i['tirs_cadres']} sur {i['tirs']} dans le cadre.")
    if (autre["buts"] or 0) >= 2:
        conseils.append(f"Revoir en vidéo les {autre['buts']} buts encaissés pour corriger le placement.")
    if i.get("passes") and i.get("passes_reussies", i["passes"]) * 100 < i["passes"] * 75:
        conseils.append("Travailler la conservation du ballon : "
                        f"{i['passes_reussies'] * 100 // i['passes']} % de passes réussies.")
    if cartons >= 3:
        conseils.append(f"Faire attention à la discipline : {cartons} cartons dans ce match.")
    return conseils + [
        "Revoir en vidéo les meilleures séquences du match pour les reproduire à l'entraînement.",
        "Préparer le prochain match avec une séance courte sur les coups de pied arrêtés.",
    ]


def rapport_de_secours(donnees, noms):
    """Rapport écrit par des règles simples. Même forme et mêmes contrôles que celui de Gemini."""
    domicile, exterieur = donnees["domicile"], donnees["exterieur"]
    nom_dom, nom_ext, buts_dom, buts_ext = domicile["nom"], exterieur["nom"], domicile["buts"], exterieur["buts"]
    if buts_dom is None or buts_ext is None:
        titre, resume = f"{nom_dom} – {nom_ext}", ["Le score de ce match n'est pas encore enregistré."]
    elif buts_dom == buts_ext:
        titre = f"Match nul entre {nom_dom} et {nom_ext}"
        resume = [f"{nom_dom} et {nom_ext} ont fait match nul {buts_dom}–{buts_ext}."]
    else:
        gagnant, perdant = (domicile, exterieur) if buts_dom > buts_ext else (exterieur, domicile)
        titre = f"{gagnant['nom']} bat {perdant['nom']}"
        resume = [f"{gagnant['nom']} a gagné {gagnant['buts']}–{perdant['buts']} contre {perdant['nom']}."]

    i, j = domicile["indicateurs"], exterieur["indicateurs"]
    if "xg" in i and "xg" in j:
        resume.append(phrase_occasions(nom_dom, nom_ext, buts_dom, buts_ext, i["xg"], j["xg"]))
    if "tirs" in i and "tirs" in j:
        resume.append(f"Nombre de tirs : {i['tirs']} pour {nom_dom}, {j['tirs']} pour {nom_ext}.")
    if "possession" in i and "possession" in j:
        resume.append(f"Possession du ballon : {i['possession']} % pour {nom_dom}, {j['possession']} % pour {nom_ext}.")

    moments = []
    for e in donnees["evenements"]:
        if e["type"].startswith("But contre son camp"):
            moments.append({"minute": e["minute"], "texte": f"But contre son camp : {e['equipe']} en profite."})
        elif e["type"] in ("But", "Penalty", "Carton rouge"):
            auteur = f"{e['joueur']} ({e['equipe']})" if e.get("joueur") else e["equipe"]
            moments.append({"minute": e["minute"], "texte": f"{e['type']} : {auteur}."})

    cle = donnees["joueur_cle"]
    buts = sum(e["type"] in ("But", "Penalty") and e.get("joueur") == cle for e in donnees["evenements"])
    note = next((joueur["note_sur_10"] for cote in COTES for joueur in donnees[cote].get("joueurs", [])
                 if joueur["joueur"] == cle), None)
    raisons = [pluriel(buts, "but")] if buts else []
    if note is not None:
        raisons.append(f"meilleure note du match ({nombre_fr(note, 1)}/10)")

    conseils = {cote: conseils_equipe(donnees, cote) for cote in COTES}
    # Un conseil par équipe, puis un deuxième pour celle qui a le plus à corriger
    en_plus = max(COTES, key=lambda cote: len(conseils[cote]))
    return verifier({
        "titre": titre, "resume": " ".join(resume), "moments_cles": moments,
        "joueur_cle": {"joueur": cle, "raison": (", ".join(raisons) + ".").capitalize()},
        "recommandations": [{"equipe": cote, "texte": conseils[cote][0]} for cote in COTES]
        + [{"equipe": en_plus, "texte": conseils[en_plus][1]}],
    }, donnees, noms)


# ---------------------------------------------------------------------------
# 4. Les deux fonctions utilisées par les pages
# ---------------------------------------------------------------------------

def generer_rapport(match, utilisateur):
    """Écrit et enregistre le rapport du match. Renvoie (rapport, message d'erreur de l'IA ou "").
    Lève sources.ErreurSource si les données StatsBomb du match sont injoignables."""
    donnees, noms = preparer_donnees(match, analyser_match(match))
    erreur = ""
    try:
        contenu, source = demander_a_gemini(donnees, noms), RapportAnalyseIA.Source.GEMINI
    except ErreurIA as err:
        erreur = str(err)
        ancien = RapportAnalyseIA.objects.filter(match=match, source=RapportAnalyseIA.Source.GEMINI).first()
        if ancien:                           # un bon rapport n'est jamais remplacé par un secours
            return ancien, erreur
        contenu, source = rapport_de_secours(donnees, noms), RapportAnalyseIA.Source.SECOURS
    rapport, _ = RapportAnalyseIA.objects.update_or_create(match=match, defaults={
        "contenu": contenu, "source": source, "empreinte": calculer_empreinte(donnees, noms),
        "cree_par": utilisateur, "cree_le": timezone.now(),
    })
    # Nouveau texte = nouvelle lecture. Sans voix naturelle, la page prend celle du navigateur.
    rapport.erreur_voix = creer_audio(rapport)
    return rapport, erreur


def rapport_a_jour(rapport, match, analyse):
    """Faux si les chiffres du match ont changé depuis l'écriture du rapport."""
    return rapport.empreinte == calculer_empreinte(*preparer_donnees(match, analyse))
