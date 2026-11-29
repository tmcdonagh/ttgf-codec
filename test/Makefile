# cocotb + Icarus RTL tests. Run: PATH=../.venv/bin:$PATH make -B MODULE=test_i2s
#                                 PATH=../.venv/bin:$PATH make -B MODULE=test_dsp
#                                 PATH=../.venv/bin:$PATH make -B MODULE=test_top
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../src
B7_DIR  = $(PWD)/../../tt26d-guitar-pedal
B7_SRC  = $(B7_DIR)/src

# Hard dependency: B7's RTL (test_i2s co-sim) and test/audio_in.wav
# (vectors.py riff, test_dsp) come from a sibling checkout.
B7_NEED = $(B7_SRC)/tt_um_tmcdonagh_guitar_pedal.v $(B7_DIR)/test/audio_in.wav
B7_MISSING = $(filter-out $(wildcard $(B7_NEED)),$(B7_NEED))
ifneq ($(B7_MISSING),)
$(error B7 checkout missing ($(B7_MISSING)): clone tt26d-guitar-pedal next to ttgf-codec, see AGENTS.md "Build & test")
endif

# Plain `make` / `make -B` runs every module (one sub-make each, own build
# dir and results file); `make MODULE=test_x` runs one.
ALL_MODULES = test_i2s test_dsp test_top
ifeq ($(origin MODULE),undefined)
.PHONY: all $(ALL_MODULES)
all: $(ALL_MODULES)
$(ALL_MODULES):
	$(MAKE) MODULE=$@ SIM_BUILD=sim_build_$@ COCOTB_RESULTS_FILE=results_$@.xml
else
# MODULE= is the short spelling of cocotb 2's COCOTB_TEST_MODULES
COCOTB_TEST_MODULES = $(MODULE)

ifeq ($(MODULE),test_dsp)
VERILOG_SOURCES += $(SRC_DIR)/mult.v $(SRC_DIR)/decim.v $(SRC_DIR)/dac_dsm.v
VERILOG_SOURCES += $(PWD)/tb_dsp.v
TOPLEVEL = tb_dsp
else ifeq ($(MODULE),test_top)
VERILOG_SOURCES += $(SRC_DIR)/mult.v $(SRC_DIR)/decim.v $(SRC_DIR)/dac_dsm.v \
                   $(SRC_DIR)/i2s_slave.v $(SRC_DIR)/codec_core.v \
                   $(SRC_DIR)/tt_um_tmcdonagh_codec.v
VERILOG_SOURCES += $(PWD)/tb_top.v
TOPLEVEL = tb_top
else
VERILOG_SOURCES += $(SRC_DIR)/i2s_slave.v
VERILOG_SOURCES += $(B7_SRC)/tt_um_tmcdonagh_guitar_pedal.v $(B7_SRC)/mult.v \
                   $(B7_SRC)/knob_rc4.v $(B7_SRC)/psram_spi.v
VERILOG_SOURCES += $(PWD)/tb_i2s.v
TOPLEVEL = tb_i2s
endif

include $(shell cocotb-config --makefiles)/Makefile.sim
endif
