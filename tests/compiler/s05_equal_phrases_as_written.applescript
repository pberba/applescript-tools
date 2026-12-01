-- the ways to write "equal" and "not equal" (harmless: never run)
set x to "a"
set out to {}
if x is not equal "" then set end of out to 1
if x is equal "a" then set end of out to 2
if x is not equal to "" then set end of out to 3
if x isn't equal "" then set end of out to 4
if x isn't equal to "" then set end of out to 5
if x does not equal "" then set end of out to 6
if x doesn't equal "" then set end of out to 7
if x equals "a" then set end of out to 8
repeat
	if x is not equal "" then exit repeat
end repeat
return out
