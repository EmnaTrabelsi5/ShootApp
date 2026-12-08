"""
Standard Telegram : appelle le joueur, lui lit l'annonce (sens unique), raccroche, puis envoie le message
(carte YALLA + texte en légende). Fonctionne avec un compte Telegram (pas un bot : les bots ne peuvent pas appeler).

    Kurigram (client Telegram) + py-tgcalls (appels vocaux) + edge-tts / HeyGen (voix) + Pillow (carte)
"""
import asyncio
import logging
import re
import time

from . import config, textes, voix

log = logging.getLogger(__name__)

SONNERIE = 45            # secondes de sonnerie avant « pas de réponse »


def normaliser_numero(numero, indicatif=None):
    """« 22 123 456 » → « +21622123456 » ; « 0033 6… » → « +336… »."""
    indicatif = indicatif or config.indicatif_pays()
    n = re.sub(r"[^\d+]", "", numero or "")
    if not n:
        return ""
    if n.startswith("00"):
        n = "+" + n[2:]
    if not n.startswith("+"):
        n = indicatif + n.lstrip("0")
    return n


class Standard:
    """Une seule connexion Telegram, qui passe les appels un par un."""

    def __init__(self):
        from pyrogram import Client
        from pyrogram.session import Session
        # Telegram répond parfois lentement : 2 s par défaut, la connexion échouait au démarrage
        Session.START_TIMEOUT, Session.WAIT_TIMEOUT = 15, 60
        from pytgcalls import PyTgCalls, filters
        from pytgcalls.types import ChatUpdate

        self.app = Client(config.session(), api_id=config.api_id(), api_hash=config.api_hash())
        self.calls = PyTgCalls(self.app)
        self.raccroches = set()
        self.connus = {}              # numéro → compte Telegram, pour ne pas le rechercher à chaque appel

        @self.calls.on_update(filters.chat_update(ChatUpdate.Status.DISCARDED_CALL | ChatUpdate.Status.LEFT_CALL))
        async def _raccroche(_, u):
            self.raccroches.add(u.chat_id)

    async def demarrer(self):
        await self.calls.start()

    async def arreter(self):
        try:
            await self.app.stop()
        except Exception:
            pass

    # ------------------------------------------------------------------ joueur Telegram
    async def utilisateur(self, joueur):
        cle = (joueur.telephone or "").strip()
        if cle not in self.connus:
            trouve = await self._chercher(joueur)
            if not trouve:
                return None
            self.connus[cle] = trouve
        return self.connus[cle]

    async def preparer(self, texte):
        """Prépare la voix à l'avance, pendant la recherche du joueur."""
        await voix.synthese(texte)

    async def _chercher(self, joueur):
        """Ajoute le numéro du joueur aux contacts (sinon Telegram refuse souvent l'appel) et renvoie son id."""
        from pyrogram.types import InputPhoneContact
        brut = (joueur.telephone or "").strip()
        if brut.startswith("@"):                             # nom d'utilisateur Telegram (@pseudo)
            u = await self.app.get_users(brut)
            return u.id if u else None
        numero = normaliser_numero(brut)
        if not numero:
            return None
        r = await self.app.import_contacts([InputPhoneContact(numero, joueur.prenom or "", joueur.nom or "")])
        users = getattr(r, "users", None) or []
        if users:
            return users[0].id
        # Telegram limite la recherche par numéro (« retry_contacts ») ou le joueur cache son numéro :
        # on le cherche parmi les conversations récentes (s'il a déjà écrit au compte du club).
        chiffres = numero.lstrip("+")
        from pyrogram.enums import ChatType
        prives = [d.chat.id async for d in self.app.get_dialogs(limit=200) if d.chat.type == ChatType.PRIVATE]
        for u in (await self.app.get_users(prives) if prives else []):
            if (u.phone_number or "").lstrip("+") == chiffres:
                return u.id
        return None

    # ------------------------------------------------------------------ message
    async def envoyer_message(self, user_id, nature, prenom, s, avant=None):
        """Carte YALLA en photo + texte en derja en légende (texte seul si la carte ne peut pas être dessinée)."""
        texte = textes.message(nature, prenom, s, avant)
        try:
            from . import carte
            image = await asyncio.to_thread(carte.generer, s, nature, prenom, avant)
            await self.app.send_photo(user_id, str(image), caption=texte[:1024])
        except Exception:
            log.exception("Carte impossible : envoi du texte seul")
            await self.app.send_message(user_id, texte)

    # ------------------------------------------------------------------ appel à sens unique
    async def annoncer(self, user_id, texte):
        """
        Appelle, lit l'annonce en entier puis raccroche.
        Renvoie (resultat, resume) ; resultat : « repondu », « pas_de_reponse », « refuse », « occupe »
        ou « connexion_impossible » (décroché, mais Telegram n'a pas établi la liaison audio).
        """
        from ntgcalls import TelegramServerError
        from pytgcalls.exceptions import CallBusy, CallDeclined, CallDiscarded, TimedOutAnswer
        from pytgcalls.types import CallConfig, MediaStream

        audio = await voix.synthese(texte)
        self.raccroches.discard(user_id)
        try:
            # Fait sonner le téléphone ; rend la main quand le joueur décroche
            await self.calls.play(user_id, MediaStream(str(audio), video_flags=MediaStream.Flags.IGNORE),
                                  CallConfig(timeout=SONNERIE))
        except TimedOutAnswer:
            return "pas_de_reponse", ""
        except CallDeclined:
            return "refuse", ""
        except (CallBusy, CallDiscarded):
            return "occupe", ""
        except TelegramServerError:
            try:
                await self.calls.leave_call(user_id)       # libère la ligne côté joueur
            except Exception:
                pass
            return "connexion_impossible", ""
        try:
            fin = time.monotonic() + voix.duree_audio(audio) + 1.0
            while time.monotonic() < fin and user_id not in self.raccroches:
                await asyncio.sleep(0.2)
        finally:
            try:
                await self.calls.leave_call(user_id)
            except Exception:
                pass
        return "repondu", ("a raccroché avant la fin" if user_id in self.raccroches else "annonce écoutée en entier")
