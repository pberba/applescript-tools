-- terms a dictionary names under a command's code, and those from
-- data/term_overrides.json (harmless: only compiled, never run)
tell application "System Events"
	set c to connected of service 1 of network preferences
	set n to name of every folder action
	set e to enabled of folder action 1
	set f to folder actions enabled
end tell

on movieState(d)
	tell application "QuickTime Player" to return {playing of d, presenting of d}
end movieState

tell application "Finder"
	set u to URL of folder "tmp" of startup disk
	set z to zoomed of Finder window 1
	set m to format of startup disk is MSDOS format
	set v to toolbar visible of Finder window 1
end tell

on kindOf(x)
	if class of x is application then return "app"
	if class of x is real then return "number"
	return x as small integer
end kindOf

