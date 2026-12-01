-- shell commands, Finder paths and partly unknown values (harmless: never run)
set result to display dialog "Make a backup of your notes?" buttons {"Cancel", "OK"} default button "OK"
set username to (system attribute "USER")
set workDir to "/tmp/" & (random number from 1000 to 9999) & "/"
do shell script "mkdir -p " & quoted form of workDir
tell application "Finder"
	duplicate file "notes.txt" of folder "Documents" of home to folder (POSIX file workDir as text) with replacing
end tell
do shell script "zip -r -q /tmp/notes-backup.zip " & workDir
do shell script "echo " & quoted form of ("backup done for " & username)
open location "https://www.example.invalid/backup-help"
