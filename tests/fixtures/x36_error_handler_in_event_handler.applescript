on run
	try
		set x to 1 / 0
	on error
		set x to 0
	end try
	try
		set y to item 3 of {1}
	on error msg
		set y to msg
	end try
	return {x, y}
end run

on adding folder items to theFolder after receiving theItems
	try
		set n to count of theItems
	on error
		set n to 0
	end try
	return n
end adding folder items to

