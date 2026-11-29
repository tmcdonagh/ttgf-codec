// SPDX-FileCopyrightText: © 2026 Thomas McDonagh
// SPDX-License-Identifier: Apache-2.0
//
// decim: codec ADC decimator, bit-exact with model/decimator.py `decimate`.
//
// One modulator bit per mod_ce (clk/4, 6.144 MHz at MCLK 24.576 MHz; bit 1
// = +1, bit 0 = -1); one int16 `sample` per 128 mod_ce, flagged by a
// one-clk `sample_valid`.
//
//   CIC3, R = 32, 17-bit wrapping integrators/combs, zero-initialised, the
//   32nd input of each block kept, output saturated to int16 (cic_out).
//   HB1 (11 taps, 192 -> 96 kHz) and HB2 (19 taps, 96 -> 48 kHz), Q15,
//   32-bit accumulator, out = sat16((acc + 2^14) >>> 15), evaluated on the
//   odd (newer) input of each pair, zero history.
//   clip = 1 on a sample if any stage saturated since the previous sample
//   (CIC on a full-scale 1-stream, or an HB output), or if the sample is
//   +32767 or -32768 (ruling R17: an all-zeros stream gives exactly -32768
//   with no stage saturating).
//
// Latency: the bit that completes output n is bit 128n+127; sample_valid
// for it follows that bit's mod_ce by at most ~340 clk (HB2 job end, see
// budget). Output n of the RTL is output n of decimate() (no extra delay
// samples); GROUP_DELAY_SAMPLES (7) is the filters' own linear-phase delay.
//
// ---- Storage (area, ruling R11) -----------------------------------------
// Each half-band keeps only the taps it uses, split by polyphase:
//   HB1 odd  ring W=6  : x[m], x[m-2] .. x[m-10]   (the 6 non-zero side taps)
//   HB1 even ring W=3  : x[m-1], x[m-3], x[m-5]    (x[m-5] = centre tap)
//   HB2 odd  ring W=10 : x[m] .. x[m-18] step 2
//   HB2 even ring W=5  : x[m-1] .. x[m-9] step 2   (x[m-9] = centre tap)
// 24 words x 16 bits of NON-RESET flops with NO per-bit muxes: every ring
// rotates one word per clk, all the time (decim_ring). A new word replaces
// the oldest one as it leaves r[0] (one 16-bit mux per ring), so each ring
// stays a FIFO; a small age counter says which age sits in r[0]. The rings
// are zeroed by flushing (insert 0) until the first CIC output.
// Only r[0] of each ring is read (one 4:1 operand mux into the multiplier),
// so symmetric pairs are NOT pre-added (that needs a W:1 partner mux per
// ring); every non-zero tap is its own multiply. Zero taps are skipped.
//
// ---- Multiplies and cycle budget (per 512-clk output frame) ---------------
// One codec_mult (16-bit signed data x 15-bit unsigned |coef|, 15 clk) does
// every product. A slot is 17 clk: start, 15 iterations, the accumulate on
// `done`, and the next start right after (no idle). Slots are 17 clk so that
// consecutive slots see consecutive-but-different ages in r[0]:
// 17 mod 6 = 5 and 17 mod 10 = 7 are coprime to the ring length, so 6 (10)
// back-to-back slots visit every word of the odd ring exactly once; the
// coefficient follows the age that is in r[0] at start.
// A negative coefficient multiplies ~x = -x-1 by |c| (16 XORs instead of a
// negator/subtractor); the -|c| error per such product is a constant that is
// pre-loaded in the accumulator together with the 2^14 rounding term:
//   ACC0_HB1 = 2^14 + 2*1781         = 19946
//   ACC0_HB2 = 2^14 + 2*(368+2757)  = 22634
// Job HB1 (twice per frame): 1 centre (waits <= 2 clk for x[m-5] in r[0])
//   + 6 side taps = 7 slots = 119 clk, + 1 (start) + <= 10 (insert the
//   result into the HB2 ring when its oldest word is in r[0])  <= 132 clk
// Job HB2 (once per frame): 1 centre (waits <= 4) + 10 side taps
//   = 11 slots = 187 clk, + 2                                   <= 193 clk
// Total <= 132 + 132 + 193 = 457 of 512 clk (89 %), 25 multiplies/frame.
// Timeline (t = clk after CIC output 3 of the frame, i.e. bit 128n+127 + 3):
//   0..~138 job HB1 (output -> HB2 odd ring), ~139..~332 job HB2 (sample),
//   ~333..~460 job HB1 of the CIC output at t=256 (-> HB2 even ring).
//   The centre op is always the first op of a job, so the even-ring inserts
//   (CIC outputs at t=128, 384) never disturb a job; HB2 has priority over a
//   pending HB1 job (the HB1 result would otherwise overwrite HB2's centre).
//   Worst case the last HB1 job ends ~52 clk before the next frame starts.

