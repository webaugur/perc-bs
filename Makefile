# perc-bs: build lsirec-bs and run the non-root tests.
#   make         build lsirec/lsirec-bs, megarec/megarec-bs (+ -sim for tests)
#   make test    run unit tests (no root, no hardware; uses --kit if present)
#   make clean   remove build outputs
CC      ?= cc
CFLAGS  ?= -Wall -O2
CFLAGS  += -std=gnu99
PYTHON  ?= python3
KIT     ?= $(HOME)/Documents/Grok_Automation/perc-lsirec

all: lsirec/lsirec-bs megarec/megarec-bs megarec/megarec-bs-sim

lsirec/lsirec-bs: lsirec/lsirec.c
	$(CC) $(CFLAGS) -o $@ $<

megarec/megarec-bs: megarec/megarec-bs.c
	$(CC) $(CFLAGS) -o $@ $<

# software flash/register model for the tests; never touches PCI
megarec/megarec-bs-sim: megarec/megarec-bs.c megarec/sim.h
	$(CC) $(CFLAGS) -DMEGAREC_SIM -o $@ megarec/megarec-bs.c

test: all
	PERC_BS_KIT=$(KIT) $(PYTHON) -m unittest discover -s tests -v

clean:
	rm -f lsirec/lsirec-bs megarec/megarec-bs megarec/megarec-bs-sim
	rm -rf tests/__pycache__ __pycache__

.PHONY: all test clean
