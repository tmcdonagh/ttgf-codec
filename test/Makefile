# cocotb + Icarus RTL tests. Run: PATH=../.venv/bin:$PATH make -B MODULE=test_i2s
#                                 PATH=../.venv/bin:$PATH make -B MODULE=test_dsp
SIM ?= icarus
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../src
B7_SRC  = $(PWD)/../../tt26d-guitar-pedal/src

# MODULE= is the short spelling of cocotb 2's COCOTB_TEST_MODULES
MODULE ?= test_i2s
COCOTB_TEST_MODULES = $(MODULE)

ifeq ($(MODULE),test_dsp)
VERILOG_SOURCES += $(SRC_DIR)/mult.v $(SRC_DIR)/decim.v $(SRC_DIR)/dac_dsm.v
VERILOG_SOURCES += $(PWD)/tb_dsp.v
TOPLEVEL = tb_dsp
else
VERILOG_SOURCES += $(SRC_DIR)/i2s_slave.v
VERILOG_SOURCES += $(B7_SRC)/tt_um_tmcdonagh_guitar_pedal.v $(B7_SRC)/mult.v \
                   $(B7_SRC)/knob_rc4.v $(B7_SRC)/psram_spi.v
VERILOG_SOURCES += $(PWD)/tb_i2s.v
TOPLEVEL = tb_i2s
endif

include $(shell cocotb-config --makefiles)/Makefile.sim
