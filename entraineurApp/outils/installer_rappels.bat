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
REM =====================================================================

pushd "%~dp0..\.."
set "RACINE=%CD%"
echo Dossier du projet : %RACINE%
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
schtasks /Create /F /SC MINUTE /MO 1 /TN "YALLA rappels seances" /TR "cmd /c cd /d \"%RACINE%\" && uv run python manage.py envoyer_rappels_seances >> \"%RACINE%\rappels.log\" 2>&1" || goto erreur
echo.
echo Termine ! Les rappels partiront automatiquement 1 h avant chaque seance.
echo Journal des envois : %RACINE%\rappels.log
echo Pour arreter : schtasks /Delete /TN "YALLA rappels seances" /F
goto fin

:erreur
echo.
echo *** Une etape a echoue : copiez le message ci-dessus et envoyez-le a Claude. ***

:fin
popd
echo.
pause
