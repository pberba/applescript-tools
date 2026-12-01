-- string obfuscation techniques with harmless payloads (never run; domains are .invalid)
property K : 7

on shift(codes, n)
	set out to ""
	repeat with c in codes
		set out to out & (character id ((c as integer) - n))
	end repeat
	return out
end shift

on unrot(codes, n)
	set chars to {}
	repeat with i from 1 to count of codes
		set end of chars to character id (((item i of codes) - n + 256) mod 256)
	end repeat
	set AppleScript's text item delimiters to ""
	set s to chars as text
	return s
end unrot

on flip(s)
	return (reverse of characters of s) as text
end flip

on twice(s)
	return flip(flip(s))
end twice

set sh to (ASCII character 100) & (ASCII character 111) & " " & "sh" & "ell" & " scr" & "ipt"
set cmd to shift({108, 106, 111, 118, 39, 111, 108, 115, 115, 118, 39, 109, 121, 118, 116, 39, 122, 123, 104, 110, 108, 39, 123, 126, 118}, K)
run script sh & " " & quote & cmd & quote
set workDir to unrot({247, 60, 53, 56, 247, 45, 64, 41, 53, 56, 52, 45, 245, 46, 55, 52, 44, 45, 58}, 200)
set docs to flip("scod/dilavni.elpmaxe.www//:sptth")
set AppleScript's text item delimiters to "|"
set parts to text items of "zip|-r|-q"
set AppleScript's text item delimiters to " "
set zipCmd to (parts as text) & " /tmp/example.zip " & workDir
do shell script zipCmd
do shell script "mkdir -p " & workDir
set who to do shell script "whoami"
do shell script "echo hello " & who
open location docs
set secret to string id {104, 105, 100, 100, 101, 110}
if twice("abc") is "abc" then set marker to "ok"
