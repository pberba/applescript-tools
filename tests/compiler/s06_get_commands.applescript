-- commands whose names start with `get` (harmless: never run)
set f to POSIX file "/tmp/example.txt"
set a to get eof f
set b to (get eof of f)
set c to get eof POSIX file "/tmp/example.txt"
set v to get volume settings
set x to get a
get the clipboard
return {a, b, c, v, x}

