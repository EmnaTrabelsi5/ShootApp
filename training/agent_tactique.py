"""
Agent « Tactique en 3D » : il transforme la tactique écrite par l'entraîneur en plan de jeu (JSON).

La boucle de l'agent : l'IA écrit un plan, le simulateur (tactique3d/tactique.js) le joue contre l'adversaire,
puis l'IA reçoit les problèmes trouvés et corrige son plan. Ici, le serveur ajoute la consigne et appelle le modèle ;
la clé reste sur le serveur.

Réglages dans training/telegram_ia/.env (modèle : .env.exemple) :
  OPENROUTER_API_KEY_TACTIQUE  clé de cet agent (sinon la clé commune OPENROUTER_API_KEY)
  MODELE_TACTIQUE              modèle utilisé
  MODELE_TACTIQUE_SECOURS      autre modèle, essayé si le premier ne répond pas (facultatif)
"""
import json
import logging
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .telegram_ia import config

log = logging.getLogger(__name__)

URL = "https://openrouter.ai/api/v1/chat/completions"
MODELE = "nvidia/nemotron-3-ultra-550b-a55b:free"
DELAI = 90                 # secondes par essai
MESSAGES_MAX = 8           # une demande et trois corrections au plus
TAILLE_MAX = 12000         # caractères par message

CONSIGNE = """Tu es l'adjoint tactique d'un entraîneur de football. Il écrit une tactique avec ses mots et tu la transformes en plan de jeu précis, joué ensuite en 3D par 11 joueurs contre 11 défenseurs. Respecte exactement son idée : les joueurs, les côtés, l'ordre des actions. Complète seulement ce qu'il n'a pas dit.

TERRAIN : zone = [x, y]. x va de 0 (notre but) à 100 (but adverse). y va de 0 (ligne de touche GAUCHE) à 100 (ligne de touche DROITE). Le centre est [50, 50]. Notre côté GAUCHE (joueurs 3 et 11) est donc y ≈ 10 à 20, notre côté DROIT (joueurs 2 et 7) est y ≈ 80 à 90. La surface adverse commence à x = 84, le point de penalty est [90, 50], la largeur du but va de y = 45 à y = 55.
NOTRE ÉQUIPE : 1 gardien, 2 latéral droit, 3 latéral gauche, 4 défenseur central droit, 5 défenseur central gauche, 6 milieu défensif, 7 ailier droit, 8 milieu relayeur droit, 9 avant-centre, 10 meneur gauche, 11 ailier gauche.
ADVERSAIRE : un 4-4-2 en zone qui coulisse vers le ballon, presse le porteur et marque. bas = il défend devant sa surface, median = au milieu, haut = il presse haut avec une ligne défensive proche du rond central.

ACTIONS possibles, dans l'ordre où elles se jouent :
- passe : joueur donne le ballon à vers, qui le reçoit dans zone. haute = true pour un ballon par-dessus la défense ou un renversement, sinon false (au sol).
- conduite : joueur avance avec le ballon jusqu'à zone, dans un espace libre. Un défenseur placé sur sa route peut lui prendre le ballon.
- dribble : joueur attaque un défenseur en un contre un, l'élimine et continue jusqu'à zone (8 à 20 m plus loin). À utiliser chaque fois que l'entraîneur parle de dribbler, éliminer, déborder ou provoquer. Il passe un défenseur, rarement deux.
- tikitaka : l'équipe garde le ballon avec des passes courtes et rapides en avançant vers zone. joueur commence, passes = nombre de passes (3 à 6), vers = le joueur qui finit avec le ballon dans zone. Les joueurs choisissent eux-mêmes le partenaire libre. À utiliser quand l'entraîneur parle de tiki-taka, une-deux, jeu court, possession ou passes rapides, même mal orthographié.
- centre : comme une passe haute, envoyée devant le but. Il part d'un couloir, avec x entre 78 et 95 : amène d'abord le ballon jusque-là.
- tir : joueur frappe au but. Toujours la dernière action. Un tir juste après un centre est repris directement ; tete = true pour une tête.
courses = déplacements sans ballon qui commencent en même temps que l'action (appel, dédoublement, joueur qui descend ou occupe l'axe).

OBÉISSANCE : joue exactement ce que l'entraîneur écrit, rien d'autre. N'ajoute jamais une passe, un centre ou un tiki-taka qu'il n'a pas demandé. S'il parle seulement de dribbler, le même joueur garde le ballon du début à la fin : fais 2 ou 3 étapes dribble de suite, sans aucune passe. Ajoute un tir seulement s'il parle de marquer, tirer, finir ou attaquer le but. S'il cite plusieurs actions, garde son ordre. Complète seulement les zones, les numéros et les courses sans ballon.
RÈGLES : le joueur qui agit est toujours celui qui a le ballon. Entre 1 et 6 étapes. Une passe au sol fait de 8 à 28 m, une passe haute de 22 à 45 m (100 en x = 105 m, 100 en y = 68 m). Au moment de la passe, celui qui la reçoit ne doit pas être derrière l'avant-dernier défenseur : il part d'une position en jeu et court vers zone. On ne passe pas à travers un défenseur : utilise les intervalles, les côtés libres ou une passe haute. Tir à moins de 18 m du but et bien en face. Dans texte, dis « le 6 », « le 9 » et ne parle ni du pied utilisé, ni du résultat du tir, ni d'une distance. Mets une ou deux courses utiles par étape. Réponds vite et court. depart donne seulement la position des joueurs importants quand l'action commence, écartés d'au moins 6 m ; les autres gardent leur place habituelle.

Réponds UNIQUEMENT avec un objet JSON, sans texte autour :
{"titre":"3 à 6 mots","adversaire":"bas|median|haut","depart":{"6":[38,50],"7":[62,86]},"etapes":[{"action":"passe","joueur":6,"vers":7,"zone":[62,88],"haute":true,"texte":"phrase courte en français simple qui dit ce qui se passe, 9 mots au plus","courses":[{"joueur":2,"zone":[75,95]}]},{"action":"tir","joueur":9,"tete":false,"texte":"…"}]}
Si le message de l'entraîneur ne parle pas d'une action de football, réponds {"refus":"une phrase qui lui demande une tactique"}."""


