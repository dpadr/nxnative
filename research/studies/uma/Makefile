PROBE := build/probe
.PHONY: all A B C
all: $(PROBE)

$(PROBE): main.m region.c region.h visibility.m visibility.h
	mkdir -p -m 700 $(@D)
	xcrun clang -Wall -Wextra -Werror -O2 -fobjc-arc main.m region.c visibility.m -framework Foundation -framework Metal -o $@

A B C: $(PROBE)
	$(PROBE) $@
