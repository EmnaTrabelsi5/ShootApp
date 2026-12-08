"""
Boucle du programme d'appels : lit la file d'attente et, pour chaque tâche arrivée à échéance,
    • « appel »         : appelle le joueur (séance ajoutée ou modifiée), puis lui envoie le message
    • « annulation »    : appel court « la séance est annulée », puis le message
Tout est noté dans le journal (file_attente.journal).
"""
import asyncio
import json
import logging
from datetime import datetime

from . import file_attente as fa
from . import textes

log = logging.getLogger(__name__)


def _charger(tache):
    """Séance + joueur depuis la base YALLA (lecture seule)."""
    from joueurApp.models import Joueur
    from training.models import Seance
    seance = Seance.objects.filter(pk=tache["seance_id"]).first()
    joueur = Joueur.objects.filter(pk=tache["joueur_id"]).first()
    return seance, joueur


async def traiter(standard, tache, sortie=print):
    seance, joueur = await asyncio.to_thread(_charger, tache)
    infos = json.loads(tache.get("infos") or "{}")
    if tache["type"] == fa.ANNULATION:              # la séance n'existe plus : ses infos sont dans la tâche
        s = infos["seance"]
        debut = datetime.fromisoformat(f"{s['date']} {s['heure_debut'] or '09:00'}")
        if joueur is None:
            fa.marquer(tache["id"], fa.ANNULE)
            return "annulé (joueur supprimé)"
    else:
        if seance is None or joueur is None or (tache["joueur_id"] not in (seance.joueurs_ids or [])):
            fa.marquer(tache["id"], fa.ANNULE)
            return "annulé (séance supprimée ou joueur retiré)"
        s = textes.infos(seance)
        debut = fa.debut_seance(seance)
    if debut <= datetime.now():
        fa.marquer(tache["id"], fa.ANNULE)
        return "annulé (séance passée)"

    nom = f"{joueur.prenom} {joueur.nom}"
    nature = tache.get("nature") or textes.AJOUT
    avant = infos.get("avant")
    annonce = textes.vocal(nature, joueur.prenom, s, avant)
    voix_prete = asyncio.create_task(standard.preparer(annonce))
    try:
        user_id = await standard.utilisateur(joueur)
    except Exception as e:
        user_id = None
        log.warning("Recherche Telegram impossible pour %s : %s", nom, e)
    if not user_id:
        voix_prete.cancel()
        fa.marquer(tache["id"], fa.ECHEC)
        fa.journaliser(tache, nom, "pas_de_telegram", resume=f"numéro {joueur.telephone} introuvable sur Telegram")
        return f"{nom} : pas de compte Telegram pour ce numéro"

    await asyncio.gather(voix_prete, return_exceptions=True)
    sortie(f"📞 {datetime.now():%H:%M:%S} Appel de {nom} ({nature})…")
    resultat, resume = await standard.annoncer(user_id, annonce)
    premier_essai = tache["tentatives"] < 1
    if premier_essai:                               # le message part dès le 1er essai, décroché ou non
        await standard.envoyer_message(user_id, nature, joueur.prenom, s, avant)
    if resultat in ("pas_de_reponse", "occupe") and premier_essai:
        fa.reporter(tache["id"], 30)               # 2e appel dans 30 min
        fa.journaliser(tache, nom, resultat, resume="message envoyé, nouvel appel dans 30 min")
        return f"{nom} : {resultat}, message envoyé, nouvel appel dans 30 min"
    if resultat == "connexion_impossible" and tache["tentatives"] < 4:   # 3 appels au maximum (+2 par essai)
        fa.reporter(tache["id"], 2)
        fa.journaliser(tache, nom, resultat, resume="Telegram n'a pas établi l'appel, nouvel essai dans 2 min")
        return f"{nom} : Telegram n'a pas établi l'appel, nouvel essai dans 2 min"
    if tache["type"] == fa.APPEL:
        fa.annonce_faite(tache["id"], s)            # gardé comme « avant » d'une future modification
    else:
        fa.marquer(tache["id"], fa.FAIT)
    fa.journaliser(tache, nom, resultat, resume)
    return f"{nom} : {resultat}" + (f" · {resume}" if resume else "")


async def boucle(standard, intervalle=3, une_fois=False, sortie=print):
    fa.reprendre_interrompus()
    while True:
        for tache in fa.a_traiter():
            fa.marquer(tache["id"], fa.EN_COURS)
            try:
                sortie("  " + await traiter(standard, tache, sortie))
            except Exception as e:
                log.exception("Tâche %s en échec", tache["id"])
                fa.marquer(tache["id"], fa.ECHEC)
                fa.journaliser(tache, "", "erreur", resume=str(e)[:200])
                sortie(f"  ⚠ tâche {tache['id']} en échec : {e}")
        if une_fois:
            return
        await asyncio.sleep(intervalle)
