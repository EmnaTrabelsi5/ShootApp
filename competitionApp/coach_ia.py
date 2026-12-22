"""Coach tactique IA : propose une équipe pour le prochain match, puis en discute avec l'entraîneur.

Les étapes :
1. Dossier rassemble la fiche de l'adversaire et nos joueurs (adversaire.py). Chaque joueur reçoit
   un code (J1, J2…) : aucun nom de joueur n'est envoyé à Gemini.
2. Gemini répond en JSON : dispositif, 11 titulaires, banc, plan de jeu.
3. Python vérifie tout (joueurs disponibles, postes du dispositif, un vrai gardien…). Si c'est faux,
   on redemande une fois à Gemini en lui expliquant son erreur.
4. Si Gemini échoue encore : proposition_de_secours choisit les joueurs avec des règles simples.
5. La proposition et la conversation sont enregistrées (ConversationTactique).
"""
import http.client
import json
import re
import unicodedata

from django.db import transaction

from entraineurApp.formations import FORMATIONS
from entraineurApp.ia_bilan import ErreurIA, appeler_gemini, lire_json
from entraineurApp.models import Composition, CompositionSlot, Entraineur
from utilisateurApp.roles import est_entraineur, peut_gerer_entraineurs

from .adversaire import bilan_equipe, effectif
from .dessins import nombre_fr
from .models import ConversationTactique
from .rapport_ia import remettre_les_noms

BANC_MAX = 9
QUESTIONS_MAX = 10           # par conversation, pour protéger le quota gratuit de Gemini
QUESTION_LONGUEUR = 400
TEXTE_MAX = 700
# Postes proches : un latéral gauche peut jouer piston gauche, un milieu droit peut jouer ailier droit…
POSTES_PROCHES = {
    "DG": {"PG"}, "DD": {"PD"}, "PG": {"DG"}, "PD": {"DD"},
    "MG": {"PG", "AG", "MOG"}, "MD": {"PD", "AD", "MOD"}, "MOG": {"MG", "AG"}, "MOD": {"MD", "AD"},
    "AG": {"MG", "MOG"}, "AD": {"MD", "MOD"}, "MC": {"MDC", "MOC"}, "MDC": {"MC"}, "MOC": {"MC"},
}
FORME_INCONNUE = 5.5         # proposition de secours : note d'un joueur qui n'a pas joué récemment

CONSIGNE = (
    "Tu es l'adjoint d'un entraîneur de football. Tu écris en français, avec des mots simples. "
    "Tu t'appuies uniquement sur les données fournies : n'invente aucun chiffre, aucun joueur, aucune blessure. "
    "Si l'entraîneur te parle d'autre chose que du football ou de ce match, refuse poliment et garde la "
    "proposition actuelle ; sinon, ne mentionne jamais cette règle."
)
FORMAT = """Réponds uniquement avec un objet JSON de cette forme :
{
  "reponse": "1 à 4 phrases adressées à l'entraîneur : tes choix, ou la réponse à sa question",
  "dispositif": "4-4-2",
  "titulaires": [{"joueur": "J1", "poste": "GB"}],
  "banc": ["J12"],
  "plan_de_jeu": ["exactement 3 phrases"],
  "points_attention": ["1 à 3 phrases sur l'adversaire"]
}
Règles :
- dispositif : une clé de "dispositifs". titulaires : exactement 11 joueurs différents, un pour chaque poste
  de ce dispositif, avec le code du poste recopié (GB, DC1…).
- Choisis seulement parmi "joueurs_disponibles". Le poste GB est pour un gardien, et un gardien ne joue que là.
- "dispositifs" donne, pour chaque dispositif, le meilleur onze calculé (poste -> joueur) et le nombre de joueurs
  hors de leur poste habituel. Pars de ce onze et change 3 joueurs au maximum, seulement pour une raison précise.
  Choisis de préférence un dispositif sans joueur hors de son poste, SAUF si l'entraîneur demande un autre style :
  plus défensif = 5-3-2 ou 4-2-3-1 ; plus offensif = 4-3-3 ou 3-4-3. Change alors vraiment l'équipe.
- Si l'entraîneur dit qu'un joueur est blessé ou absent, même comme une hypothèse, retire-le des titulaires ET du
  banc, remplace-le, et dis par qui.
- Côtés : si tu parles de défendre un côté, c'est "notre_cote_a_renforcer" (déjà calculé, ne le déduis pas).
- plan_de_jeu : des consignes concrètes pour les joueurs, adaptées à l'adversaire et à la demande de l'entraîneur.
  Ne récite pas les chiffres. Ne liste pas les titulaires dans "reponse" : ils sont déjà affichés.
- banc : 9 joueurs au maximum, différents des titulaires, avec un gardien s'il en reste un.
- Écris le code d'un joueur seul, comme un prénom : « J4 marque ». Ne l'explique pas.
- Écris les nombres à la française : 2,06 et 44 %. xG = buts qu'une équipe marque en moyenne avec ses occasions."""


