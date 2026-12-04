# perc-bs: build lsirec-bs and run the non-root tests.
#   make         build lsirec/lsirec-bs
#   make test    run unit tests (no root, no hardware; uses --kit if present)
#   make clean   remove build outputs
CC      ?= cc
CFLAGS  ?= -Wall -O2
CFLAGS  += -std=gnu99
PYTHON  ?= python3
KIT     ?= $(HOME)/Documents/Grok_Automation/perc-lsirec

all: lsirec/lsirec-bs

lsirec/lsirec-bs: lsirec/lsirec.c
	$(CC) $(CFLAGS) -o $@ $<

test: all
	PERC_BS_KIT=$(KIT) $(PYTHON) -m unittest discover -s tests -v

clean:
	rm -f lsirec/lsirec-bs
	rm -rf tests/__pycache__ __pycache__

.PHONY: all test clean