class ErreurAgent(Exception):
    """Message à montrer à l'entraîneur, avec le code HTTP de la réponse."""

    def __init__(self, message, statut=502):
        super().__init__(message)
        self.statut = statut


def valider(messages):
    """La conversation envoyée par la page : demande de l'entraîneur, plan de l'IA, correction demandée, etc."""
    if not isinstance(messages, list) or not 1 <= len(messages) <= MESSAGES_MAX:
        raise ErreurAgent("conversation invalide.", 400)
    propres = []
    for i, m in enumerate(messages):
        role = "assistant" if i % 2 else "user"
        contenu = m.get("content") if isinstance(m, dict) else None
        if not isinstance(contenu, str) or m.get("role") != role or not contenu.strip():
            raise ErreurAgent("conversation invalide.", 400)
        if len(contenu) > TAILLE_MAX:
            raise ErreurAgent("ta tactique est trop longue, raccourcis-la.", 400)
        propres.append({"role": role, "content": contenu})
    if propres[-1]["role"] != "user":
        raise ErreurAgent("conversation invalide.", 400)
    return propres


def modeles():
    liste = [config.get("MODELE_TACTIQUE", MODELE), config.get("MODELE_TACTIQUE_SECOURS")]
    return [m for i, m in enumerate(liste) if m and m not in liste[:i]]


def _appeler(cle, modele, messages):
    corps = {"model": modele, "messages": messages, "temperature": 0.3, "max_tokens": 9000,
             "reasoning": {"effort": "low"}}
    req = Request(URL, data=json.dumps(corps).encode(), method="POST", headers={
        "Authorization": f"Bearer {cle}", "Content-Type": "application/json"})
    with urlopen(req, timeout=DELAI) as r:
        choix = json.loads(r.read()).get("choices") or [{}]
    return (choix[0].get("message") or {}).get("content") or ""


def repondre(messages):
    """Texte de l'IA. Essaie chaque modèle avec chaque clé ; lève ErreurAgent si rien ne répond."""
    messages = valider(messages)
    cles = config.openrouter_cles("tactique")
    if not cles:
        raise ErreurAgent("l'agent n'a pas de clé. Ajoute OPENROUTER_API_KEY_TACTIQUE dans "
                          "training/telegram_ia/.env, ou choisis un exemple.", 503)
    conversation = [{"role": "system", "content": CONSIGNE}, *messages]
    statut = None
    for modele in modeles():
        for cle in cles:
            try:
                texte = _appeler(cle, modele, conversation)
                if texte.strip():
                    return texte
                log.warning("Agent tactique : réponse vide de %s", modele)
            except HTTPError as e:
                statut = e.code
                log.warning("Agent tactique : %s a répondu %s", modele, e.code)
            except (URLError, TimeoutError, OSError, ValueError) as e:
                log.warning("Agent tactique : %s injoignable (%s)", modele, type(e).__name__)
    if statut == 429:
        raise ErreurAgent("trop de demandes à l'IA gratuite. Attends une minute, puis réessaie.", 429)
    if statut in (401, 403):
        raise ErreurAgent("la clé OpenRouter est refusée. Vérifie-la dans training/telegram_ia/.env.")
    if statut == 402:
        raise ErreurAgent("le crédit OpenRouter est épuisé.")
    raise ErreurAgent("l'IA ne répond pas. Réessaie, ou choisis un exemple.")
