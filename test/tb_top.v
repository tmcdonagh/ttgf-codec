`default_nettype none
`timescale 1ns / 1ps

// Top bench (test_top.py): the digital stub top with named signals so the
// shared I2SMaster driver (clk, bclk, lrclk, sdin, sdout) works unchanged.
module tb_top ();
  reg  clk = 1'b0;
  reg  rst_n = 1'b0;
  reg  bclk = 1'b0, lrclk = 1'b0, sdin = 1'b0;
  reg  ext = 1'b0;           // ui[3], external loop bit
  reg  cfg_ext = 1'b1;       // ui[4]
  wire [7:0] uo;
  wire sdout = uo[0], fb = uo[1], dac_bit = uo[2], raw = uo[3], clip = uo[4],
       mod_clk = uo[5];

  tt_um_tmcdonagh_codec u_top (
      .ui_in({3'b000, cfg_ext, ext, sdin, lrclk, bclk}), .uo_out(uo),
      .uio_in(8'h00), .uio_out(), .uio_oe(), .ena(1'b1), .clk(clk),
      .rst_n(rst_n));
endmodule