`default_nettype none

// FIFO of W words that rotates one word per clk (see decim header).
// r[0] holds age `age` (0 = newest); ins (only while ready) replaces the
// oldest word as it leaves r[0]; flush writes zeros instead of r[0].
module decim_ring #(
    parameter W  = 6,
    parameter AB = 3
) (
    input  wire          clk,
    input  wire          rst_n,
    input  wire          ins,
    input  wire          flush,
    input  wire [15:0]   din,
    output wire [15:0]   r0,
    output wire          ready,
    output reg  [AB-1:0] age
);
  reg [16*W-1:0] sr;                       // no reset: flushed
  assign r0    = sr[15:0];
  assign ready = (age == W - 1);
  always @(posedge clk)
    sr <= {ins ? din : (flush ? 16'd0 : sr[15:0]), sr[16*W-1:16]};
  // ages are counted in samples: rotation moves age-1 into r[0]; an insert
  // ages everything by one, so r[0] stays the oldest (W-1)
  always @(posedge clk or negedge rst_n)
    if (!rst_n)    age <= W - 1;
    else if (!ins) age <= (age == 0) ? W - 1 : age - 1'b1;
endmodule

module decim (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        mod_ce,      // period must be exactly 4 clk (fixed clk/4
                                    // divider in the top): the CIC strobes and
                                    // the HB cycle budget assume it
    input  wire        bit_in,
    output reg  [15:0] sample,
    output reg         sample_valid,
    output reg         clip
);
  // ---------------- CIC3, R = 32 ----------------
  // integrator k updates k clk after mod_ce (uses the new value of k-1, as
  // the model's cascaded cumsum); the comb runs one clk later.
  reg               ce1, ce2, ce3;
  reg        [6:0]  cnt;              // mod_ce count within the frame
  reg signed [16:0] i1, i2, i3, d1, d2, d3;
  reg        [15:0] cic_out;          // no reset (loaded before use)
  reg               req_e1, req_o1;   // CIC output waiting for its HB1 ring
  reg               primed;           // first CIC output seen (ends flush)

  wire signed [16:0] c1 = i3 - d1;
  wire signed [16:0] c2 = c1 - d2;
  wire signed [16:0] c3 = c2 - d3;
  wire               cic_sat = c3[16] ^ c3[15];
  wire               cic_ev  = ce3 && (cnt[4:0] == 5'd0);   // after bit 32j+31
  wire               cic_odd = !cnt[5];                     // j odd

  // ---------------- rings ----------------
  wire [15:0] e1_r0, o1_r0, e2_r0, o2_r0;
  wire        e1_rdy, o1_rdy, e2_rdy, o2_rdy;
  wire [1:0]  e1_age;
  wire [2:0]  o1_age, e2_age;
  wire [3:0]  o2_age;
  wire        e1_ins = req_e1 && e1_rdy;
  wire        o1_ins = req_o1 && o1_rdy;
  wire        e2_ins, o2_ins;
  wire [15:0] res;
  wire        flush = !primed;

  decim_ring #(.W(3),  .AB(2)) u_e1 (.clk(clk), .rst_n(rst_n), .ins(e1_ins), .flush(flush),
                                     .din(cic_out), .r0(e1_r0), .ready(e1_rdy), .age(e1_age));
  decim_ring #(.W(6),  .AB(3)) u_o1 (.clk(clk), .rst_n(rst_n), .ins(o1_ins), .flush(flush),
                                     .din(cic_out), .r0(o1_r0), .ready(o1_rdy), .age(o1_age));
  decim_ring #(.W(5),  .AB(3)) u_e2 (.clk(clk), .rst_n(rst_n), .ins(e2_ins), .flush(flush),
                                     .din(res), .r0(e2_r0), .ready(e2_rdy), .age(e2_age));
  decim_ring #(.W(10), .AB(4)) u_o2 (.clk(clk), .rst_n(rst_n), .ins(o2_ins), .flush(flush),
                                     .din(res), .r0(o2_r0), .ready(o2_rdy), .age(o2_age));

  // ---------------- job runner ----------------
  localparam S_IDLE = 2'd0, S_RUN = 2'd1, S_FIN = 2'd2;
  reg        [1:0]  st;
  reg               stage;            // 0 = HB1, 1 = HB2
  reg        [3:0]  opn;              // ops started in this job
  reg               rdy;              // may start the next op
  reg               pend1, pend2;     // job waiting
  reg               h1par;            // parity of the next HB1 output
  reg               clip_pend;
  reg signed [31:0] acc;              // no reset (loaded at job start)

  wire        centre = (opn == 4'd0);
  wire        cond   = !centre || (stage ? e2_rdy : e1_rdy);
  wire        mstart = (st == S_RUN) && rdy && cond;
  wire [15:0] xsel   = centre ? (stage ? e2_r0 : e1_r0) : (stage ? o2_r0 : o1_r0);

  // |coefficient| and sign by the age in r[0] of the odd ring (age j holds
  // x[m-2j], coefficient c[2j]); centre = 16384.
  reg [14:0] cmag;
  reg        cneg;
  always @(*) begin
    cneg = 1'b0;
    if (centre) cmag = 15'd16384;
    else if (!stage)
      case (o1_age)            // HB1_COEFFS[0,2,..,10]
        3'd0, 3'd5: cmag = 15'd261;
        3'd1, 3'd4: begin cmag = 15'd1781; cneg = 1'b1; end
        default:    cmag = 15'd9712;
      endcase
    else
      case (o2_age)            // HB2_COEFFS[0,2,..,18]
        4'd0, 4'd9: cmag = 15'd87;
        4'd1, 4'd8: begin cmag = 15'd368;  cneg = 1'b1; end
        4'd2, 4'd7: cmag = 15'd1069;
        4'd3, 4'd6: begin cmag = 15'd2757; cneg = 1'b1; end
        default:    cmag = 15'd10161;
      endcase
  end

  wire signed [30:0] p;
  wire               mdone;
  codec_mult #(.AW(16), .BW(15)) u_mult (
      .clk(clk), .rst_n(rst_n), .start(mstart), .a(xsel ^ {16{cneg}}),
      .b(cmag), .p(p), .done(mdone));

  // result: sat16(acc >>> 15) (the 2^14 rounding term is in the init)
  wire acc_sat = acc[31] ^ acc[30];
  assign res    = acc_sat ? {acc[31], {15{~acc[31]}}} : acc[30:15];
  wire   fin1   = (st == S_FIN) && !stage;
  assign e2_ins = fin1 && !h1par && e2_rdy;
  assign o2_ins = fin1 &&  h1par && o2_rdy;
  wire   fin1_done = e2_ins || o2_ins;

  always @(posedge clk) begin
    if (st == S_IDLE && (pend1 || pend2))
      acc <= pend2 ? 32'sd22634 : 32'sd19946;
    else if (mdone)
      acc <= acc + {{1{p[30]}}, p};
    if (cic_ev)
      cic_out <= cic_sat ? {c3[16], {15{~c3[16]}}} : c3[15:0];
  end

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      {ce1, ce2, ce3} <= 3'b000;
      cnt <= 7'd0;
      {i1, i2, i3, d1, d2, d3} <= {6{17'sd0}};
      {req_e1, req_o1, primed} <= 3'b000;
      st <= S_IDLE;
      stage <= 1'b0;
      opn <= 4'd0;
      rdy <= 1'b0;
      {pend1, pend2, h1par, clip_pend} <= 4'b0000;
      sample <= 16'd0;
      sample_valid <= 1'b0;
      clip <= 1'b0;
    end else begin
      // CIC
      {ce1, ce2, ce3} <= {mod_ce, ce1, ce2};
      if (mod_ce) begin
        i1  <= i1 + (bit_in ? 17'sd1 : -17'sd1);
        cnt <= cnt + 7'd1;
      end
      if (ce1) i2 <= i2 + i1;
      if (ce2) i3 <= i3 + i2;
      if (cic_ev) begin
        d1 <= i3;
        d2 <= c1;
        d3 <= c2;
        primed <= 1'b1;
        if (cic_odd) req_o1 <= 1'b1;
        else         req_e1 <= 1'b1;
      end
      if (e1_ins) req_e1 <= 1'b0;
      if (o1_ins) begin req_o1 <= 1'b0; pend1 <= 1'b1; end

      // runner
      sample_valid <= 1'b0;
      if (mstart) begin
        rdy <= 1'b0;
        opn <= opn + 4'd1;
      end
      case (st)
        S_IDLE:
          if (pend1 || pend2) begin
            stage <= pend2;
            if (pend2) pend2 <= 1'b0;
            else       pend1 <= 1'b0;
            st  <= S_RUN;
            opn <= 4'd0;
            rdy <= 1'b1;
          end
        S_RUN:
          if (mdone) begin
            if (opn == (stage ? 4'd11 : 4'd7)) st  <= S_FIN;
            else                               rdy <= 1'b1;
          end
        default: // S_FIN
          if (stage) begin
            sample       <= res;
            sample_valid <= 1'b1;
            clip         <= clip_pend | acc_sat | (res == 16'h7fff) | (res == 16'h8000);
            clip_pend    <= 1'b0;
            st           <= S_IDLE;
          end else if (fin1_done) begin
            h1par <= !h1par;
            if (h1par) pend2 <= 1'b1;
            if (acc_sat) clip_pend <= 1'b1;
            st <= S_IDLE;
          end
      endcase
      if (cic_ev && cic_sat) clip_pend <= 1'b1;

`ifndef SYNTHESIS
      if (o1_ins && pend1) $display("ERROR decim: HB1 job overrun at %t", $time);
      if (cic_ev && (req_e1 || req_o1)) $display("ERROR decim: CIC ring insert overrun at %t", $time);
      if (o2_ins && pend2) $display("ERROR decim: HB2 job overrun at %t", $time);
      // an even-ring insert must not land between a job's request and its
      // centre-tap op (the centre reads the oldest even word)
      if (e1_ins && (pend1 || (st == S_RUN && !stage && centre)))
        $display("ERROR decim: HB1 even insert before the centre op at %t", $time);
      if (e2_ins && pend2)
        $display("ERROR decim: HB2 even insert before the centre op at %t", $time);
`endif
    end
  end

endmodule

`default_nettype wire
