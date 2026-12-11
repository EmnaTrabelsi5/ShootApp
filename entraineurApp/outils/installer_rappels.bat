@echo off
chcp 65001 >nul
setlocal
REM =====================================================================
REM  YALLA - Installation des rappels e-mail des seances (API Brevo)
REM  Double-cliquez sur ce fichier. Il :
REM    1. enregistre votre cle API Brevo et l'adresse d'expediteur
REM    2. applique les migrations
REM    3. lance les tests entraineurApp + utilisateurApp
REM    4. fait une simulation d'envoi
REM    5. planifie l'envoi automatique chaque minute (Planificateur Windows)
REM
REM  A relancer sur CHAQUE PC (la tache planifiee n'est pas dans Git) et
REM  apres chaque deplacement ou renommage du dossier du projet.
REM  ATTENTION : un seul PC de l'equipe doit avoir la tache active, sinon
REM  les joueurs recoivent le rappel en double (une base par PC).
REM =====================================================================

pushd "%~dp0..\.."
set "RACINE=%CD%"
echo Dossier du projet : %RACINE%
echo.

REM Tache deja installee ? On verifie qu'elle vise bien CE dossier.
REM (pas de blocs entre parentheses : le chemin "yalla (software)" les casserait)
schtasks /Query /TN "YALLA rappels seances" >nul 2>&1
if errorlevel 1 goto tache_absente
schtasks /Query /TN "YALLA rappels seances" /V /FO LIST | findstr /I /C:"%RACINE%" >nul
if errorlevel 1 goto tache_ailleurs
echo Tache deja installee pour ce dossier : elle va etre mise a jour.
goto tache_ok
:tache_absente
echo Aucune tache de rappels sur ce PC : elle va etre creee.
goto tache_ok
:tache_ailleurs
echo [!] Une tache existe deja mais vise un AUTRE dossier - ancien nom ou ancien emplacement.
echo     Elle va etre remplacee par une tache qui vise : "%RACINE%"
:tache_ok
echo.

echo === 1/5  Configuration Brevo ===
if defined BREVO_API_KEY (
  echo Cle API deja configuree.
) else (
  set /p "CLE=Collez votre cle API Brevo puis Entree : "
  call setx BREVO_API_KEY "%%CLE%%" >nul
  call set "BREVO_API_KEY=%%CLE%%"
)
if defined BREVO_SENDER_EMAIL (
  echo Expediteur deja configure : %BREVO_SENDER_EMAIL%
) else (
  set /p "EXP=Adresse d'expediteur validee dans Brevo : "
  call setx BREVO_SENDER_EMAIL "%%EXP%%" >nul
  call set "BREVO_SENDER_EMAIL=%%EXP%%"
)
echo.

echo === 2/5  Migrations ===
uv run python manage.py migrate || goto erreur
echo.

echo === 3/5  Tests ===
uv run python manage.py test entraineurApp utilisateurApp || goto erreur
echo.

echo === 4/5  Simulation d'envoi (aucun e-mail envoye) ===
uv run python manage.py envoyer_rappels_seances --dry-run || goto erreur
echo.

echo === 5/5  Planification chaque minute ===
REM La tache lance un petit script VBS qui execute la commande fenetre CACHEE
REM (sinon une invite de commande s'ouvre et se ferme toutes les minutes).
schtasks /Create /F /SC MINUTE /MO 1 /TN "YALLA rappels seances" /TR "wscript.exe \"%RACINE%\entraineurApp\outils\lancer_rappels.vbs\"" || goto erreur
REM Par defaut Windows ne lance pas la tache sur batterie : on l'autorise (PC portable).
powershell -NoProfile -Command "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5); Set-ScheduledTask -TaskName 'YALLA rappels seances' -Settings $s | Out-Null" || goto erreur
echo.
echo Termine ! Les rappels partiront automatiquement 1 h avant chaque seance.
echo Journal des envois : %RACINE%\rappels.log
echo Pour arreter : schtasks /Delete /TN "YALLA rappels seances" /F
echo.
echo [!] Un seul PC de l'equipe doit garder cette tache active, sinon les
echo     joueurs recoivent chaque rappel en double. Sur les autres PC :
echo     schtasks /Delete /TN "YALLA rappels seances" /F
goto fin

:erreur
echo.
echo *** Une etape a echoue : copiez le message ci-dessus et envoyez-le a Claude. ***

:fin
popd
echo.
pause
