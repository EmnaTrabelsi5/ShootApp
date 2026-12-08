"""
Démarrage automatique du programme d'appels avec « python manage.py runserver ».

Il tourne à côté du site et s'arrête avec lui. Rien n'est lancé si les clés Telegram (.env) ou la connexion
du compte (telegram_connexion) manquent. Sortie : donnees/programme_appels.log
"""
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

from . import config

PORT_VERROU = 47811        # un seul programme d'appels à la fois (une session Telegram ne se partage pas)
_processus = None          # gardé : sa fermeture arrête le programme


def verrou():
    """Réserve le programme d'appels ; None s'il tourne déjà."""
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", PORT_VERROU))
        s.listen(1)
        return s
    except OSError:
        s.close()
        return None


def demarrer_avec_serveur():
    """Appelé au démarrage de Django : une seule fois, dans le processus principal de runserver."""
    global _processus
    if sys.argv[1:2] != ["runserver"] or os.environ.get("RUN_MAIN") == "true":
        return
    if not config.telegram_configure() or not Path(config.session() + ".session").exists():
        return
    from django.conf import settings
    with open(config.DONNEES / "programme_appels.log", "ab") as journal:
        _processus = subprocess.Popen(
            [sys.executable, str(Path(settings.BASE_DIR) / "manage.py"), "appels_telegram", "--avec-serveur"],
            stdin=subprocess.PIPE, stdout=journal, stderr=journal, cwd=str(settings.BASE_DIR),
            env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def arreter_avec_serveur():
    """Dans le programme d'appels : s'arrête dès que le site est fermé (l'entrée standard se ferme)."""
    def surveiller():
        sys.stdin.buffer.read()
        os._exit(0)
    threading.Thread(target=surveiller, daemon=True).start()
