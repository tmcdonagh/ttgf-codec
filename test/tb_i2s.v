`default_nettype none
`timescale 1ns / 1ps

// Two benches in one toplevel (Icarus takes a single TOPLEVEL):
//  u_dut : i2s_slave driven directly by cocotb (I2SMaster) for tests 1-4
//  u_b7  : the real B7 guitar-pedal top (all effects off) as I2S master,
//          with its own i2s_slave u_cs (test_against_b7_rtl)
module tb_i2s ();
  reg         clk = 1'b0;
  reg         rst_n = 1'b0;

  // ---- directly driven slave ----
  reg         bclk = 1'b0, lrclk = 1'b0, sdin = 1'b0;
  reg  [15:0] tx_sample = 16'd0;
  wire        sdout, rx_valid, frame_start, locked;
  wire [15:0] rx_sample;
  i2s_slave u_dut (.clk(clk), .rst_n(rst_n), .bclk(bclk), .lrclk(lrclk),
                   .sdin(sdin), .sdout(sdout), .tx_sample(tx_sample),
                   .rx_sample(rx_sample), .rx_valid(rx_valid),
                   .frame_start(frame_start), .locked(locked));

  // ---- B7 as master ----
  reg         b7_rst_n = 1'b0;
  wire [7:0]  b7_uo, b7_uio_out, b7_uio_oe;
  wire        b7_sdout;
  wire        b7_bclk = b7_uio_out[6];
  wire        b7_lrclk = b7_uo[4];
  wire        b7_dac = b7_uo[3];
  wire [15:0] cs_rx;
  wire        cs_rx_valid, cs_frame_start, cs_locked;
  reg  [15:0] cs_cnt = 16'd0;         // counter pattern fed to tx_sample
  tt_um_tmcdonagh_guitar_pedal #(.FILL_FRAMES(64), .RP_TICKS(1)) u_b7 (
      .ui_in(8'd0), .uo_out(b7_uo),
      .uio_in({6'd0, b7_sdout, 1'b0}), .uio_out(b7_uio_out),
      .uio_oe(b7_uio_oe), .ena(1'b1), .clk(clk), .rst_n(b7_rst_n));
  i2s_slave u_cs (.clk(clk), .rst_n(b7_rst_n), .bclk(b7_bclk), .lrclk(b7_lrclk),
                  .sdin(b7_dac), .sdout(b7_sdout), .tx_sample(cs_cnt),
                  .rx_sample(cs_rx), .rx_valid(cs_rx_valid),
                  .frame_start(cs_frame_start), .locked(cs_locked));
  always @(posedge clk) if (cs_frame_start) cs_cnt <= cs_cnt + 16'd1;
endmodule
