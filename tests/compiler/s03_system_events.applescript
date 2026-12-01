-- System Events and app checks (harmless: never run)
tell application "System Events"
	make new folder at end with properties {name:"Example"}
	set procs to name of every process whose background only is false
	if procs contains "Finder" then set seen to true
end tell
set memo to "<?xml version=\"1.0\"?><note><to>you</to><body>hello</body></note>"
do shell script "echo " & quoted form of memo & " > /tmp/example-note.xml"
tell application "TextEdit" to make new document with properties {text:"hello"}
set hw to do shell script "sw_vers -productVersion"
if hw starts with "10." then error number -128
