// SPDX-FileCopyrightText: © 2026 Thomas McDonagh
// SPDX-License-Identifier: Apache-2.0
//
// Digital-only stub top of the codec (cocotb and FPGA). Plan 3 replaces it
// with the analog top. NOT listed in info.yaml; src/project.v (the Task 1
// spike top) has the same module name for the committed spike GDS, so never
// compile the two together.
//
// Pin map (spec "Proposed pin map"):
//   ui[0] BCLK   ui[1] LRCLK   ui[2] DAC data   ui[3] external loop bit
//   ui[4] cfg ADC loop 0 = on-chip, 1 = external
//   ui[5..7] cfg input buffer / output stage / gain: analog switches in the
//            analog top, unused here
//   uo[0] ADC data   uo[1] ADC feedback bit   uo[2] DAC 1-bit stream
//   uo[3] raw modulator bits   uo[4] clip LED
//   uo[5] mod_clk (clk/4; spare pin, stub debug tap)   uo[6..7], uio: 0
// The on-chip comparator does not exist here: adc_bit_int = adc_bit_ext.
`default_nettype none

module tt_um_tmcdonagh_codec (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
  wire adc_sd, adc_fb, dac_bit, adc_raw, mod_clk, clip;

  codec_core u_core (
      .clk(clk), .rst_n(rst_n),
      .bclk(ui_in[0]), .lrclk(ui_in[1]), .dac_sd(ui_in[2]),
      .adc_bit_int(ui_in[3]), .adc_bit_ext(ui_in[3]), .cfg_adc_ext(ui_in[4]),
      .adc_sd(adc_sd), .adc_fb(adc_fb), .dac_bit(dac_bit), .adc_raw(adc_raw),
      .mod_clk(mod_clk), .clip(clip));

  assign uo_out  = {2'b00, mod_clk, clip, adc_raw, dac_bit, adc_fb, adc_sd};
  assign uio_out = 8'h00;
  assign uio_oe  = 8'h00;

  wire _unused = &{1'b0, ena, uio_in, ui_in[7:5]};
endmodule
