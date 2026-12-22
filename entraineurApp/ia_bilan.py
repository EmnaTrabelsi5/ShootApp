"""
Bilan du coach rédigé par IA (API Google Gemini).

Principe :
1. On rassemble les chiffres déjà calculés par stats.py (matchs, victoires, séances, évolution...).
2. On les envoie à l'API Gemini avec une consigne (le « prompt ») qui demande une réponse en JSON.
3. On vérifie la réponse, puis on l'enregistre dans le modèle BilanIA.

Si la clé API manque ou si l'API ne répond pas, un bilan « de secours » est calculé
en Python à partir des mêmes chiffres : la page ne plante jamais pendant une démo.

Configuration (même méthode que les rappels Brevo de notifications.py) :
  GEMINI_API_KEY   clé de l'API Gemini (https://aistudio.google.com/apikey)
  GEMINI_MODELE    nom du modèle (facultatif ; sinon les modèles de MODELES_PAR_DEFAUT sont essayés)
Chaque valeur peut venir de settings.py, d'une variable d'environnement
ou du fichier .env à la racine du projet (voir .env.exemple).

Aucune donnée personnelle (e-mail, téléphone, date de naissance) n'est envoyée à l'API.
"""
import json
import os
import urllib.error
import urllib.request

from django.conf import settings

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{modele}:generateContent"
# Google retire régulièrement d'anciens modèles (erreur 404). On essaie ces modèles dans l'ordre :
# si l'un est introuvable (404), hors quota (429), surchargé (500, 503) ou trop lent, on passe au suivant.
MODELES_PAR_DEFAUT = ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-flash-lite-latest"]
DELAI_SECONDES = 30          # par modèle : au-delà, on essaie le modèle suivant
NB_MAX_ELEMENTS = 4          # points forts / faibles / conseils gardés au maximum
LONGUEUR_MAX = 400           # caractères par phrase gardés au maximum


MESSAGES_HTTP = {
    400: "Demande refusée par Gemini (code 400) : vérifiez GEMINI_API_KEY dans le fichier .env (et GEMINI_MODELE si vous l'avez défini).",
    403: "Clé API refusée (code 403) : vérifiez GEMINI_API_KEY dans le fichier .env.",
    404: "Modèle « {modele} » introuvable (code 404) : il a sans doute été retiré par Google.",
    429: "Quota gratuit de Gemini épuisé (code 429) : réessayez dans une minute.",
    500: "Erreur interne chez Google (code 500) : réessayez dans quelques instants.",
    503: "Serveurs Gemini surchargés (code 503) : réessayez dans quelques instants.",
}

# Avec ces codes, le problème vient du modèle ou des serveurs de Google, pas de la clé :
# on essaie le modèle suivant de la liste.
CODES_MODELE_SUIVANT = (404, 429, 500, 503)


class ErreurIA(Exception):
    """L'API n'a pas pu fournir un bilan utilisable."""


# ---------------------------------------------------------------------------
# 1. Configuration
# ---------------------------------------------------------------------------

def _lire_fichier_env():
    """Lit le fichier .env à la racine du projet (lignes CLE=valeur)."""
    valeurs = {}
    fichier = settings.BASE_DIR / ".env"
    if fichier.exists():
        for ligne in fichier.read_text(encoding="utf-8").splitlines():
            ligne = ligne.strip()
            if not ligne or ligne.startswith("#") or "=" not in ligne:
                continue
            cle, val = ligne.split("=", 1)
            valeurs[cle.strip()] = val.strip().strip('"').strip("'")
    return valeurs


def config(nom, defaut=""):
    """settings.py, puis variable d'environnement, puis fichier .env, puis valeur par défaut."""
    return getattr(settings, nom, None) or os.environ.get(nom) or _lire_fichier_env().get(nom) or defaut


def ia_configuree():
    return bool(config("GEMINI_API_KEY"))


# ---------------------------------------------------------------------------
# 2. Données envoyées à l'IA
# ---------------------------------------------------------------------------

