# mtlshim (T-341): make builds mtlshim.dylib; make test builds tests/t_mtlshim and checks the shim's output on it (needs an Apple GPU with Metal 4).
OUT ?= build
CFLAGS = -arch arm64 -O2 -Wall -Wno-unused-function -mmacosx-version-min=26.0
FW = -framework Foundation -framework Metal

all: $(OUT)/mtlshim.dylib

$(OUT)/mtlshim.dylib: mtlshim.m
	@mkdir -p $(OUT)
	xcrun clang $(CFLAGS) -fno-objc-arc -dynamiclib -o $@ $< $(FW)

$(OUT)/t_mtlshim: tests/t_mtlshim.m
	@mkdir -p $(OUT)
	xcrun clang $(CFLAGS) -fobjc-arc -o $@ $< $(FW)

test: $(OUT)/mtlshim.dylib $(OUT)/t_mtlshim
	rm -f $(OUT)/t.draws.tsv $(OUT)/t.recipes.tsv $(OUT)/t.log
	DYLD_INSERT_LIBRARIES=$(abspath $(OUT)/mtlshim.dylib) MTLSHIM_FRAMES=1:2 MTLSHIM_OUT=$(OUT)/t.draws.tsv MTLSHIM_RECIPES=$(OUT)/t.recipes.tsv \
	  MTLSHIM_LOG=$(OUT)/t.log $(OUT)/t_mtlshim
	rm -f $(OUT)/test.ok
	python3 tests/check_draws.py $(OUT)/t.draws.tsv $(OUT)/t.recipes.tsv $(OUT)/t.log && shasum -a 256 $(OUT)/mtlshim.dylib > $(OUT)/test.ok

clean:
	rm -rf $(OUT)

.PHONY: all test clean
