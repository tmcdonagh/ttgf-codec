// SPDX-FileCopyrightText: © 2026 Thomas McDonagh
// SPDX-License-Identifier: Apache-2.0
//
// codec_core: the digital macro of the mono I2S codec.
//
//   ADC: comparator bit (adc_bit_int from the on-chip loop, or adc_bit_ext
//        from the fallback pin, chosen by cfg_adc_ext) is registered on
//        mod_ce; that register is THE modulator bitstream: it drives
//        adc_fb (feedback to the loop), adc_raw (debug tap) and `decim`.
//        The decimator's newest sample (it holds until the next one) is
//        what the I2S slave latches at each LRCLK fall (mono: both slots).
//   DAC: the I2S left word (rx_valid) loads `dac_dsm`; dac_bit is its 1-bit
//        stream (fallback / debug and, in the full chip, the input of the
//        analog reconstruction stage).
//
// Clocking: a free-running clk/4 divider (reset by rst_n) makes mod_ce
// (one clk wide, EXACTLY every 4 clk, as decim requires) and mod_clk (50 %
// duty, same period; Plan 2's analog loop clock).
//
// clip: any decimator clip (R17: per sample) loads a counter of 1920 output
// frames (= 40 ms at 48 kHz, counted in frames not clk to stay small);
// clip stays high while it is non-zero, so every clipping sample gives
// >= 40 ms on the LED.
//
// cfg_adc_ext crosses from a pin: 2-FF synchronizer.
`default_nettype none

module codec_core (
    input  wire clk,
    input  wire rst_n,
    input  wire bclk,
    input  wire lrclk,
    input  wire dac_sd,         // I2S data from the master (DAC)
    input  wire adc_bit_int,    // comparator, on-chip loop
    input  wire adc_bit_ext,    // comparator, external (pin threshold)
    input  wire cfg_adc_ext,    // 0 = on-chip loop, 1 = external
    output wire adc_sd,         // I2S data to the master (ADC)
    output wire adc_fb,         // modulator bit = loop feedback (1 = +FS)
    output wire dac_bit,        // DAC 1-bit stream
    output wire adc_raw,        // modulator bitstream (debug)
    output wire mod_clk,        // clk/4, 50 % duty
    output wire clip            // clip LED (stretched)
);
  // ---------------- clk/4 ----------------
  reg [1:0] div;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) div <= 2'd0;
    else        div <= div + 2'd1;
  wire mod_ce = (div == 2'd3);
  assign mod_clk = div[1];

  // ---------------- comparator select + modulator bit ----------------
  reg [1:0] cfg_s;
  reg       mbit;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      cfg_s <= 2'b00;
      mbit  <= 1'b0;
    end else begin
      cfg_s <= {cfg_s[0], cfg_adc_ext};
      if (mod_ce) mbit <= cfg_s[1] ? adc_bit_ext : adc_bit_int;
    end
  assign adc_fb  = mbit;
  assign adc_raw = mbit;

  // ---------------- ADC decimator ----------------
  wire [15:0] adc_sample;
  wire        adc_valid, adc_clip;
  decim u_decim (.clk(clk), .rst_n(rst_n), .mod_ce(mod_ce), .bit_in(mbit),
                 .sample(adc_sample), .sample_valid(adc_valid), .clip(adc_clip));

  // ---------------- I2S ----------------
  wire [15:0] rx_sample;
  wire        rx_valid, frame_start, locked;
  i2s_slave u_i2s (.clk(clk), .rst_n(rst_n), .bclk(bclk), .lrclk(lrclk),
                   .sdin(dac_sd), .sdout(adc_sd), .tx_sample(adc_sample),
                   .rx_sample(rx_sample), .rx_valid(rx_valid),
                   .frame_start(frame_start), .locked(locked));

  // ---------------- DAC modulator ----------------
  dac_dsm u_dac (.clk(clk), .rst_n(rst_n), .mod_ce(mod_ce), .sample(rx_sample),
                 .sample_load(rx_valid), .bit_out(dac_bit));

  // ---------------- clip stretcher (frames) ----------------
  reg [10:0] clip_cnt;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) clip_cnt <= 11'd0;
    else if (adc_valid) begin
      if (adc_clip)             clip_cnt <= 11'd1920;
      else if (clip_cnt != 0)   clip_cnt <= clip_cnt - 11'd1;
    end
  assign clip = (clip_cnt != 11'd0);

  wire _unused = &{1'b0, frame_start, locked};
endmodule