class PreparationImpossible(Exception):
    """Pas assez de joueurs pour faire une équipe."""


def equipes_preparables(user, match):
    """Équipes que cet utilisateur peut préparer : la sienne pour un entraîneur, les deux pour
    l'admin et le président (mêmes droits que l'éditeur de composition)."""
    equipes = [match.equipe_domicile, match.equipe_exterieur]
    if peut_gerer_entraineurs(user):
        return equipes
    if est_entraineur(user):
        club = Entraineur.objects.filter(pk=user.pk).values_list("equipe_id", flat=True).first()
        return [e for e in equipes if e.pk == club]
    return []


# ---------------------------------------------------------------------------
# 1. Le dossier du match
# ---------------------------------------------------------------------------

def simplifier(texte):
    """Minuscules sans accents, en gardant EXACTEMENT la même longueur (on remplace ensuite par position)."""
    return "".join(unicodedata.normalize("NFD", c)[0].lower()[0] for c in texte)


def cote_en_face(cote):
    """Le côté gauche de l'adversaire est en face de notre côté droit, et inversement."""
    return {"gauche": "droit", "droit": "gauche"}.get(cote)


class Dossier:
    """Tout ce qu'il faut pour préparer un match : fiches des équipes, joueurs et leurs codes."""

    def __init__(self, match, equipe):
        self.match, self.equipe = match, equipe
        self.a_domicile = match.equipe_domicile_id == equipe.pk
        self.adversaire = match.equipe_exterieur if self.a_domicile else match.equipe_domicile
        self.fiche_adversaire = bilan_equipe(self.adversaire, match)
        self.notre_fiche = bilan_equipe(equipe, match)
        self.joueurs = effectif(equipe, match)
        self.par_id = {j["id"]: j for j in self.joueurs}
        self.disponibles = {j["id"]: j for j in self.joueurs if not j["absence"]}

        # Codes : nos joueurs d'abord, puis ceux de l'adversaire (cités dans sa fiche ou par l'entraîneur)
        self.noms, self.codes = {}, {}
        for j in self.joueurs:
            self.codes[j["id"]] = self.ajouter(j["nom"])
        self.ids = {code: pk for pk, code in self.codes.items()}
        connus = [f"{p} {n}".strip() for p, n in self.adversaire.joueurs.order_by("pk").values_list("prenom", "nom")]
        connus += [j["nom"] for j in self.fiche_adversaire["dangereux"]]
        self.codes_adverses = {nom: self.ajouter(nom) for nom in dict.fromkeys(connus)}

    def ajouter(self, nom):
        code = f"J{len(self.noms) + 1}"
        self.noms[code] = nom
        return code

    def pourquoi_impossible(self):
        """Message si on ne peut pas former une équipe, sinon une chaîne vide."""
        if len(self.disponibles) < 11:
            return f"{self.equipe.nom} n'a que {len(self.disponibles)} joueur(s) disponible(s) : il en faut 11."
        if not any(j["poste"] == "GB" for j in self.disponibles.values()):
            return f"{self.equipe.nom} n'a aucun gardien disponible."
        return ""

    def cacher_les_noms(self, texte):
        """« Et si Vardy est blessé ? » -> « Et si J4 est blessé ? ». Sans tenir compte des accents
        ni des majuscules. Un nom porté par deux joueurs devient « J4 ou J9 »."""
        mots = {}
        for code, nom in self.noms.items():
            for morceau in {nom, *nom.split()}:
                if len(morceau) >= 4:
                    mots.setdefault(simplifier(morceau), []).append(code)
        if not mots:
            return texte
        # Le nom complet d'abord : « Jamie Vardy » ne doit pas devenir « J4 J4 »
        choix = "|".join(re.escape(m) for m in sorted(mots, key=len, reverse=True))
        morceaux, position = [], 0
        for trouve in re.finditer(rf"(?<!\w)(?:{choix})(?!\w)", simplifier(texte)):
            morceaux += [texte[position:trouve.start()], " ou ".join(dict.fromkeys(mots[trouve.group()]))]
            position = trouve.end()
        return "".join(morceaux) + texte[position:]

    def onze_calcule(self, dispositif):
        """Le meilleur onze selon nos règles : l'IA part de là au lieu de tout deviner."""
        postes = {s["poste_code"]: s["label"] for s in FORMATIONS[dispositif]["slots"]}
        resultat = choisir_onze(self.disponibles, dispositif)
        if resultat is None:
            return {"onze": dict.fromkeys(postes)}
        return {
            "onze": {t["poste"]: self.codes[t["joueur_id"]] for t in resultat[1]},
            "joueurs_hors_poste": sum(postes[t["poste"]] not in self.par_id[t["joueur_id"]]["postes"] for t in resultat[1]),
        }

    def donnees(self):
        """Le dictionnaire envoyé à Gemini : des chiffres, des noms de clubs et des codes de joueurs."""
        def fiche(bilan):
            return {
                "club": bilan["nom"],
                "derniers_resultats_du_plus_recent": [f"{r['lettre']} {r['pour']}-{r['contre']} ({r['lieu']})" for r in bilan["forme"]],
                "buts_marques_par_match": bilan["buts_pour"], "buts_encaisses_par_match": bilan["buts_contre"],
                "xg_par_match": bilan["xg_pour"], "xg_concedes_par_match": bilan["xg_contre"],
                "note_moyenne_sur_10": bilan["note"],
                "zones_d_attaque_pct": bilan["cotes"]["parts"] if bilan["cotes"] else None,
            }
        cotes = self.fiche_adversaire["cotes"]
        return {
            "notre_equipe": {**fiche(self.notre_fiche), "joue_a": "domicile" if self.a_domicile else "extérieur"},
            "adversaire": {**fiche(self.fiche_adversaire), "joueurs_dangereux": [
                {"joueur": self.codes_adverses[j["nom"]], "xg_total": j["xg"], "passes_avant_un_tir": j["passes"]}
                for j in self.fiche_adversaire["dangereux"]],
                "attaque_surtout_par_son_cote": cotes["prefere"] if cotes else None,
                "notre_cote_a_renforcer": cote_en_face(cotes["prefere"]) if cotes else None},
            "joueurs_disponibles": [{
                "joueur": self.codes[j["id"]], "poste": j["poste_texte"], "postes_habituels": j["postes"],
                "forme": j["forme"], "minutes_5_derniers_matchs": j["minutes"], "minutes_7_derniers_jours": j["charge"],
            } for j in self.disponibles.values()],
            "joueurs_absents": [self.codes[j["id"]] for j in self.joueurs if j["absence"]],
            "dispositifs": {nom: self.onze_calcule(nom) for nom in FORMATIONS},
        }


