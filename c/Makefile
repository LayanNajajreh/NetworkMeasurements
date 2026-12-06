ifeq ($(origin CC),default)
  CC := gcc
endif
ifeq ($(OS),Windows_NT)
  EXE  := .exe
  LIBS := -lws2_32 -static
endif

all: build/network_measurements$(EXE) build/tftp_server$(EXE)

build/network_measurements$(EXE): network_measurements.c net_common.h | build
	$(CC) -O2 -Wall -o $@ network_measurements.c $(LIBS)

build/tftp_server$(EXE): tftp_server.c net_common.h | build
	$(CC) -O2 -Wall -o $@ tftp_server.c $(LIBS)

.PHONY: all clean
build:
	mkdir build

clean:
	$(RM) build/network_measurements$(EXE) build/tftp_server$(EXE)
