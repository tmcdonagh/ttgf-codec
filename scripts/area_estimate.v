// THROWAWAY area estimate (Task 4). Not the codec RTL. Sized from model/decimator.py
// and model/dac_dsm.py docstrings; see docs/area.md for assumptions.
`default_nettype none

// CIC3 R=32: 3 integrators + 3 combs, 17-bit
module est_cic (input wire clk, rst_n, input wire din, output wire signed [16:0] y);
  reg signed [16:0] i1, i2, i3, c1, c2, c3, d1, d2, d3;
  reg [4:0] cnt;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin {i1,i2,i3,c1,c2,c3,d1,d2,d3} <= 0; cnt <= 0; end
    else begin
      i1 <= i1 + (din ? 17'sd1 : -17'sd1);
      i2 <= i2 + i1;  i3 <= i3 + i2;
      cnt <= cnt + 1;
      if (cnt == 0) begin
        d1 <= i3;  c1 <= i3 - d1;
        d2 <= c1;  c2 <= c1 - d2;
        d3 <= c2;  c3 <= c2 - d3;
      end
    end
  assign y = c3;
endmodule

// Half-band stage: NT x 16-bit delay line, tap mux, Q15 coeff select, 32-bit acc,
// using an external (shared) multiplier interface.
module est_hb #(parameter NT = 11) (
  input wire clk, rst_n, input wire signed [15:0] x, input wire load,
  output wire signed [16:0] ma, output wire [11:0] mb, output wire mstart,
  input wire signed [28:0] mp, input wire mdone,
  output wire signed [15:0] y);
  reg signed [15:0] dl [0:NT-1];
  reg signed [31:0] acc;
  reg [4:0] k;
  integer j;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin for (j=0;j<NT;j=j+1) dl[j] <= 0; acc <= 0; k <= 0; end
    else begin
      if (load) begin
        dl[0] <= x;
        for (j=1;j<NT;j=j+1) dl[j] <= dl[j-1];
        acc <= 0; k <= 0;
      end else if (mdone) begin
        acc <= acc + {{3{mp[28]}}, mp};
        k <= k + 1;
      end
    end
  wire signed [15:0] tap = dl[k % NT];
  wire signed [15:0] tap2 = dl[(NT-1-k) % NT];     // symmetric pre-add
  wire signed [16:0] pre = tap + tap2;
  assign ma = pre;
  assign mb = {k[3:0], k[3:0] ^ 4'hA, k[3:0] ^ 4'h5};   // stand-in coeff ROM
  assign mstart = load;
  assign y = acc[30:15];
endmodule

// DAC delta-sigma: 23-bit interpolator u, V1 26b, V2 28b, 3/4 scale (shift-subtract)
module est_dac (input wire clk, rst_n, input wire signed [15:0] pcm, output wire bit_o);
  reg signed [22:0] u, u_prev;
  reg signed [25:0] v1;
  reg signed [27:0] v2;
  reg q;
  wire signed [22:0] u3q = u - (u >>> 2);            // 3/4 scale
  wire signed [27:0] fb  = q ? 28'sd1048576 : -28'sd1048576;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin u <= 0; u_prev <= 0; v1 <= 0; v2 <= 0; q <= 0; end
    else begin
      u_prev <= {pcm, 7'b0};
      u <= u + ((u_prev - u) >>> 6);                 // interpolator
      v1 <= v1 + {{3{u3q[22]}}, u3q} - (q ? 26'sd1048576 : -26'sd1048576);
      v2 <= v2 + {{2{v1[25]}}, v1} - fb;
      q <= ~v2[27];
    end
  assign bit_o = q;
endmodule

module est_top (input wire clk, rst_n, din, output wire bit_o, output wire [15:0] dbg);
  wire signed [16:0] cic_y;
  est_cic u_cic (.clk(clk), .rst_n(rst_n), .din(din), .y(cic_y));
  reg [9:0] fsm;  // sample-rate / step FSM placeholder
  always @(posedge clk or negedge rst_n) if (!rst_n) fsm <= 0; else fsm <= fsm + 1;

  wire ld1 = (fsm[4:0] == 0), ld2 = (fsm[5:0] == 1);
  wire signed [16:0] ma1, ma2, ma; wire [11:0] mb1, mb2; wire ms1, ms2;
  wire signed [28:0] mp; wire md;
  wire signed [15:0] y1, y2;
  est_hb #(11) u_hb1 (clk, rst_n, cic_y[16:1], ld1, ma1, mb1, ms1, mp, md, y1);
  est_hb #(19) u_hb2 (clk, rst_n, y1,          ld2, ma2, mb2, ms2, mp, md, y2);
  wire sel = fsm[5];
  assign ma = sel ? ma2 : ma1;
  wire [11:0] mb = sel ? mb2 : mb1;
  mult u_mult (.clk(clk), .rst_n(rst_n), .start(ms1 | ms2), .a(ma), .b(mb), .p(mp), .done(md));
  est_dac u_dac (clk, rst_n, y2, bit_o);
  assign dbg = y2;
endmodule
