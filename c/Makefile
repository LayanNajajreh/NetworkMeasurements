# NetMetrics C programs.
#   Windows (MinGW-w64):  mingw32-make -C c
#   Ubuntu VM:            make -C c server      (or just: make server, inside c/)
#
# Targets: all (default), client, server, test, clean

# make's built-in default is CC=cc, which MinGW does not have; still allow `make CC=clang`
ifeq ($(origin CC),default)
  CC := gcc
endif
CFLAGS ?= -O2 -Wall -Wextra -std=gnu11

ifeq ($(OS),Windows_NT)
  EXE  := .exe
  LIBS := -lws2_32 -lwinmm
  CLEAN = del /Q build\*.exe 2>NUL
else
  EXE  :=
  LIBS :=
  CLEAN = rm -f build/client build/netmetrics_server build/test_protocol
endif

COMMON_SRC := common/protocol.c common/timeutil.c
COMMON_HDR := common/protocol.h common/timeutil.h common/net_compat.h

CLIENT := build/client$(EXE)
SERVER := build/netmetrics_server$(EXE)
TEST   := build/test_protocol$(EXE)

.PHONY: all client server test clean

all: $(CLIENT) $(SERVER) $(TEST)

client: $(CLIENT)
server: $(SERVER)

$(CLIENT): client/client.c $(COMMON_SRC) $(COMMON_HDR)
	$(CC) $(CFLAGS) -o $@ client/client.c $(COMMON_SRC) $(LIBS)

$(SERVER): server/server.c $(COMMON_SRC) $(COMMON_HDR)
	$(CC) $(CFLAGS) -o $@ server/server.c $(COMMON_SRC) $(LIBS)

$(TEST): tests/test_protocol.c common/protocol.c common/protocol.h
	$(CC) $(CFLAGS) -o $@ tests/test_protocol.c common/protocol.c

test: $(TEST)
	./$(TEST)

clean:
	-$(CLEAN)
