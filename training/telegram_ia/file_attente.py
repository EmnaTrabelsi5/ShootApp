"""
File d'attente des appels et messages Telegram + journal.

Stockée dans un petit fichier SQLite séparé (training/telegram_ia/donnees/appels.sqlite3) :
la base principale de YALLA (db.sqlite3) n'est pas modifiée et aucune migration n'est nécessaire.
Le serveur web y écrit (séance ajoutée, modifiée, supprimée), le programme d'appels y lit
(python manage.py appels_telegram).

Types de tâches :
    • « appel »         appel vocal + message, nature « ajout » ou « modification »
    • « annulation »    appel vocal court + message : la séance est annulée
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta

from . import config, textes

APPEL, ANNULATION = "appel", "annulation"
EN_ATTENTE, EN_COURS, FAIT, ECHEC, ANNULE = "en_attente", "en_cours", "fait", "echec", "annule"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS taches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL, seance_id INTEGER NOT NULL, joueur_id INTEGER NOT NULL,
    echeance TEXT NOT NULL, statut TEXT NOT NULL DEFAULT 'en_attente',
    signature TEXT NOT NULL DEFAULT '', tentatives INTEGER NOT NULL DEFAULT 0,
    nature TEXT NOT NULL DEFAULT 'ajout', infos TEXT NOT NULL DEFAULT '{}',
    cree_le TEXT NOT NULL, maj_le TEXT NOT NULL,
    UNIQUE(type, seance_id, joueur_id)
);
CREATE TABLE IF NOT EXISTS journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tache_id INTEGER, type TEXT, nature TEXT, seance_id INTEGER, joueur_id INTEGER, joueur_nom TEXT,
    quand TEXT NOT NULL, resultat TEXT, resume TEXT
);
"""

_chemin = None   # remplaçable dans les tests


def chemin():
    if _chemin:
        return _chemin
    config.DONNEES.mkdir(exist_ok=True)
    return str(config.DONNEES / "appels.sqlite3")


@contextmanager
def connexion():
    c = sqlite3.connect(chemin(), timeout=10)
    c.row_factory = sqlite3.Row
    try:
        c.executescript(_SCHEMA)
        yield c
        c.commit()
    finally:
        c.close()


def _maintenant():
    return datetime.now().replace(microsecond=0)


def _iso(dt):
    return dt.replace(microsecond=0).isoformat(sep=" ")


def debut_seance(seance):
    return datetime.combine(seance.date, seance.heure_debut or datetime.min.time().replace(hour=9))


def signature(s):
    """Ce qui, s'il change, mérite de reprévenir le joueur (s : textes.infos)."""
    return "|".join([s["date"], s["heure_debut"], s["heure_fin"], s["titre"], s["terrain"], s["objectif"],
                     ",".join(s.get("exercices") or []), s.get("consignes") or ""])


def _inserer(c, type_, seance_id, joueur_id, echeance, sig, nature, infos, maintenant):
    c.execute("INSERT OR REPLACE INTO taches (type, seance_id, joueur_id, echeance, statut, signature, nature, "
              "infos, cree_le, maj_le) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
              (type_, seance_id, joueur_id, _iso(echeance), EN_ATTENTE, sig, nature, infos,
               _iso(maintenant), _iso(maintenant)))


def _upsert_appel(c, seance_id, joueur_id, s, maintenant):
    """Appel immédiat : « ajout » la 1re fois, « modification » si le joueur avait déjà été prévenu."""
    sig = signature(s)
    ligne = c.execute("SELECT * FROM taches WHERE type=? AND seance_id=? AND joueur_id=?",
                      (APPEL, seance_id, joueur_id)).fetchone()
    if ligne is None:
        _inserer(c, APPEL, seance_id, joueur_id, maintenant, sig, textes.AJOUT, "{}", maintenant)
        return True
    annonce = json.loads(ligne["infos"] or "{}").get("annonce") if ligne["statut"] == FAIT else None
    inchangee = not textes.a_annoncer(s, annonce) if annonce else ligne["signature"] == sig
    if inchangee and ligne["statut"] != ANNULE:
        return False                                  # rien d'important n'a changé : pas de 2e appel
    if ligne["statut"] == FAIT:                       # déjà prévenu : on annonce la modification
        nature, infos = textes.MODIFICATION, json.dumps(
            {"avant": json.loads(ligne["infos"] or "{}").get("annonce")}, ensure_ascii=False)
    elif ligne["statut"] in (EN_ATTENTE, EN_COURS):   # pas encore prévenu : même annonce, infos à jour
        nature, infos = ligne["nature"], ligne["infos"]
    else:                                             # échec / annulé : on repart d'une annonce simple
        nature, infos = textes.AJOUT, "{}"
    c.execute("UPDATE taches SET echeance=?, statut=?, signature=?, nature=?, infos=?, tentatives=0, maj_le=? "
              "WHERE id=?", (_iso(maintenant), EN_ATTENTE, sig, nature, infos, _iso(maintenant), ligne["id"]))
    return True


