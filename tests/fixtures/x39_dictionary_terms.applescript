-- terms named by an application's dictionary, and AppleScript's own classes
-- (harmless: only compiled, never run)
on logLine(theText, logPath)
	set fileRef to open for access file logPath with write permission
	write theText & return to file logPath starting at eof
	close access file logPath
	return fileRef
end logLine

tell application "Terminal"
	set theTab to selected tab of front window
	set custom title of theTab to "build"
	set title displays custom title of theTab to true
	set t to tty of theTab
	repeat with aTab in every tab of front window
		if selected of aTab then set t to tty of aTab
	end repeat
end tell

tell application "Mail"
	set n to count of every account
end tell