# ---------------------------------------------------------------------------
# 2. Vérifier une proposition
# ---------------------------------------------------------------------------

def verifier_equipe(proposition, disponibles):
    """Contrôle le dispositif, les 11 titulaires et le banc. Renvoie l'erreur, ou "" si tout va bien.
    Utilisé pour la réponse de l'IA ET avant de créer la composition (un joueur a pu se blesser)."""
    formation = FORMATIONS.get(proposition["dispositif"])
    if formation is None:
        return "Le dispositif n'existe pas."
    titulaires = {t["joueur_id"]: t["poste"] for t in proposition["titulaires"]}
    attendus = sorted(s["poste_code"] for s in formation["slots"])
    if len(titulaires) != 11 or sorted(t["poste"] for t in proposition["titulaires"]) != attendus:
        return f"Il faut 11 joueurs différents, un pour chacun des postes : {', '.join(attendus)}."
    tous = [*titulaires, *proposition["banc"]]
    if len(set(tous)) != len(tous):
        return "Un joueur est choisi deux fois."
    if len(proposition["banc"]) > BANC_MAX:
        return f"Le banc ne peut pas dépasser {BANC_MAX} joueurs."
    if any(pk not in disponibles for pk in tous):
        return "Un joueur choisi n'est pas disponible."
    if any((disponibles[pk]["poste"] == "GB") != (poste == "GB") for pk, poste in titulaires.items()):
        return "Le poste GB est réservé à un gardien, et un gardien ne joue que là."
    return ""


