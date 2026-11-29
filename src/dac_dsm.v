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
// and u += step on the next 128 mod_ce only (ncnt counts mod_ce since the
// load), so u lands on and then HOLDS at cur << 7 (ruling R18). With a load
// every 128 mod_ce (normal I2S) u = prev << 7 with zero fraction at each
// load, so u_k = (prev << 7) + (cur - prev)*(k+1): exactly the model.
// A 129-mod_ce frame just holds one extra bit; a 127-mod_ce frame (early
// load) leaves u one step short and the next segment lands on cur << 7 plus
// the old fraction (< 1 LSB; u has one guard bit, step 18 bits).
// Loads stop (I2S unlocked, BCLK gone): after 256 mod_ce without a load
// the modulator acts as if a load of 0 arrived on that mod_ce (and every
// 256 after): u ramps to 0 over 128 bits and the output becomes the idle
// 50 % stream. So the stream equals the model fed the last sample once more
// and then zeros.
// The first bit of a segment is the first mod_ce at or after the load
// (step_now bypasses the step register when they coincide).
// From reset the modulator runs at once, as if a load of 0 had arrived:
// ncnt resets to 256, so the first mod_ce takes the silent-load path (u
// stays 0). Before the first I2S word (e.g. MCLK running, master not yet
// clocking) the output is therefore the idle 50 % stream, never a constant
// -FS. The stream from reset equals the model (reset state v1 = v2 = 0,
// y = -2^22, prev = 0) fed zeros up to the first load, then the PCM: with
// the first load exactly 128 k mod_ce after reset it is
// dac_modulate(zeros(k) ++ pcm) bit for bit (test_dsp aligns to that).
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

  reg               ce1, ce2;
  reg signed [23:0] u;
  reg signed [17:0] step;
  reg signed [25:0] v1;
  reg signed [27:0] v2;
  reg        [8:0]  ncnt;   // mod_ce since the last (real or silent) load, sat. 256

  wire               ce       = mod_ce;
  wire               silent   = ce && ncnt[8] && !sample_load;  // 256 without a load
  wire               load     = sample_load || silent;
  wire        [15:0] smp      = sample_load ? sample : 16'd0;

  wire signed [17:0] step_new = $signed({{2{smp[15]}}, smp}) - $signed({u[23], u[23:7]});
  wire signed [17:0] step_now = load ? step_new : step;
  wire               adv      = ce && (load || ncnt[8:7] == 2'b00);   // < 128

  wire signed [23:0] uu  = u - (u >>> 2);
  wire signed [26:0] v1s = $signed({v1[25], v1}) + $signed({{3{uu[23]}}, uu})
                           - (bit_out ? YFS1 : -YFS1);
  wire signed [25:0] v1n = (v1s[26] != v1s[25]) ? {v1s[26], {25{~v1s[26]}}} : v1s[25:0];
  wire signed [28:0] v2s = $signed({v2[27], v2}) + $signed({{3{v1[25]}}, v1})
                           - (bit_out ? YFS2 : -YFS2);
  wire signed [27:0] v2n = (v2s[28] != v2s[27]) ? {v2s[28], {27{~v2s[28]}}} : v2s[27:0];

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      {ce1, ce2} <= 2'b00;
      u       <= 24'sd0;
      step    <= 18'sd0;
      ncnt    <= 9'd256;        // first mod_ce = silent load of 0
      v1      <= 26'sd0;
      v2      <= 28'sd0;
      bit_out <= 1'b0;          // y = -2^22
    end else begin
      {ce1, ce2} <= {ce, ce1};
      if (load) begin
        step <= step_new;
        ncnt <= {8'd0, ce};
      end else if (ce && !ncnt[8])
        ncnt <= ncnt + 9'd1;
      if (adv) u <= u + step_now;
      if (ce1) v1 <= v1n;
      if (ce2) begin
        v2      <= v2n;
        bit_out <= !v2n[27];
      end
    end
  end

endmodule

`default_nettype wire
