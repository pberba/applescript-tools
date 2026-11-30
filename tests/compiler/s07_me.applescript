-- `me` outside a tell: as a value, a container and an argument
on run
	set a to me
	set b to name of me
	set c to (path to me) as text
	show(me)
	return {a, b, c}
end run

on show(x)
	log (class of x)
end show