def donnees_du_coach(coach, perf, evaluation, evolution):
    """Résumé chiffré du coach : uniquement des statistiques sportives, rien de personnel."""
    dom = evolution.get("domicile", {}) if evolution else {}
    ext = evolution.get("exterieur", {}) if evolution else {}
    return {
        "poste": coach.get_type_display() or "Entraîneur",
        "specialite": coach.get_specialite_display() or "Polyvalent",
        "a_une_equipe": coach.equipe_id is not None,
        # Assistant : les matchs sont ceux du club, le score ne dépend que de ses séances
        "resultats_collectifs_du_club": coach.equipe_id is None and perf.get("club") is not None,
        "score_sur_100": evaluation.get("score", 0),
        "rang": evaluation.get("rang", ""),
        "matchs_joues": perf.get("matchs_joues", 0),
        "victoires": perf.get("victoires", 0),
        "nuls": perf.get("nuls", 0),
        "defaites": perf.get("defaites", 0),
        "taux_victoire_pct": perf.get("taux_victoire", 0.0),
        "points_par_match": perf.get("points_par_match", 0.0),
        "buts_marques": perf.get("buts_pour", 0),
        "buts_encaisses": perf.get("buts_contre", 0),
        "forme_recente": "".join(m["issue"] for m in perf.get("forme_recente", [])),
        "seances_planifiees": perf.get("seances_coach_planifiees", 0),
        "seances_terminees": perf.get("seances_coach_terminees", 0),
        "effectif": perf.get("effectif_total", 0),
        "joueurs_blesses": perf.get("joueurs_blesses", 0),
        "disponibilite_effectif_pct": perf.get("taux_disponibilite", 0.0),
        "domicile": {k: dom.get(k, 0) for k in ("matchs", "victoires", "taux_victoire", "diff_buts")},
        "exterieur": {k: ext.get(k, 0) for k in ("matchs", "victoires", "taux_victoire", "diff_buts")},
        "tendance_score_6_mois": evolution.get("tendance", 0) if evolution else 0,
    }


CONSIGNE_SYSTEME = (
    "Tu es directeur technique d'un club de football tunisien. "
    "Tu rédiges le bilan d'un membre du staff pour la direction du club, en français, "
    "avec un ton professionnel, direct et bienveillant. "
    "Tu t'appuies uniquement sur les chiffres fournis : n'invente aucun match, aucun joueur, aucun chiffre. "
    "Si une donnée vaut 0 ou manque, dis-le simplement au lieu de supposer."
)


def construire_prompt(donnees):
    return (
        "Voici les statistiques du membre du staff (format JSON) :\n"
        f"{json.dumps(donnees, ensure_ascii=False, indent=2)}\n\n"
        "Réponds uniquement avec un objet JSON de cette forme :\n"
        "{\n"
        '  "resume": "2 phrases maximum qui résument la saison",\n'
        '  "points_forts": ["2 à 4 phrases courtes"],\n'
        '  "points_faibles": ["1 à 3 phrases courtes"],\n'
        '  "conseils": ["2 à 4 actions concrètes pour progresser"],\n'
        '  "objectif": "1 objectif chiffré pour le mois prochain"\n'
        "}"
    )


# ---------------------------------------------------------------------------
# 3. Appel de l'API Gemini
# ---------------------------------------------------------------------------