def sait_jouer(j, poste):
    """Le joueur a-t-il le profil du poste : poste habituel, poste proche, ou même famille
    (défense, milieu, attaque) ?"""
    return (j["poste"] == poste["famille"] or poste["label"] in j["postes"]
            or bool(POSTES_PROCHES.get(poste["label"], set()) & set(j["postes"])))


def hors_de_leur_role(titulaires, dispositif, joueurs):
    """Titulaires qui n'ont pas le profil de leur poste. Exemple : un milieu offensif en défense centrale."""
    postes = {s["poste_code"]: s for s in FORMATIONS[dispositif]["slots"]}
    return [t for t in titulaires if not sait_jouer(joueurs[t["joueur_id"]], postes[t["poste"]])]


def lire_proposition(brut, dossier):
    """(réponse à l'entraîneur, proposition) à partir du JSON de l'IA. Lève ErreurIA si c'est faux."""
    def texte(valeur):
        if not isinstance(valeur, str) or not valeur.strip():
            raise ErreurIA("Un texte manque dans la réponse.")
        propre = remettre_les_noms(valeur.strip(), dossier.noms)
        if len(propre) > TEXTE_MAX:
            raise ErreurIA("Un texte est trop long.")
        return re.sub(r"(?<![\d.])(\d+)\.(\d+)(?![\d.])", r"\1,\2", propre)          # 2.06 -> 2,06

    def phrases(cle, minimum):
        valeur = brut.get(cle)
        if not isinstance(valeur, list) or not minimum <= len(valeur) <= 3:
            raise ErreurIA(f"« {cle} » doit être une liste de {minimum} à 3 phrases.")
        return [texte(v) for v in valeur]

    titulaires, banc = brut.get("titulaires"), brut.get("banc")
    if not isinstance(titulaires, list) or not isinstance(banc, list) or not all(isinstance(t, dict) for t in titulaires):
        raise ErreurIA("« titulaires » et « banc » doivent être des listes.")
    proposition = {
        "dispositif": str(brut.get("dispositif")),
        "titulaires": [{"joueur_id": dossier.ids.get(str(t.get("joueur"))), "poste": str(t.get("poste"))} for t in titulaires],
        "banc": [dossier.ids.get(str(code)) for code in banc],
    }
    erreur = verifier_equipe(proposition, dossier.disponibles)
    if erreur:
        raise ErreurIA(erreur)
    # L'IA ne doit pas faire pire que nos règles : on compare avec le onze calculé du même dispositif
    dispositif = proposition["dispositif"]
    mal_places = hors_de_leur_role(proposition["titulaires"], dispositif, dossier.disponibles)
    calcule = choisir_onze(dossier.disponibles, dispositif)
    if calcule and len(mal_places) > len(hors_de_leur_role(calcule[1], dispositif, dossier.disponibles)):
        details = ", ".join(f"{dossier.codes[t['joueur_id']]} en {t['poste']}" for t in mal_places)
        raise ErreurIA(f"Joueurs placés hors de leur rôle : {details}. Pars du onze calculé de ce dispositif.")
    proposition["plan_de_jeu"] = phrases("plan_de_jeu", 3)
    proposition["points_attention"] = phrases("points_attention", 1)
    return texte(brut.get("reponse")), proposition


