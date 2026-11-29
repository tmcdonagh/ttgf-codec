// SPDX-FileCopyrightText: © 2026 Thomas McDonagh
// SPDX-License-Identifier: Apache-2.0
//
// Task 1 spike: a trivial digital macro (free-running toggle) used to prove
// that a LibreLane-hardened gf180mcuD macro can sit inside a TT GF analog
// project and pass precheck. Replaced by codec_core in later tasks.

`default_nettype none

module spike_core (
`ifdef USE_POWER_PINS
    inout wire VDPWR,
    inout wire VGND,
`endif
    input wire clk,
    input wire rst_n,
    output reg q
);

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) q <= 1'b0;
    else q <= ~q;
  end

endmodule
