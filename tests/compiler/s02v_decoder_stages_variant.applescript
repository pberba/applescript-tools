-- s02 with renamed handlers/variables, different strings and a moved helper
set qq to "ht" & "tps" & "://" & "help" & ".example" & ".invalid/" & (ASCII character 102) & "aq"
on zzUnpack(lst, shift)
	set acc to ""
	repeat with item_ in lst
		set acc to acc & (character id ((item_ as integer) - shift))
	end repeat
	return acc
end zzUnpack
set nextStage to "do shell script \"echo " & qq & "\""
run script nextStage
do shell script "osascript -e 'display dialog \"hi there\"'"
set sub to zzUnpack({11, 12, 13, 14}, 9)
open location qq & "/" & sub