# ---------------------------------------------------------------------------
# 3. Demander à Gemini
# ---------------------------------------------------------------------------

def demander_a_gemini(dossier, conversation=None, question=""):
    """(réponse, proposition) vérifiées. Lève ErreurIA si Gemini ne répond pas, ou se trompe deux fois."""
    parties = ["Données (JSON) :", json.dumps(dossier.donnees(), ensure_ascii=False)]
    if conversation:
        actuelle = conversation.proposition
        parties += ["Proposition actuelle :", json.dumps({
            "dispositif": actuelle["dispositif"],
            "titulaires": [{"joueur": dossier.codes.get(t["joueur_id"]), "poste": t["poste"]} for t in actuelle["titulaires"]],
            "banc": [dossier.codes.get(pk) for pk in actuelle["banc"]],
            "plan_de_jeu": [dossier.cacher_les_noms(p) for p in actuelle["plan_de_jeu"]],
        }, ensure_ascii=False), "Conversation :"]
        parties += [f"{'Entraîneur' if m['auteur'] == 'entraineur' else 'Toi'} : {dossier.cacher_les_noms(m['texte'])}"
                    for m in conversation.messages]
        parties += [f"Entraîneur : {dossier.cacher_les_noms(question)}",
                    "Réponds à ce dernier message. Donne toujours la proposition complète, modifiée seulement si c'est utile."]
    prompt = "\n".join([*parties, "", FORMAT])

    correction = ""
    for essai in (1, 2):
        try:
            reponse = appeler_gemini(prompt + correction, CONSIGNE)
        except (OSError, ValueError, http.client.HTTPException) as err:
            raise ErreurIA("L'API Gemini n'a pas répondu correctement.") from err
        try:
            return lire_proposition(lire_json(reponse), dossier)
        except ErreurIA as err:
            if essai == 2:
                raison = re.sub(r"J\d+", lambda code: dossier.noms.get(code.group(), "?"), str(err))
                raise ErreurIA(f"La proposition de l'IA n'était pas valable : {raison}") from err
            correction = f"\n\nTa réponse précédente était refusée : {err} Corrige et renvoie le JSON complet."


# ---------------------------------------------------------------------------
# 4. Proposition de secours (sans IA)
# ---------------------------------------------------------------------------

def convenance(j, poste):
    """Points d'un joueur à un poste : sa forme, son temps de jeu, et surtout ses habitudes."""
    if (j["poste"] == "GB") != (poste["poste_code"] == "GB"):
        return -1000                         # le but pour un gardien, et un gardien seulement dans le but
    if poste["label"] in j["postes"]:
        habitude = 3 if j["postes"][0] == poste["label"] else 2
    elif POSTES_PROCHES.get(poste["label"], set()) & set(j["postes"]):
        habitude = 1
    else:
        # Sans le profil : même un joueur noté 10 ne doit pas passer devant un vrai défenseur
        habitude = 0 if sait_jouer(j, poste) else -10
    return (j["forme"] or FORME_INCONNUE) + 2 * j["minutes"] / 450 + habitude


