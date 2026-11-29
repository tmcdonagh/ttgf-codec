/*
 * Copyright (c) 2026 Thomas McDonagh
 * SPDX-License-Identifier: Apache-2.0
 *
 * Top level of the mixed-signal project. The layout is assembled by
 * scripts/assemble_top.py (Magic): the hardened digital macro is placed in
 * the TT analog DEF and wired to the pins by hand-drawn metal. This file is
 * the matching structural netlist (used for top-level LVS and by the TT
 * precheck power-pin / syntax checks).
 *
 * Task 1 spike: spike_core toggles q (clk/2) onto analog pin ua[0].
 */

`default_nettype none

module tt_um_tmcdonagh_codec (
    input  wire       VGND,
    input  wire       VDPWR,    // 3.3v core power supply
//    input  wire       VAPWR,    // second analog power supply (VAA)
    input  wire [7:0] ui_in,    // Dedicated inputs
    output wire [7:0] uo_out,   // Dedicated outputs
    input  wire [7:0] uio_in,   // IOs: Input path
    output wire [7:0] uio_out,  // IOs: Output path
    output wire [7:0] uio_oe,   // IOs: Enable path (active high: 0=input, 1=output)
    inout  wire [7:0] ua,       // Analog pins, only ua[5:0] can be used
    input  wire       ena,      // always 1 when the design is powered, so you can ignore it
    input  wire       clk,      // clock
    input  wire       rst_n     // reset_n - low to reset
);

  // TODO(Plan 3): drive uo_out/uio_out/uio_oe (undriven in the Task 1 spike;
  // the real top must drive every TT digital output, from codec_core or tie cells).

  spike_core core (
      .VDPWR(VDPWR),
      .VGND (VGND),
      .clk  (clk),
      .rst_n(rst_n),
      .q    (ua[0])
  );

endmodule
