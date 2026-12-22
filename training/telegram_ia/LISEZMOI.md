# Appels Telegram des séances

Quand le coach **ajoute**, **modifie** ou **annule** (supprime) une séance, chaque joueur convoqué :

1. **reçoit un appel Telegram à sens unique**, en derja tunisienne : la voix annonce la séance (date, heures, objectif, consignes du coach), répète la date, puis raccroche. Aucune question n'est posée au joueur.
   - séance ajoutée : « عندك تمرين … » ;
   - séance modifiée : « ثمة تبديل في التمرين … » (avec l'ancienne date si la date ou l'heure a changé) ;
   - séance annulée : appel court « التمرين متاع … تبطّل ».
2. **reçoit un message Telegram** juste après l'appel, même s'il n'a pas décroché : une carte aux couleurs YALLA (planifiée, modifiée ou annulée) avec le texte en derja en légende ;

S'il ne décroche pas ou s'il est occupé, un 2e appel part 30 minutes plus tard (le message, lui, est déjà parti).

## Outils (tous gratuits)

| Rôle | Outil |
|---|---|
| Appel et messages | Telegram, avec un compte utilisateur (un bot Telegram ne peut pas appeler) : **Kurigram** + **py-tgcalls** |
| Voix | `MOTEUR_TTS` : **Fish Audio S3 Pro** (`fish`, voix `VOIX_FISH`, vide = voix par défaut) ou **HeyGen** (`heygen`, voix « nadine »), modèles gratuits via OpenRouter ; sinon **edge-tts** (`microsoft`) : voix tunisienne `ar-TN-ReemNeural` pour la derja + `fr-FR-DeniseNeural` pour les mots français. En cas d'échec, la voix suivante prend le relais : Fish, puis HeyGen, puis Microsoft. Chaque voix peut avoir sa clé (`OPENROUTER_API_KEY_FISH`, `OPENROUTER_API_KEY_HEYGEN`), sinon `OPENROUTER_API_KEY`. |
| Carte YALLA | **Pillow** |

## Langue des appels

La date et l’heure sont dites en derja (lettres arabes). Les détails de la séance (programme, exercices, terrain, consigne du coach) sont des phrases entièrement françaises, lues en français par la même voix.

## Installation (une seule fois)

1. Sur <https://my.telegram.org>, menu « API development tools », créez une application et notez `api_id` et `api_hash`.
2. Copiez `training/telegram_ia/.env.exemple` en `training/telegram_ia/.env` et remplissez-le.
3. Connectez le compte qui passera les appels. Vous tapez vous-même le numéro, puis le code reçu dans Telegram :

   ```
   python manage.py telegram_connexion
   ```

`ffmpeg` (et `ffprobe`) doit être installé pour lire l'audio pendant l'appel.

## Comparer les voix

Le même appel d'exemple (derja + français) est généré par chaque moteur, avec le temps de génération :

```
python manage.py comparer_voix
python manage.py comparer_voix --moteurs fish heygen
python manage.py comparer_voix --texte "عسلامة Sami، Au programme : passes en triangle."
```

Les fichiers `heygen.mp3`, `fish.mp3` et `microsoft.mp3` sont dans `donnees/comparaison/`. Pour garder une voix,
mettez `MOTEUR_TTS=heygen`, `fish` ou `microsoft` dans le `.env`.

## Utilisation

Le programme d'appels démarre et s'arrête avec le site :

```
python manage.py runserver
```

Sa sortie est dans `donnees/programme_appels.log`. Pour le lancer seul (site arrêté) : `python manage.py appels_telegram`.

- Essai immédiat (appel + message), sans toucher à la file d'attente :

  ```
  python manage.py appels_telegram --test @pseudo --seance 34 --nature modification --avant 2026-12-03T17:00
  ```

  `--nature` : `ajout`, `modification` ou `annulation`.

- Journal des derniers appels et messages :

  ```
  python manage.py appels_telegram --journal
  ```

## Côté joueurs

- Le numéro saisi dans YALLA (champ téléphone) doit être celui de son compte Telegram (ou un `@pseudo`). Sans indicatif, `+216` est ajouté automatiquement (réglable avec `INDICATIF_PAYS`).
- Le numéro est ajouté aux contacts du compte du club. Si le joueur a réglé « Appels : personne » dans sa confidentialité Telegram, l'appel est refusé. Il reçoit quand même le message.
- Les joueurs doivent être **d'accord** pour recevoir ces appels.

## Fonctionnement technique

- Ajouter, modifier ou supprimer une séance met les appels en file d'attente (signaux Django, `signaux.py`). L'enregistrement n'est jamais ralenti.
- Une modification ne rappelle les joueurs que si la date, les heures, le titre, le terrain, l'objectif, les exercices ou la consigne du coach changent.
- Retirer un joueur de la convocation annule ce qui l'attendait encore. À la suppression d'une séance, un joueur dont l'appel d'annonce n'était pas encore parti n'est pas appelé.
- La file d'attente et le journal sont dans `donnees/appels.sqlite3`, séparés de `db.sqlite3` (aucune migration).
- Le dossier `donnees/` contient la session Telegram (équivalente à un mot de passe) : ne le partagez pas.