def planifier(seance, joueurs, maintenant=None):
    """
    Séance ajoutée ou modifiée : met en file l'appel immédiat (et le message) pour chaque joueur
    convoqué ayant un téléphone. joueurs : objets (id, telephone). Renvoie le nombre de tâches créées ou relancées.
    """
    maintenant = maintenant or _maintenant()
    if debut_seance(seance) <= maintenant:
        return 0
    s = textes.infos(seance)
    ids = {j.id for j in joueurs if (getattr(j, "telephone", "") or "").strip()}
    n = 0
    with connexion() as c:
        for i in ids:
            n += _upsert_appel(c, seance.pk, i, s, maintenant)
        # joueurs retirés de la convocation : on annule ce qui n'est pas encore fait
        place = ",".join("?" * len(ids)) or "NULL"
        c.execute(f"UPDATE taches SET statut=?, maj_le=? WHERE seance_id=? AND statut=? AND joueur_id NOT IN ({place})",
                  (ANNULE, _iso(maintenant), seance.pk, EN_ATTENTE, *ids))
    return n


def annuler_seance(seance_id):
    """Plus personne à prévenir (séance passée en match, convocation vidée) : on retire ce qui attend."""
    with connexion() as c:
        c.execute("UPDATE taches SET statut=?, maj_le=? WHERE seance_id=? AND statut=?",
                  (ANNULE, _iso(_maintenant()), seance_id, EN_ATTENTE))


def seance_supprimee(seance, joueurs, maintenant=None):
    """
    Séance supprimée (annulée) : les tâches en attente sont retirées, et chaque joueur convoqué reçoit
    l'appel et le message d'annulation — sauf celui dont l'appel d'annonce n'était pas encore parti
    (il n'a jamais entendu parler de la séance). Les infos de la séance sont gardées dans la tâche.
    """
    maintenant = maintenant or _maintenant()
    ids = {j.id for j in joueurs if (getattr(j, "telephone", "") or "").strip()}
    with connexion() as c:
        pas_encore_appeles = {r["joueur_id"] for r in c.execute(
            "SELECT joueur_id FROM taches WHERE type=? AND seance_id=? AND statut=?", (APPEL, seance.pk, EN_ATTENTE))}
        c.execute("UPDATE taches SET statut=?, maj_le=? WHERE seance_id=? AND statut=?",
                  (ANNULE, _iso(maintenant), seance.pk, EN_ATTENTE))
        if debut_seance(seance) <= maintenant:
            return 0
        infos = json.dumps({"seance": textes.infos(seance)}, ensure_ascii=False)
        a_prevenir = ids - pas_encore_appeles
        for i in a_prevenir:
            _inserer(c, ANNULATION, seance.pk, i, maintenant, "", textes.ANNULATION, infos, maintenant)
    return len(a_prevenir)


def a_traiter(maintenant=None, limite=20):
    maintenant = maintenant or _maintenant()
    with connexion() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM taches WHERE statut=? AND echeance<=? ORDER BY echeance, id LIMIT ?",
            (EN_ATTENTE, _iso(maintenant), limite))]


def reprendre_interrompus():
    """Programme arrêté en plein appel : l'appel est remis en attente."""
    with connexion() as c:
        c.execute("UPDATE taches SET statut=?, maj_le=? WHERE statut=?", (EN_ATTENTE, _iso(_maintenant()), EN_COURS))


def marquer(tache_id, statut):
    with connexion() as c:
        c.execute("UPDATE taches SET statut=?, tentatives=tentatives+1, maj_le=? WHERE id=?",
                  (statut, _iso(_maintenant()), tache_id))


def annonce_faite(tache_id, s):
    """
    Garde ce qui a été annoncé au joueur : sert de « avant » si la séance est modifiée ensuite.
    Si la séance a été modifiée pendant l'appel, la tâche reste en attente pour annoncer la modification.
    """
    with connexion() as c:
        ligne = c.execute("SELECT signature FROM taches WHERE id=?", (tache_id,)).fetchone()
        if ligne is not None and ligne["signature"] != signature(s):
            c.execute("UPDATE taches SET statut=?, nature=?, infos=?, maj_le=? WHERE id=?",
                      (EN_ATTENTE, textes.MODIFICATION, json.dumps({"avant": s}, ensure_ascii=False),
                       _iso(_maintenant()), tache_id))
            return
        c.execute("UPDATE taches SET statut=?, infos=?, tentatives=tentatives+1, maj_le=? WHERE id=?",
                  (FAIT, json.dumps({"annonce": s}, ensure_ascii=False), _iso(_maintenant()), tache_id))


def reporter(tache_id, minutes):
    with connexion() as c:
        c.execute("UPDATE taches SET statut=?, echeance=?, tentatives=tentatives+1, maj_le=? WHERE id=?",
                  (EN_ATTENTE, _iso(_maintenant() + timedelta(minutes=minutes)), _iso(_maintenant()), tache_id))


def journaliser(tache, joueur_nom, resultat, resume=""):
    with connexion() as c:
        c.execute("INSERT INTO journal (tache_id, type, nature, seance_id, joueur_id, joueur_nom, quand, resultat, "
                  "resume) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (tache.get("id"), tache.get("type"), tache.get("nature"), tache.get("seance_id"),
                   tache.get("joueur_id"), joueur_nom, _iso(_maintenant()), resultat, resume))


def journal(seance_id=None, limite=50):
    with connexion() as c:
        if seance_id is None:
            rows = c.execute("SELECT * FROM journal ORDER BY id DESC LIMIT ?", (limite,))
        else:
            rows = c.execute("SELECT * FROM journal WHERE seance_id=? ORDER BY id DESC LIMIT ?", (seance_id, limite))
        return [dict(r) for r in rows]


def taches(seance_id):
    with connexion() as c:
        return [dict(r) for r in c.execute("SELECT * FROM taches WHERE seance_id=? ORDER BY type, joueur_id",
                                           (seance_id,))]
