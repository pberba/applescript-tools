-- a decoder handler, string building and nested stages (harmless: never run)
on decode(codes, k)
	set out to ""
	repeat with c in codes
		set out to out & (character id ((c as integer) - k))
	end repeat
	return out
end decode
set u to "ht" & "tps" & "://" & "www" & ".example" & ".invalid/" & (ASCII character 100) & "ocs"
set stage to "do shell script \"echo " & u & "\""
run script stage
do shell script "osascript -e 'display dialog \"hello\"'"
set page to decode({103, 114, 102, 118}, 3)
open location u & "/" & page
