# libsloopsynth: the SLOOP 3 engine (vendor/sloop3-fm1, a submodule) + csrc/sloopsynth.c, as a shared library inside
# the Python package, with the factory sample bank beside it.
U = vendor/sloop3-fm1
ENGINE = $(addprefix $(U)/engine/,sound.c fx.c master.c common.c va.c drum.c drumkits.c fm.c lofi.c pd.c wheel.c noise.c \
  voice.c trio.c phys.c fm6.c fm6_patches.c sample.c grain.c slice.c slice_scan.c trackfx.c texture.c engines.c)
SRC = csrc/sloopsynth.c $(U)/app/presets.c $(U)/app/preset_data.c $(U)/app/demo_song.c $(U)/app/engdesc.c $(ENGINE)
PKG = src/sloopsynth/_lib
ifeq ($(shell uname -s),Darwin)
  LIB = $(PKG)/libsloopsynth.dylib
  SHARED = -dynamiclib
else
  LIB = $(PKG)/libsloopsynth.so
  SHARED = -shared
endif
CC ?= cc
CFLAGS ?= -O2 -std=c11 -fPIC -fvisibility=hidden -ffp-contract=off -w

.PHONY: all clean
all: $(LIB) $(PKG)/samples.bin
$(LIB): $(SRC) csrc/sloopsynth.c
	@[ -f $(U)/engine/sound.c ] || git submodule update --init
	mkdir -p $(PKG)
	$(CC) $(CFLAGS) $(SHARED) -o $@ $(SRC) -lm
$(PKG)/samples.bin: $(U)/assets/samples.bin
	mkdir -p $(PKG) && cp $< $@
clean:
	rm -rf $(PKG)
