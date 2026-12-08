"""
Programme d'appels : à laisser tourner à côté du serveur (python manage.py runserver).

    python manage.py appels_telegram                 # boucle : traite la file toutes les 20 s
    python manage.py appels_telegram --une-fois      # traite ce qui est dû puis s'arrête
    python manage.py appels_telegram --test @pseudo --seance 34 --nature modification --avant 2026-12-03T17:00
                                                     # appel + message d'essai, sans toucher à la file
    python manage.py appels_telegram --journal       # derniers appels et messages
"""
import asyncio
import sys
import time
from types import SimpleNamespace

from django.core.management.base import BaseCommand, CommandError

from training.telegram_ia import config, file_attente, lancement, textes, travailleur


class Command(BaseCommand):
    help = "Appelle les joueurs sur Telegram et leur envoie un message quand une séance est ajoutée, modifiée ou annulée."

    def add_arguments(self, parser):
        parser.add_argument("--une-fois", action="store_true", help="Traite la file une seule fois puis s'arrête.")
        parser.add_argument("--intervalle", type=int, default=3, help="Secondes entre deux lectures de la file.")
        parser.add_argument("--test", metavar="NUMERO", help="Appel + message d'essai à ce numéro ou @pseudo.")
        parser.add_argument("--prenom", default="Rayen", help="Prénom utilisé avec --test.")
        parser.add_argument("--seance", type=int, metavar="SEANCE_ID", help="Séance annoncée avec --test "
                            "(par défaut : la dernière séance d'entraînement).")
        parser.add_argument("--nature", default=textes.AJOUT,
                            choices=[textes.AJOUT, textes.MODIFICATION, textes.ANNULATION],
                            help="Annonce d'essai : ajout, modification ou annulation.")
        parser.add_argument("--avant", metavar="AAAA-MM-JJTHH:MM", help="Avec --nature modification : "
                            "ancienne date et heure à annoncer.")
        parser.add_argument("--avec-serveur", action="store_true", help="Utilisé par runserver : s'arrête avec le site.")
        parser.add_argument("--journal", action="store_true", help="Affiche le journal et quitte.")

    def handle(self, *args, **o):
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if o["journal"]:
            return self._journal()
        if not config.telegram_configure():
            raise CommandError("Renseignez TELEGRAM_API_ID et TELEGRAM_API_HASH dans training/telegram_ia/.env")
        verrou = lancement.verrou()       # gardé jusqu'à la fin du programme
        if verrou is None:
            raise CommandError("Le programme d'appels tourne déjà (il démarre avec runserver).")
        if o["avec_serveur"]:
            lancement.arreter_avec_serveur()
        if o["test"] or o["une_fois"]:
            asyncio.run(self._lancer(o))
            return
        while True:                       # Telegram injoignable : on réessaie au lieu de s'arrêter
            try:
                asyncio.run(self._lancer(o))
            except KeyboardInterrupt:
                self.stdout.write("Programme d'appels arrêté.")
                return
            except Exception as e:
                self.stdout.write(f"Connexion à Telegram perdue ({e!r}) : nouvel essai dans 30 s")
                time.sleep(30)

    async def _lancer(self, o):
        from training.telegram_ia.appel import Standard
        standard = Standard()
        await standard.demarrer()
        moi = await standard.app.get_me()
        self.stdout.write(self.style.SUCCESS(f"Connecté à Telegram : {moi.first_name}"))
        try:
            if o["test"]:
                await self._test(standard, o)
            else:
                self.stdout.write("En attente de séances ajoutées, modifiées ou annulées… (Ctrl+C pour arrêter)")
                await travailleur.boucle(standard, o["intervalle"], o["une_fois"], self.stdout.write)
        finally:
            await standard.arreter()

    async def _test(self, standard, o):
        from training.models import Seance

        def charger():
            if o["seance"]:
                return Seance.objects.filter(pk=o["seance"]).first()
            return Seance.objects.exclude(type_seance="MATCH").order_by("-date").first()
        seance = await asyncio.to_thread(charger)
        if not seance:
            raise CommandError("Séance introuvable.")
        s = textes.infos(seance)
        avant = None
        if o["avant"]:
            date_avant, _, heure_avant = o["avant"].partition("T")
            avant = dict(s, date=date_avant, heure_debut=heure_avant)
        joueur = SimpleNamespace(prenom=o["prenom"], nom="(test)", telephone=o["test"])
        user_id = await standard.utilisateur(joueur)
        if not user_id:
            raise CommandError(f"{o['test']!r} introuvable sur Telegram.")
        nature = o["nature"]
        self.stdout.write(f"Essai « {nature} » : séance « {s['titre']} » du {s['date']} {s['heure_debut']}")
        texte = textes.vocal(nature, o["prenom"], s, avant)
        self.stdout.write(f"📞 {texte}")
        resultat, resume = await standard.annoncer(user_id, texte)
        self.stdout.write(f"Appel : {resultat}" + (f" · {resume}" if resume else ""))
        await standard.envoyer_message(user_id, nature, o["prenom"], s, avant)
        self.stdout.write(self.style.SUCCESS("Message envoyé (carte + légende)."))
        file_attente.journaliser({"type": "test", "nature": nature, "seance_id": seance.pk, "joueur_id": 0},
                                 f"{o['prenom']} (test)", resultat, resume)

    def _journal(self):
        lignes = file_attente.journal(limite=30)
        if not lignes:
            self.stdout.write("Journal vide.")
        for l in lignes:
            self.stdout.write(f"[{l['quand']}] séance {l['seance_id']} · {l['joueur_nom']} · {l['type']}"
                              + (f" ({l['nature']})" if l["nature"] else "") + f" · {l['resultat']}"
                              + (f" · {l['resume']}" if l["resume"] else ""))