def appeler_gemini(prompt, consigne=CONSIGNE_SYSTEME):
    """Envoie le prompt (et la consigne de rôle) à Gemini et renvoie le texte de la réponse."""
    cle = config("GEMINI_API_KEY")
    if not cle:
        raise ErreurIA("GEMINI_API_KEY n'est pas définie.")

    corps = {
        "systemInstruction": {"parts": [{"text": consigne}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.4,                       # peu de fantaisie : on veut un bilan fiable
            "responseMimeType": "application/json",   # Gemini renvoie directement du JSON
        },
    }
    choisi = config("GEMINI_MODELE")
    modeles = [choisi] if choisi else MODELES_PAR_DEFAUT
    resultat, derniere_erreur = None, ""
    for modele in modeles:
        requete = urllib.request.Request(
            GEMINI_URL.format(modele=modele),
            data=json.dumps(corps).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": cle},
            method="POST",
        )
        try:
            with urllib.request.urlopen(requete, timeout=DELAI_SECONDES) as reponse:
                resultat = json.loads(reponse.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as err:
            if err.code in CODES_MODELE_SUIVANT:   # modèle retiré, quota épuisé ou serveur surchargé
                derniere_erreur = MESSAGES_HTTP.get(err.code, "").format(modele=modele)
                continue
            raise ErreurIA(MESSAGES_HTTP.get(err.code, f"L'API Gemini a refusé la demande (code {err.code}).")
                           .format(modele=modele)) from err
        except TimeoutError:                       # modèle trop lent : le suivant répondra peut-être
            derniere_erreur = "Gemini met trop de temps à répondre : réessayez dans quelques instants."
        except urllib.error.URLError as err:
            raise ErreurIA("L'API Gemini est injoignable (connexion Internet ?).") from err
    if resultat is None:
        raise ErreurIA(derniere_erreur or "Aucun modèle Gemini disponible.")

    try:
        return resultat["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError) as err:
        raise ErreurIA("Réponse de l'API Gemini inattendue.") from err


def _phrase(valeur):
    return str(valeur).strip()[:LONGUEUR_MAX]


def _liste(valeur):
    if not isinstance(valeur, list):
        return []
    return [_phrase(v) for v in valeur if str(v).strip()][:NB_MAX_ELEMENTS]


def lire_json(texte):
    """Lit le JSON renvoyé par l'IA (même s'il est entouré de ```json ... ```)."""
    texte = texte.strip()
    if texte.startswith("```"):                     # au cas où l'IA entoure le JSON de ```json
        texte = texte.strip("`").removeprefix("json").strip()
    try:
        brut = json.loads(texte)
    except json.JSONDecodeError as err:
        raise ErreurIA("L'IA n'a pas renvoyé un JSON valide.") from err
    if not isinstance(brut, dict):
        raise ErreurIA("L'IA n'a pas renvoyé un objet JSON.")
    return brut


def analyser_reponse(texte):
    """Transforme le texte JSON de l'IA en dictionnaire propre (contrôle de chaque champ)."""
    brut = lire_json(texte)
    bilan = {
        "resume": _phrase(brut.get("resume", "")),
        "points_forts": _liste(brut.get("points_forts")),
        "points_faibles": _liste(brut.get("points_faibles")),
        "conseils": _liste(brut.get("conseils")),
        "objectif": _phrase(brut.get("objectif", "")),
    }
    if not bilan["resume"]:
        raise ErreurIA("Le bilan de l'IA est vide.")
    return bilan


# ---------------------------------------------------------------------------
# 4. Bilan de secours (sans API)
# ---------------------------------------------------------------------------

def bilan_de_secours(d):
    """Bilan calculé par règles simples, utilisé si l'API n'est pas disponible."""
    forts, faibles, conseils = [], [], []

    if d["matchs_joues"]:
        if d["taux_victoire_pct"] >= 50:
            forts.append(f"Bon taux de victoire : {d['taux_victoire_pct']} % sur {d['matchs_joues']} matchs.")
        else:
            faibles.append(f"Taux de victoire de {d['taux_victoire_pct']} % : en dessous de la moyenne visée (50 %).")
            conseils.append("Analyser les défaites récentes en vidéo avec le staff pour repérer les erreurs répétées.")
        diff = d["buts_marques"] - d["buts_encaisses"]
        if d["buts_encaisses"] > d["buts_marques"]:
            faibles.append(f"Défense fragile : {d['buts_encaisses']} buts encaissés pour {d['buts_marques']} marqués.")
            conseils.append("Prévoir des séances dédiées au replacement défensif et aux coups de pied arrêtés.")
        elif diff > 0:
            forts.append(f"Différence de buts positive (+{diff}).")
        dom, ext = d["domicile"], d["exterieur"]
        if dom["matchs"] and ext["matchs"] and dom["taux_victoire"] - ext["taux_victoire"] >= 20:
            faibles.append("Résultats nettement moins bons à l'extérieur qu'à domicile.")
            conseils.append("Travailler la gestion des matchs à l'extérieur (bloc plus compact, transitions rapides).")
    else:
        faibles.append("Aucun match terminé : impossible de juger les résultats sportifs pour l'instant.")

    nb_seances = d["seances_planifiees"] + d["seances_terminees"]
    if nb_seances >= 5:
        forts.append(f"Activité régulière : {nb_seances} séances au planning.")
    else:
        faibles.append(f"Peu de séances enregistrées ({nb_seances}).")
        conseils.append("Planifier au moins 3 séances par semaine dans l'application.")

    if d["effectif"] and d["disponibilite_effectif_pct"] < 75:
        faibles.append(f"Seulement {d['disponibilite_effectif_pct']} % de l'effectif disponible.")
        conseils.append("Faire le point avec le préparateur physique sur la prévention des blessures.")

    if d["tendance_score_6_mois"] > 0:
        forts.append(f"Progression du score sur 6 mois (+{d['tendance_score_6_mois']} points).")

    if not forts:
        forts.append(
            "Aucun point fort net dans les chiffres actuels : la priorité est de stabiliser les résultats."
            if d["matchs_joues"]
            else "Profil encore récent : les premiers résultats permettront un bilan plus précis."
        )
    if not conseils:
        conseils.append("Garder la même méthode de travail et fixer un nouvel objectif plus ambitieux.")

    objectif = (
        f"Passer de {d['score_sur_100']} à {min(100, d['score_sur_100'] + 10)}/100 le mois prochain."
    )
    return {
        "resume": f"{d['poste']} classé « {d['rang']} » avec un score de {d['score_sur_100']}/100.",
        "points_forts": forts[:NB_MAX_ELEMENTS],
        "points_faibles": faibles[:NB_MAX_ELEMENTS],
        "conseils": conseils[:NB_MAX_ELEMENTS],
        "objectif": objectif,
    }


# ---------------------------------------------------------------------------
# 5. Point d'entrée utilisé par la vue
# ---------------------------------------------------------------------------

def generer_bilan(coach, perf, evaluation, evolution):
    """
    Renvoie (bilan, source, erreur) :
      source = "gemini" si l'IA a répondu, "secours" sinon ; erreur = message lisible ou "".
    """
    donnees = donnees_du_coach(coach, perf, evaluation, evolution)
    try:
        texte = appeler_gemini(construire_prompt(donnees))
        return analyser_reponse(texte), "gemini", ""
    except ErreurIA as err:
        return bilan_de_secours(donnees), "secours", str(err)