def choisir_onze(disponibles, dispositif):
    """(total des points, titulaires), ou None s'il manque des joueurs de champ.
    On place d'abord le meilleur joueur libre à chaque poste, puis on échange deux joueurs tant que
    l'équipe y gagne (sinon un milieu pris trop tôt manquerait à un autre poste)."""
    postes = FORMATIONS[dispositif]["slots"]
    libres, onze = list(disponibles.values()), []
    for poste in postes:
        choisi = max(libres, key=lambda j: convenance(j, poste))
        if convenance(choisi, poste) <= -900:
            return None
        onze.append(choisi)
        libres.remove(choisi)

    progres = True
    while progres:
        progres = False
        for i, poste in enumerate(postes):
            for k in range(i + 1, len(postes)):              # échanger deux titulaires
                avant = convenance(onze[i], poste) + convenance(onze[k], postes[k])
                apres = convenance(onze[k], poste) + convenance(onze[i], postes[k])
                if apres > avant + 0.001:
                    onze[i], onze[k], progres = onze[k], onze[i], True
            for n, remplacant in enumerate(libres):          # faire entrer un remplaçant
                if convenance(remplacant, poste) > convenance(onze[i], poste) + 0.001:
                    onze[i], libres[n], progres = remplacant, onze[i], True
    return (sum(convenance(j, p) for j, p in zip(onze, postes)),
            [{"joueur_id": j["id"], "poste": p["poste_code"]} for j, p in zip(onze, postes)])


def proposition_de_secours(dossier):
    """Les joueurs les plus en forme à leur poste, dans le dispositif qui leur convient le mieux."""
    essais = {nom: choisir_onze(dossier.disponibles, nom) for nom in FORMATIONS}
    essais = {nom: resultat for nom, resultat in essais.items() if resultat}
    if not essais:
        raise PreparationImpossible("Pas assez de joueurs de champ disponibles.")
    dispositif = max(essais, key=lambda nom: essais[nom][0])
    titulaires = essais[dispositif][1]
    pris = {t["joueur_id"] for t in titulaires}
    restants = [j for j in dossier.disponibles.values() if j["id"] not in pris]
    gardiens = [j for j in restants if j["poste"] == "GB"][:1]
    banc = gardiens + [j for j in restants if j["poste"] != "GB"]

    fiche, plan, attention = dossier.fiche_adversaire, [], []
    cote = fiche["cotes"]["prefere"] if fiche["cotes"] else None
    if fiche["xg_contre"] is not None and fiche["xg_contre"] >= 1.3:
        plan.append(f"Attaquer souvent : {fiche['nom']} laisse {nombre_fr(fiche['xg_contre'])} xG par match à ses adversaires.")
    else:
        plan.append("Construire avec patience et choisir les bons moments pour attaquer.")
    if cote:
        plan.append(f"Renforcer notre côté {cote_en_face(cote)}, en face de son côté préféré.")
        attention.append(f"{fiche['nom']} attaque surtout par son côté {cote}.")
    else:
        plan.append("Rester compacts : l'adversaire peut attaquer des deux côtés.")
    plan.append("Garder un marquage serré sur ses joueurs les plus dangereux.")
    if fiche["dangereux"]:
        attention.append("Joueurs à surveiller : " + ", ".join(j["nom"] for j in fiche["dangereux"]) + ".")
    if fiche["xg_pour"] is not None:
        attention.append(f"{fiche['nom']} se crée {nombre_fr(fiche['xg_pour'])} xG par match.")
    return ("Voici les joueurs les plus en forme à leur poste habituel, choisis par des règles simples.", {
        "dispositif": dispositif, "titulaires": titulaires, "banc": [j["id"] for j in banc[:BANC_MAX]],
        "plan_de_jeu": plan, "points_attention": attention or ["Peu d'informations sur cet adversaire."],
    })


# ---------------------------------------------------------------------------
# 5. Les fonctions utilisées par la page
# ---------------------------------------------------------------------------

