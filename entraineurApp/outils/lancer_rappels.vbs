' YALLA - lance l'envoi des rappels de seances SANS ouvrir de fenetre.
' Appele chaque minute par la tache planifiee Windows "YALLA rappels seances"
' (installee par installer_rappels.bat). Le dossier du projet est deduit de
' l'emplacement de ce fichier : <projet>\entraineurApp\outils\lancer_rappels.vbs
Set fso = CreateObject("Scripting.FileSystemObject")
racine = fso.GetParentFolderName(fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName)))
Set shell = CreateObject("WScript.Shell")
shell.CurrentDirectory = racine
' 0 = fenetre cachee ; True = attendre la fin avant de quitter
shell.Run "cmd /c uv run python manage.py envoyer_rappels_seances >> """ & racine & "\rappels.log"" 2>&1", 0, True
