// SPDX-FileCopyrightText: © 2026 Thomas McDonagh
// SPDX-License-Identifier: Apache-2.0
//
// dac_dsm: codec DAC delta-sigma modulator, bit-exact with
// model/dac_dsm.py `dac_modulate` (shipped constants: INPUT_SCALE_3_4 on,
// DITHER_LSB = 0, Y_FS = 2^22, V1_BITS = 26, V2_BITS = 28).
//
// `sample_load` (= rx_valid of the I2S slave, once per 512 clk) starts a
// new 128-bit segment; one modulator bit per mod_ce (clk/4).
//
// Per mod_ce (model docstring):
//   u   += step                     linear interpolation, 7 fractional bits
//   uu   = u - (u >>> 2)            3/4 input scale
//   v1   = sat26(v1 + uu - y)       y = previous output, +-2^22
//   v2   = sat28(v2 + v1 - y)       (new v1)
//   y    = v2 >= 0 ? +2^22 : -2^22  bit_out = (y > 0)
// Interpolation without a `prev` register: at a load,
//   step = sample - u[23:7]
// and u keeps running. After exactly 128 mod_ce per sample u = prev << 7
// with zero fraction, so u_k = (prev << 7) + (cur - prev)*(k+1), exactly the
// model. If a frame ever has 127/129 mod_ce (I2S relock), u is off by one
// step at the load and the next segment still lands on cur << 7 (+ the old
// fraction, < 1 LSB): no drift, no wrap (u has one guard bit, step 18 bits).
// The first bit of a segment is the first mod_ce at or after the load
// (step_now bypasses the step register when they coincide).
// Nothing runs until the first sample_load, so the bitstream from then on
// starts from the model's reset state (v1 = v2 = 0, y = -2^22, prev = 0).
//
// Pipelining: u updates on the mod_ce clk, v1 one clk later (ce1), v2 and
// y/bit_out two clks later (ce2), so each clk has at most two adders in
// series; bit_out for bit k is valid from 3 clk after its mod_ce until the
// next one. (Needs mod_ce at most every 3 clk; it is every 4.)
//
// Dither: DITHER_LSB = 0 in the model, so the LFSR dither path is omitted.

`default_nettype none

module dac_dsm (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        mod_ce,
    input  wire [15:0] sample,
    input  wire        sample_load,
    output reg         bit_out
);
  localparam signed [26:0] YFS1 = 27'sd4194304;   // 2^22
  localparam signed [28:0] YFS2 = 29'sd4194304;

  reg               run, ce1, ce2;
  reg signed [23:0] u;
  reg signed [17:0] step;
  reg signed [25:0] v1;
  reg signed [27:0] v2;

  wire signed [17:0] step_new = $signed({{2{sample[15]}}, sample}) - $signed({u[23], u[23:7]});
  wire signed [17:0] step_now = sample_load ? step_new : step;
  wire               ce       = mod_ce && (run || sample_load);

  wire signed [23:0] uu  = u - (u >>> 2);
  wire signed [26:0] v1s = $signed({v1[25], v1}) + $signed({{3{uu[23]}}, uu})
                           - (bit_out ? YFS1 : -YFS1);
  wire signed [25:0] v1n = (v1s[26] != v1s[25]) ? {v1s[26], {25{~v1s[26]}}} : v1s[25:0];
  wire signed [28:0] v2s = $signed({v2[27], v2}) + $signed({{3{v1[25]}}, v1})
                           - (bit_out ? YFS2 : -YFS2);
  wire signed [27:0] v2n = (v2s[28] != v2s[27]) ? {v2s[28], {27{~v2s[28]}}} : v2s[27:0];

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      {run, ce1, ce2} <= 3'b000;
      u       <= 24'sd0;
      step    <= 18'sd0;
      v1      <= 26'sd0;
      v2      <= 28'sd0;
      bit_out <= 1'b0;          // y = -2^22
    end else begin
      {ce1, ce2} <= {ce, ce1};
      if (sample_load) begin
        step <= step_new;
        run  <= 1'b1;
      end
      if (ce)  u  <= u + step_now;
      if (ce1) v1 <= v1n;
      if (ce2) begin
        v2      <= v2n;
        bit_out <= !v2n[27];
      end
    end
  end

endmodule

`default_nettype wire