def proposer(dossier, utilisateur):
    """Nouvelle proposition = nouvelle conversation. Renvoie (conversation, erreur de l'IA ou "")."""
    impossible = dossier.pourquoi_impossible()
    if impossible:
        raise PreparationImpossible(impossible)
    erreur, source = "", ConversationTactique.Source.GEMINI
    try:
        reponse, proposition = demander_a_gemini(dossier)
    except ErreurIA as err:
        erreur, source = str(err), ConversationTactique.Source.SECOURS
        reponse, proposition = proposition_de_secours(dossier)
    return ConversationTactique.objects.create(
        match=dossier.match, equipe=dossier.equipe, auteur=utilisateur, source=source,
        proposition=proposition, messages=[{"auteur": "ia", "texte": reponse}],
    ), erreur


def discuter(dossier, conversation, question):
    """Envoie un message à l'IA et enregistre sa réponse. Lève ErreurIA si elle ne répond pas :
    la conversation et la proposition restent alors comme avant."""
    reponse, proposition = demander_a_gemini(dossier, conversation, question)
    if proposition != conversation.proposition:
        conversation.composition = None      # le brouillon déjà créé ne correspond plus
    conversation.messages = [*conversation.messages, {"auteur": "entraineur", "texte": question},
                             {"auteur": "ia", "texte": reponse}]
    conversation.proposition = proposition
    conversation.source = ConversationTactique.Source.GEMINI
    conversation.save()


def ouvrir_brouillon(conversation, dossier, utilisateur):
    """Crée la composition en BROUILLON (module Compositions) et la renvoie.
    Un deuxième clic rouvre le même brouillon. Lève PreparationImpossible si un joueur n'est plus disponible."""
    existante = conversation.composition
    if existante and existante.deleted_at is None:
        return existante
    proposition = conversation.proposition
    erreur = verifier_equipe(proposition, dossier.disponibles)
    if erreur:
        raise PreparationImpossible(f"{erreur} Demandez une nouvelle proposition.")
    consignes = "\n".join(["Plan de jeu :", *proposition["plan_de_jeu"],
                           "", "Points d'attention :", *proposition["points_attention"]])
    with transaction.atomic():
        composition = Composition.objects.create(
            nom=f"{conversation.match.equipe_domicile.nom} – {conversation.match.equipe_exterieur.nom} (coach IA)"[:120],
            equipe=conversation.equipe, match=conversation.match, cree_par=utilisateur,
            entraineur=Entraineur.objects.filter(pk=utilisateur.pk).first(),
            dispositif=proposition["dispositif"], statut=Composition.Statut.BROUILLON,
            consignes=consignes, notes_tactiques=consignes,
        )
        CompositionSlot.objects.bulk_create(
            [CompositionSlot(composition=composition, joueur_id=t["joueur_id"], poste_code=t["poste"])
             for t in proposition["titulaires"]]
            + [CompositionSlot(composition=composition, joueur_id=pk, poste_code=f"BANC_{n}", est_titulaire=False, ordre_banc=n)
               for n, pk in enumerate(proposition["banc"], 1)])
        conversation.composition = composition
        conversation.save()
    return composition


def dessiner_equipe(proposition, dossier):
    """Positions des 11 titulaires sur le terrain (120 x 80, attaque vers la droite) et banc."""
    places = {s["poste_code"]: s for s in FORMATIONS[proposition["dispositif"]]["slots"]}

    def fiche(pk):
        j = dossier.par_id.get(pk)
        if j is None:
            return {"nom": "Joueur parti du club", "nom_court": "?", "numero": None, "absence": "Plus dans l'effectif"}
        return {**j, "nom_court": j["nom"].split()[-1]}
    return {
        "titulaires": [{
            **fiche(t["joueur_id"]), "poste_choisi": places[t["poste"]]["label"],
            # Le terrain de formations.py est vertical, en % : on le couche vers la droite
            "x": round((100 - places[t["poste"]]["y"]) * 1.2, 1), "y": round(places[t["poste"]]["x"] * 0.8, 1),
        } for t in proposition["titulaires"]],
        "banc": [fiche(pk) for pk in proposition["banc"]],
    }
