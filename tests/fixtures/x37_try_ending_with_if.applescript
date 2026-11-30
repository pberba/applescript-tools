-- a try body that ends with an if: the if belongs to the try, not to on error
on check(r)
	try
		set n to count of r
		if n > 1 then
			log "many"
		end if
	on error errMsg
		log errMsg
	end try
	try
		set m to n + 1
		if m > 2 then
			log "big"
		else
			log "small"
		end if
	on error
		log "failed"
	end try
	try
		repeat with i in r
			if i is 2 then
				try
					log "two"
					if i > 1 then log "more"
				on error inner
					log inner
				end try
			end if
		end repeat
	on error outer number num
		log outer
	end try
end check

check({1, 2, 3})

