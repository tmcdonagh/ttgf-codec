`default_nettype none
`timescale 1ns / 1ps

// DSP bench (test_dsp.py). The clock, mod_ce (= clk/4) and the stimulus run
// in Verilog for speed; cocotb only sets the file names / mode, pulses
// `go` and waits for `done`.
//  decim  : one bit per mod_ce from DSP_BITS_IN ('0'/'1' chars); every
//           sample_valid writes "<hex sample> <clip>" to DSP_DECIM_OUT.
//  dac_dsm: sample_load every 512 clk (first at clk `load_at` after go),
//           samples from DSP_PCM_IN (hex lines); bit_out is recorded at
//           every mod_ce from the second one after go (= the modulator's
//           bit 0: it runs from reset, as if a load of 0 arrived) into
//           DSP_DAC_OUT ('0'/'1' chars), dac_nbits bits in total
//           (loads stop when the pcm file ends; u_min/u_max then track
//           the interpolator).
module tb_dsp ();
  reg clk = 1'b0;
  always #20 clk = ~clk;             // 25 MHz-ish; only the cycle count matters

  reg        rst_n = 1'b0;
  reg        go = 1'b0;              // pulse after rst_n rises
  reg [1:0]  ce_ph = 2'd0;           // mod_ce phase offset vs go
  reg [8:0]  load_at = 9'd0;         // first sample_load, clk after go
  reg [31:0] dac_nbits = 32'd0;      // bits to record (0 = DAC idle)
  reg        decim_on = 1'b0;
  reg        done = 1'b0;

  reg  [1:0]  cdiv = 2'd0;
  reg         armed = 1'b0;          // set by go
  reg         running = 1'b0;        // from the clk before the first mod_ce
  wire        mod_ce = running && (cdiv == ce_ph);
  wire        pre_ce = (cdiv == ce_ph - 2'd1);
  always @(posedge clk) begin
    cdiv <= cdiv + 2'd1;
    if (!rst_n) running <= 1'b0;
    else if (armed && pre_ce) running <= 1'b1;
  end

  // ---------------- decimator ----------------
  reg         bit_in = 1'b0;
  wire [15:0] sample;
  wire        sample_valid, clip;
  decim u_decim (.clk(clk), .rst_n(rst_n), .mod_ce(mod_ce), .bit_in(bit_in),
                 .sample(sample), .sample_valid(sample_valid), .clip(clip));

  // ---------------- DAC ----------------
  reg  [15:0] pcm = 16'd0;
  reg         sample_load = 1'b0;
  wire        bit_out;
  dac_dsm u_dac (.clk(clk), .rst_n(rst_n), .mod_ce(mod_ce), .sample(pcm),
                 .sample_load(sample_load), .bit_out(bit_out));

  integer fbits, fdec, fpcm, fdac, c, r;
  reg     bits_eof = 1'b0;
  reg     dac_rec = 1'b0;
  reg [31:0] nrec = 0;
  reg [8:0]  lcnt = 9'd0;
  reg        lfirst = 1'b1;
  reg [15:0] tmp;
  integer    tail = 0;
  // DAC interpolator range once the pcm file is exhausted (loads stopped)
  reg                loads_done = 1'b0;
  reg signed [23:0]  u_min = 24'sd0, u_max = 24'sd0;
  always @(posedge clk)
    if (!loads_done) begin
      u_min <= u_dac.u;
      u_max <= u_dac.u;
    end else begin
      if (u_dac.u < u_min) u_min <= u_dac.u;
      if (u_dac.u > u_max) u_max <= u_dac.u;
    end

  // bench state is cleared by rst_n (cocotb runs several tests per sim)
  always @(negedge rst_n) begin
    armed = 1'b0; done = 1'b0; tail = 0; nrec = 0; lfirst = 1'b1; lcnt = 9'd0;
    dac_rec = 1'b0; bits_eof = 1'b0; sample_load = 1'b0;
    loads_done = 1'b0;
  end

  always @(posedge go) begin
    if (decim_on) begin
      fbits = $fopen("dsp_bits_in.txt", "rb");
      fdec  = $fopen("dsp_decim_out.txt", "w");
    end
    if (dac_nbits != 0) begin
      fpcm = $fopen("dsp_pcm_in.txt", "r");
      fdac = $fopen("dsp_dac_out.txt", "wb");
    end
    bits_eof = !decim_on;
    armed    = 1'b1;
  end

  // decimator stimulus: next bit on the cycle of each mod_ce
  always @(posedge clk) begin
    if (armed && decim_on && !bits_eof && pre_ce) begin
      c = $fgetc(fbits);
      if (c < 0) bits_eof = 1'b1;
      else bit_in <= (c == "1");
    end
    if (running && decim_on && sample_valid)
      $fwrite(fdec, "%04x %0d\n", sample, clip);
  end

  // DAC stimulus: sample_load every 512 clk starting at load_at
  always @(posedge clk) begin
    sample_load <= 1'b0;
    // rst_n gate: on the first clk of a reset, `running` is still 1 from
    // the previous test and must not re-arm dac_rec after the negedge clear
    if (!rst_n) dac_rec <= 1'b0;
    else if (running && dac_nbits != 0) begin
      if (lfirst ? (lcnt == load_at) : (lcnt == 9'd511)) begin
        r = $fscanf(fpcm, "%h\n", tmp);
        if (r == 1) begin
          pcm <= tmp;
          sample_load <= 1'b1;
        end else
          loads_done <= 1'b1;
        lfirst <= 1'b0;
        lcnt <= 9'd0;
      end else
        lcnt <= lcnt + 9'd1;
      if (mod_ce) begin
        if (dac_rec && nrec < dac_nbits) begin
          $fwrite(fdac, "%c", bit_out ? "1" : "0");
          nrec <= nrec + 1;
        end
        dac_rec <= 1'b1;
      end
    end
  end

  // done: inputs exhausted (+ a frame of tail for the decimator pipeline)
  always @(posedge clk) begin
    if (running && !done && bits_eof && (dac_nbits == 0 || nrec >= dac_nbits)) begin
      tail = tail + 1;
      if (tail == 2048) begin
        if (decim_on) begin $fclose(fbits); $fclose(fdec); end
        if (dac_nbits != 0) begin $fclose(fpcm); $fclose(fdac); end
        done <= 1'b1;
      end
    end
  end
endmodule
