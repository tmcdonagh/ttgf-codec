# Fallback bench: guitar through B7 on two FPGAs (Task 10)

This bench proves the codec's fallback paths before silicon: the external
op-amp ADC loop (FR-7) and the external DAC filter (FR-10), with the
codec's digital logic on one TT FPGA kit and the B7 pedal on the other.
B7 is the I2S master, as it will be on the real pedal.

- Codec image: `build/tt_um_tmcdonagh_codec.bin`, sha256 `d7d45b3f…8056`
  (rebuild with `fpga/build.sh`; pins in [docs/fpga.md](fpga.md)).
- B7 image: `rev-b7a2.bin` (sha `92cdae61…`) on the existing B7 board, set up
  as in the sister bench doc
  `ai-dev-archive/projects/tinytapeout-sky130/specs/2x2-pedalboard/fpga-bringup.md`.
  Its lessons apply here: PSRAM Pmod CS2 to 3V3 (never floating); codecs
  and this analog board on the battery rail, not USB; **never usbipd the
  RP2350**: use the Windows COM port and `rawrepl.ps1`.
- Both FPGAs run at **12.5 MHz**: fs = 24.414 kHz, BCLK 1.5625 MHz, codec
  `mod_clk` = clk/4 = **3.125 MHz**. The audio band on this bench is
  **20 Hz to 10 kHz** (the chip's 15 kHz at 48 kHz, scaled; the decimator's
  guaranteed-flat passband here is 7.6 kHz, so 7.6 to 10 kHz is in its
  transition band).
- Pass mark (global constraints): **dynamic range ≥ 85 dB, ADC and DAC
  each**, no A-weighting.

> **DECISION NEEDED (Thomas): build NRZ first, or add the QRZ code first?**
>
> The model predicts that the bench as specified (NRZ feedback, today's
> RTL) lands somewhere between **70 and 85 dB**. The flip-flop's
> rising/falling-edge mismatch sets where (ISI; details below). Pass is 85.
>
> - **(a) Build NRZ first and measure.** No RTL change, no new parts beyond
>   this BOM. It answers the real question (how big is a real 74HC74's
>   mismatch) in one session. Cost: if it misses, you rework the loop values
>   (QRZ column) and wait for (b) anyway.
> - **(b) Add the QRZ feedback code first.** RTL: the codec drives
>   coded copies of `adc_fb` and `dac_bit` on the spare `uo[6]`/`uo[7]` (one
>   LUT each, from the clk/4 divider and the bit). The stub, cocotb tests
>   and FPGA image need redoing (about one plan task). Hardware: a 12.5 MHz
>   crystal oscillator for both kits' `clk` (QRZ needs ≤ ~20 ps rms jitter),
>   plus the QRZ values below. Model: immune to edge mismatch; at 3.125 MHz about 85 dB
>   SINAD at -6 dBFS, and DR 91 dB with an ideal clock or 87 dB at 20 ps jitter.
>
> **My recommendation: (a), with the board laid out so the QRZ values drop
> in.** The bench is cheap, and the measured mismatch decides whether (b)
> is needed. The NRZ bench also tells us about the clock jitter, which (b)
> depends on.

## Read this first: what the model says (ruling R22a)

The spec's MCP6004 is too slow, as the review suspected. I built a
continuous-time model of this exact loop, `model/ct_loop.py` (C kernel,
built automatically, with a pure-Python reference; tests in
`model/test_ct_loop.py`). The model includes the op-amp's GBW, slew rate and
output swing, the 74HC74 delay, the pin threshold as comparator
(offset, hysteresis, noise), edge mismatch and clock jitter. Its bitstream
goes through the real decimator (`model.decimator.decimate`) and
`model.analysis.snr_db_pcm`. Run `.venv/bin/python -m model.ct_loop` to
reproduce every number below (about 35 s).

**Op-amp candidates**, with ideal flip-flop edges, no jitter, and the
component values of this document (E12 C0G capacitors). SINAD is at the
given input level re ±1.65 V full scale. DR = SNR at -60 dBFS + 60 dB
(AES17). Band 20 Hz–10 kHz at 3.125 MHz, 20 Hz–15 kHz at 6.144 MHz.

| mod_clk | op-amp | GBW / SR (datasheet, verify) | SINAD -6 dBFS | SINAD -3 dBFS | DR | notes |
|---|---|---|---|---|---|---|
| 3.125 MHz (FPGA) | MCP6004 | 1 MHz / 0.6 V/µs | 77.5 | 74.9 | 88.4 | lag ≈ 0.8 T of loop delay, too much to compensate; 2 % slewing |
| 3.125 MHz | TLV2374 | 3 MHz / 2.4 V/µs | 84.3 | 82.4 | 89.9 | |
| 3.125 MHz | **MCP6024** | 10 MHz / 7 V/µs | **86.6** | **86.2** | **93.0** | no slewing; ideal-op-amp result is 86.4 / 92.5 |
| 6.144 MHz (chip) | MCP6004 | | 67.7 | 61.3 | 88.3 | slews 18 % of the time on int2 |
| 6.144 MHz | TLV2374 | | 81.3 | 79.3 | 91.5 | |
| 6.144 MHz | **MCP6024** | | **89.1** | **88.3** | **93.2** | ideal op-amp: 89.2 / 93.5 |

About 87 dB SINAD at -6 dBFS is the ceiling at 3.125 MHz with a 10 kHz band,
whatever the op-amp. The discrete-time reference loop (`adc_behav`) gets
87.5 dB in the same normalized band. **The MCP6024 reaches that ceiling.**
It is a drop-in for the MCP6004: same DIP-14 quad pinout, RRIO, 2.5–5.5 V.
The MCP6004 only "passes" DR because a -60 dBFS tone never slews it. At guitar
levels it distorts, by 9 dB at 3.125 MHz and 21 dB at 6.144 MHz.

**What actually limits a discrete loop is not the op-amp.** These are the
MCP6024 loop and the DAC at 3.125 MHz, with one impairment added at a time:

| impairment | ADC SINAD -6 | ADC DR | DAC SINAD -6 | DAC DR |
|---|---|---|---|---|
| none (as designed) | 86.6 | 93.0 | 87.0 | 90.3 |
| flip-flop tPLH − tPHL = 0.1 ns | 82.3 | 87.7 | 82.3 | 83.3 |
| tPLH − tPHL = 0.25 ns | 75.4 | 81.4 | 75.8 | 76.0 |
| tPLH − tPHL = 1 ns | 63.6 | 71.3 | 64.1 | 64.5 |
| clock jitter 20 ps rms per edge | 85.8 | 92.0 | 85.5 | 89.4 |
| clock jitter 50 ps rms | 83.8 | 88.7 | 81.4 | 86.2 |
| clock jitter 100 ps rms | 78.8 | 84.7 | 76.3 | 81.5 |
| pin hysteresis 50 mV | 82.1 | 88.5 | | |
| pin threshold mid − 0.4 V / + 0.2 V | 87.2 / 87.3 | 92.8 / 92.8 | | |
| noise on the DAC high level, 1 µV/√Hz | | | 75.9 | 81.4 |

The cause is **data-dependent ISI** in the 1-bit NRZ feedback (and DAC)
waveform. A gate's rising and falling edges never match exactly. Each
rise/fall pair leaves the same small area error, and the number of pairs
follows the signal, so the error is a nonlinear function of the input: 2nd
harmonic plus noise. To hold 85 dB the mismatch must stay below about
**0.1 ns**. A 74HC74's tPLH and tPHL can easily differ by 1 ns, which models
at about 71 dB DR. Two independent implementations give the same
sensitivity: the closed-loop ADC kernel and an open-loop DAC calculation.
At 6.144 MHz it is twice as bad (0.1 ns: 86 dB ADC DR, 78.5 dB DAC DR),
because the error is relative to the period.

So my recommendation:

1. **Recommendation for R22a: use the MCP6024-I/P, not the MCP6004.**
2. Build the bench as wired here (NRZ, no RTL change), with the 74HC74
   reclock on the clean 3.3 V rail. The 74HC74 is not optional: the loop
   needs its Q and /Q (see "why Q and /Q" below). Expect the edge mismatch
   to cap the result somewhere around 70–85 dB, depending on the part you
   get. Measuring it is the point of the bench.
3. If it misses on HD2 or level-dependent noise, the fix that works in the
   model is a **"one rise, one fall per bit" feedback code**
   (`coding="qrz"` in the model). Q goes high at the start of every period and
   low at T/4 (bit 0) or 3T/4 (bit 1). Every period then carries the same
   edge error, so tPLH ≠ tPHL becomes a DC offset (model: no loss at 1 ns
   mismatch, ADC and DAC). The cost is jitter sensitivity: about three
   times the edges at half the swing (20 ps → 86.7 dB ADC DR at 3.125 MHz, 83 dB at
   6.144 MHz). So it wants the **crystal oscillator clock** below, not a
   PLL-made clock. This needs a small RTL addition (the codec emits the
   coded feedback and DAC streams on the spare `uo[6]`/`uo[7]`; one LUT
   each from `div` and the bit). That is a follow-up for Thomas and the
   plan, **not done in Task 10**. QRZ component values are listed so the
   board can take either code.
4. Power the 74HC74 from an **RC-filtered, low-impedance clean rail**
   (1 Ω / 2200 µF), and keep the DAC filter's first resistor at 10 kΩ.
   Any noise on the high level lands in band at half amplitude (DAC:
   1 µV/√Hz costs 9 dB DR). Any signal-correlated load current on that rail
   modulates the level (HD2). See Power.

Op-amp specs, logic delays and all the part numbers below are **from memory,
not from fetched datasheets: verify each before ordering** (marked "verify").

## Block diagram

```
  MCLK 12.5 MHz (B7 uio[0], or one external XO) --+--> B7 clk (if XO)
                                                  +--> codec kit clk
                                                  +--> 74HC74 CLK1, CLK2
                                                  +--> PCM1808 SCKI

  +-------------+  BCLK uio[6], LRCLK uo[4]  +--------------+
  |  B7 kit     |--------------------------->| codec kit    |
  |  rev-b7a2   |  DAC data uo[3]  --------->| ui[0..2]     |
  |  I2S master |<---------------------------| uo[0]        |
  |             |  ADC data uio[1]           |              |
  +------+------+                            | uo[1] fb ----+--> 74HC74 D1 --> Q1, /Q1 --+
         |                                   | uo[2] dac ---+--> 74HC74 D2 --> Q2 --+    |
   PCM5102 (ref DAC, unchanged)              | ui[3] <------+-- Vo2                 |    |
   PCM1808 (ref ADC, for the DAC test)       +--------------+     ^                 |    |
                                                                  |                 v    v
   guitar / sound card --> U1A buffer --> U1B int1 --> U1C int2 --+   U1D DAC filter -> out
                                         (Rf1 from /Q1)  (Rf2 from Q1)   (JP1: Q2 or uo[2])
```

## Clock: shared MCLK, and the open question

Both boards must run from **one** clock. The codec's I2S slave, modulator and
decimator all derive from its `clk`, and B7's BCLK/LRCLK derive from B7's.
Two "12.5 MHz" clocks from two RP2350s would drift, and the codec would
drop or repeat samples. The 74HC74 must clock from that same MCLK net too.

Open question from the spec: can the codec kit's RP2350 leave `clk` high-Z,
so that B7's MCLK can drive it? Procedure:

1. Find the codec FPGA's `clk` net. It is iCE40 package pin 20
   (`set_io clk 20` in `tt_fpga_fabricfoxv2.pcf`), driven by an RP2350 GPIO
   on the demoboard. Look for a test point or via on that net on the
   demoboard/breakout schematic. **Verify on your board**: there is no Pmod
   pin for it.
2. Stop the RP2350 clock and make its pin an input, from the raw REPL
   (`rawrepl.ps1 -Code ...`; check the names with `dir(tt)` /
   `dir(tt.pins)` on your firmware, as they are not confirmed):
   `tt.clock_project_stop()`, then set the project-clock GPIO to input with
   `machine.Pin(<gpio>, machine.Pin.IN)`. In `/config.ini` the codec project's
   section should not set `clock_frequency` (keep the original as
   `/config.ini.bak`, as on the B7 board).
3. **Test before you trust it.** Drive the codec `clk` from B7 `uio[0]`
   through a **330 Ω** resistor (it limits any fight to about 10 mA), and
   scope the codec side. A clean 0–3.3 V square at 12.5 MHz means the pin
   is released. A mid-level step, a stuck level or a second frequency means
   the RP2350 still drives it. If it is clean, swap the 330 Ω for 33 Ω
   (series termination at the B7 end).
4. Check lock: with B7 running, `uo[5]` (mod_clk) is 3.125 MHz and the
   I2S `uo[0]` toggles in step with LRCLK.

If the RP2350 cannot release `clk`, feed **both** boards' `clk` from one
external oscillator. B7 stays I2S master either way (BCLK/LRCLK still come
from B7). That needs B7's `clk` released too (same test on the B7 kit).
Oscillator: 12.500 MHz, 3.3 V CMOS output, DIP-8 or DIP-14 can, with
≤ 5 ps rms period jitter (any decent crystal XO). If 12.5 MHz is hard to
find, a 25.000 MHz 3.3 V XO plus a spare 74HC74 half as a ÷2 toggle (/Q → D)
gives an exact 50 % 12.5 MHz. Wire it as a star: one short wire to each FPGA
`clk` and to the 74HC74 CLK. The XO is also the low-jitter clock that the QRZ
option wants, and it removes the RP2350 PLL's jitter (unknown, but the
model's ≤ 50 ps budget for NRZ is not guaranteed) from the NRZ bench as
well. If neither kit releases `clk`, the external XO does not help (both
RP2350s still drive their `clk`). The simpler way out then is to rebuild
the codec image with its clock taken from a spare `uio` pin and feed B7's
MCLK there. That is an `fpga/build.sh` wrapper change: route the pin
through an `SB_GB` global buffer on the iCE40 and leave the RP2350's `clk`
unused. Not done here.

## Power and grounding

- **Analog 3.3 V (A3V3):** LP2950CZ-3.3 (TO-92, verify) from the battery rail
  (5 V, the same rail as the codecs in the B7 bench) or a 9 V battery.
  Input 1 µF, output 10 µF + 100 nF. Supplies the MCP6024 (pin 4; pin 11 =
  GND) with 100 nF + 10 µF at the pins.
- **Reference 3.3 V (R3V3):** A3V3 → **1 Ω** → R3V3, with **2200 µF**
  electrolytic + 100 nF at the 74HC74 pin 14. The corner is 72 Hz, so the
  LDO's ~0.5 µV/√Hz (verify) is filtered to about 5 µV rms in band
  (−107 dB re full scale). The rail impedance stays ≤ ~1 Ω (+ the LDO's)
  across the band. That matters because U2's supply current follows the
  data, and the current × impedance modulates the high level, i.e. the
  feedback reference and the DAC level (HD2, DAC→ADC crosstalk):
  - ADC: 165 µA into Rf1 from /Q1 vs 24 µA into Rf2 from Q1, so the
    current swings ~140 µA with the bit. Worst case (20–100 Hz, ~1 Ω) that
    is 0.14 mV, about −87 dB re 3.3 V, so roughly HD2 −90 dB at full scale
    and far less at 1 kHz (0.07 Ω). An estimate: the ADC kernel does not
    model it.
  - DAC (when JP1 = reclocked, U2 Q2 drives the filter): the first resistor
    R0 draws (3.3 V − node)/R0 while Q2 is high. That is ~1.65 mA,
    signal-correlated, with the R0 = 1 kΩ this doc first had: 10× the ADC's
    load. **R0 is now 10 kΩ** (and the Sallen-Key is rescaled to 47 kΩ), so
    it is ~165 µA. Checked in the DAC model (`dac_snr(load_r, rail_z)`, at
    -1 dBFS): R0 = 1 kΩ on the old 10 Ω / 470 µF rail (3.2 Ω at 100 Hz)
    gives SINAD **71 dB** against 89.8 dB clean, which looks just like the
    ISI signature. R0 = 10 kΩ on a 1 Ω rail gives 89.5 dB.
  - If you still see DAC level in the ADC output (DAC→ADC crosstalk), the
    next step is a second 74HC74 for the DAC on its own 1 Ω / 2200 µF rail.
- **Mid-rail (VMID, 1.65 V):** 10 kΩ / 10 kΩ from R3V3 to GND, 10 µF + 100 nF
  at the midpoint. It only feeds op-amp + inputs and the 1 MΩ bias, so no
  current flows. Its corner (5 kΩ × 10 µF ≈ 3 Hz) means VMID does **not**
  follow R3V3 in band. In-band R3V3 noise therefore adds to the feedback
  level at about half amplitude and is not cancelled by VMID, which is why
  R3V3 itself is filtered.
- **One ground.** Join both FPGA kits' GND (Pmod pins 5/11), the analog board,
  the sound card and the battery rail at one point near the analog board.
  The kits' 3V3 Pmod pins are **not** used for the analog board.
- Power the analog board **at the same time as** the FPGAs, or first.
  Otherwise the FPGA outputs back-power the 74HC74 through its input clamp
  diodes (the series resistors below limit that current).
- **Wait about 0.2 s after powering the analog board** before releasing
  reset / starting a measurement: R3V3 ramps slowly through the 1 Ω /
  2200 µF filter, and the loop and the 74HC74 need it settled.

## Wiring

TT Pmod convention (check the silkscreen): header pins 1–4 = bits 0–3, 5 =
GND, 6 = 3V3; pins 7–10 = bits 4–7, 11 = GND, 12 = 3V3. IN = ui, OUT = uo,
BIDIR = uio. All logic is 3.3 V and **not 5 V tolerant**.

### B7 kit ↔ codec kit (I2S and clock)

| Signal | B7 pin (Pmod) | → | codec pin (Pmod) | notes |
|---|---|---|---|---|
| MCLK 12.5 MHz | `uio[0]` (BIDIR 1) | → | `clk` (FPGA pin 20 net) and 74HC74 pin 3 + pin 11 | star from B7 pin, 33 Ω series at B7 end, < 10 cm each; also stays on PCM1808 SCKI. Or the XO, see Clock |
| BCLK | `uio[6]` (BIDIR 9) | → | `ui[0]` (IN 1) | also stays on PCM5102 BCK (and PCM1808 BCK) |
| LRCLK | `uo[4]` (OUT 7) | → | `ui[1]` (IN 2) | also stays on PCM5102 LCK (and PCM1808 LRCK) |
| DAC data | `uo[3]` (OUT 4) | → | `ui[2]` (IN 3) | also stays on PCM5102 DIN (reference DAC) |
| ADC data | `uio[1]` (BIDIR 2) | ← | `uo[0]` (OUT 1) | **replaces** PCM1808 DOUT (keep that wire to move back for the DAC test) |
| GND | Pmod 5/11 | — | Pmod 5/11 | plus the common ground point |

### Codec kit ↔ analog board

| Codec pin (Pmod) | Dir | → analog board | notes |
|---|---|---|---|
| `ui[3]` (IN 4) | in | Vo2 (U1C pin 8) via 100 Ω | the pin threshold is the comparator |
| `ui[4]` (IN 7) | in | 3V3 (DIP 5 on) | cfg: external loop. On the FPGA stub the on-chip input is also `ui[3]`, so this is cosmetic, but set it as on the chip |
| `ui[5..7]` (IN 8–10) | in | DIP off | |
| `uo[1]` (OUT 2) | out | 74HC74 pin 2 (1D) via 100 Ω | ADC feedback bit |
| `uo[2]` (OUT 3) | out | 74HC74 pin 12 (2D) via 100 Ω, **and** JP1 "direct" | DAC 1-bit stream |
| `uo[3]` (OUT 4) | out | test point | raw modulator bits (same as `uo[1]`) |
| `uo[4]` (OUT 7) | out | LED + 1 kΩ to GND | clip |
| `uo[5]` (OUT 8) | out | test point | mod_clk 3.125 MHz, scope trigger |

Demoboard DIP switches: the sister doc ran in `ASIC_MANUAL_INPUTS`, where the
DIPs drive `ui`. Put DIPs 1–4 **off** so they do not fight the I2S and loop
signals (the RP2350 keeps only weak ~50 kΩ pull-downs on those pins; a 50 kΩ
load on Vo2 is fine). **Verify how your demoboard's DIPs couple to `ui`**:
if "off" is not high-Z, select a mode in which the RP2350 leaves `ui` alone.

## ADC loop: schematic

U1 = MCP6024-I/P (DIP-14 quad: A 1/2/3, B 7/6/5, C 8/9/10, D 14/13/12;
VDD 4, GND 11). U2 = 74HC74 (DIP-14: 1 /CLR1, 2 D1, 3 CLK1, 4 /PRE1, 5 Q1,
6 /Q1, 7 GND, 8 /Q2, 9 Q2, 10 /PRE2, 11 CLK2, 12 D2, 13 /CLR2, 14 VCC).
U2 pins 1, 4, 10, 13 (all /PRE, /CLR) **tied to R3V3**. VCC 14 = R3V3.

```
 guitar / sound card
   jack tip --C_in 47n--+------------> U1A+ (3)      U1A = unity buffer
                        |              U1A- (2) <--- U1A out (1)   (2 to 1)
                     1M to VMID
                                                              C1
 U1A out (1) --Rin 10k--+                            +--------||--------+
                        |                            |                  |
 U2 /Q1 (6) --Rf1 10k---+---------------------------+-- U1B- (6)       |
                                                        U1B+ (5) = VMID |
                                                        U1B out (7) ----+---> Vo1

                                                              C2    Rz2
 Vo1 (7) -----R2 4.7k---+                            +-----||-----/\/\---+
                        |                            |                    |
 U2 Q1 (5) ---Rf2 68k---+---------------------------+-- U1C- (9)         |
                                                        U1C+ (10) = VMID  |
                                                        U1C out (8) ------+---> Vo2
 Vo2 (8) --100R--> codec ui[3]

 codec uo[1] --100R--> U2 D1 (2)        U2 CLK1 (3) <-- MCLK
```

C2 and Rz2 are in series in U1C's feedback (either order). Rz2 is the
loop-delay compensation: it puts the "direct" term c on Vo2.

### Values

| Ref | FPGA, mod_clk 3.125 MHz (build this) | chip, 6.144 MHz | QRZ option, 3.125 / 6.144 MHz |
|---|---|---|---|
| Rin | 10 kΩ | 10 kΩ | 9.1 kΩ |
| Rf1 (from /Q1) | 10 kΩ | 10 kΩ | 4.7 kΩ |
| C1 | 680 pF C0G | 330 pF | 1.5 nF / 680 pF |
| R2 | 4.7 kΩ | 4.7 kΩ | 4.7 kΩ |
| C2 | 68 pF C0G | 33 pF | 68 pF / 33 pF |
| Rz2 | 2.0 kΩ | 2.7 kΩ | 510 Ω / 1.1 kΩ |
| Rf2 (from Q1) | 68 kΩ | 68 kΩ | 62 kΩ / 51 kΩ |
| C_in, bias | 47 nF film, 1 MΩ | same | same |

Full scale is ±1.65 V at the buffer output (Rin = Rf1). The loop's peak
swings are about ±0.2 V on Vo1 and ±0.55 V on Vo2, so nothing comes near
the rails or the slew limit. Resistors are 1 % metal film. Capacitors are
**C0G/NP0, 5 % or better**. The model loses about 3 dB at -1.5 dBFS if C1
is 5 % low, and gains a little if C1 is high, so pick C1 from the high side
if you sort them. A few pF of board stray on C1/C2 is harmless. That is why
C2 is ≥ 33 pF and not 15 pF.

How the values follow from `adc_behav` (`model/ct_loop.py` docstring has the
algebra). The DT loop is i1 += 0.5(u − v), i2 += 0.5(i1 − v), NTF =
(1 − z⁻¹)². A continuous-time loop with an NRZ pulse delayed by d·T matches
it exactly when the loop filter is −(b/s² + a/s + c), with a/b = 1.5 + d
and c/b = 2 − (1.5 + d)(1 − d) − (1 − d)²/2 (time in units of T). Here
d = (T/4 + 18 ns + 1/(2π·GBW))/T = 0.36 at 3.125 MHz: the 74HC74 captures
uo[1] one clk after the codec changes it (80 ns = T/4), plus its own CLK→Q
delay, plus the op-amp's lag. The 1-bit quantizer is scale-invariant, so
only a/b and c/b matter. The volts were chosen as g1 = 1.65·T/(Rf1·C1) ≈
0.08 V of int1 ramp per period and g2 = T/(R2·C2) ≈ 1, then rounded to
E24/E12. Realised: a/b = 1.89, c/b = 0.62 (3.125 MHz).

The 18 ns is an assumed 74HC74 CLK→Q. At 3.3 V the HC part is more like
25–30 ns (verify). In the model, 28 ns with these 18 ns values costs
nothing at -6 dBFS and ~2 dB at -1.5 dBFS at 3.125 MHz. At 6.144 MHz it
costs 1.6 dB at -6 dBFS and 5 dB at -1.5 dBFS; Rz2 = 3.3 kΩ, Rf2 = 75 kΩ
(the 28 ns design) recovers about half of that. A 74AC74 (≈ 6 ns) is as
good as or better than the table.

**Why Q and /Q:** both integrators invert. The fb → int1 → int2 path flips
the sign twice and the fb → int2 path once, so the two taps need opposite
polarity. The pin comparator does not invert, so the loop needs one more
inversion overall. /Q into int1 and Q into int2 does both. Check: bit 1 →
/Q low → Vo1 rises → Vo2 falls, and bit 1 → Q high → Vo2 falls. A positive
input gives more 1s, so the project's convention holds (bit 1 = +full-scale
feedback). The 74HC74 also puts the feedback level on the clean rail
instead of the FPGA's noisy VCCIO.

**Reclock timing:** the codec changes uo[1] on a clk rising edge (the edge
where mod_clk falls). That same MCLK edge reaches U2 a few ns later than the
codec's output changes, because of the iCE40 input/clock path plus
clock-to-out, typically ≥ 5 ns. So U2 still samples the old value with its
hold time met, and takes the new one 80 ns later. Check with a scope:
U2 Q1 must change 1 clk after uo[1], never on the same edge. If the margin
looks thin, add a little series R/C delay on the D lines, never on CLK.

## DAC filter: schematic

```
 JP1 (direct = codec uo[2] | reclocked = U2 Q2 pin 9; U2 D2 = uo[2], CLK2 = MCLK)
  |
  +--R0 10k-+--R1 47k--+--R2 47k--+-----------> U1D+ (12)
            |          |          |
          C0 470p      C1f 470p   C2f 220p
            |          |          |
           GND         |         GND
                       |
                       +-----------------------+  U1D- (13) tied to U1D out (14)
                                               |
                                   U1D out (14)+--C_out 10u--+--> OUT (sound card / amp)
                                                             |
                                                           47k to GND
```

That is a unity-gain Sallen-Key low-pass (C1f to the output, C2f to ground)
after a passive pole (R0, C0 at 34 kHz). The result is about 3rd order.
The impedances are high on purpose: R0 = 10 kΩ keeps U2's data-correlated
supply current small (see Power). The 47 kΩ Sallen-Key input does load the
pre-pole node: it pulls the pre-pole corner by about 10 %, which is
harmless here (the pole stays well above the Sallen-Key corner) but not
negligible if you recompute the response.

| Ref | FPGA (fs 24.4 kHz) | chip (fs 48 kHz) |
|---|---|---|
| R0 / C0 | 10 kΩ / 470 pF C0G (34 kHz) | 10 kΩ / 220 pF (72 kHz) |
| R1 = R2 | 47 kΩ | 22 kΩ |
| C1f / C2f | 470 pF / 220 pF C0G | 470 pF / 220 pF |
| corner, Q | f0 = 1/(2π R √(C1f C2f)) = 10.5 kHz, Q = ½√(C1f/C2f) = 0.73 | 22.5 kHz, 0.73 |
| C_out / load | 10 µF film or electrolytic / 47 kΩ | same |

Level: the DAC stream swings 0–3.3 V, and the digital modulator's 3/4 input
scale (`model/dac_dsm.py`) makes PCM full scale ±1.24 V peak (0.87 Vrms)
at OUT. That suits a sound card line input or an amp. Start with JP1 =
reclocked. "Direct" is the spec's FPGA-first measurement of the raw pin, and
it carries the FPGA VCCIO noise. The DAC model has the same edge-mismatch
sensitivity as the ADC (table above), so the reclock fixes rail noise but
not ISI. QRZ would fix ISI for the DAC too.

## BOM

All through-hole. Part numbers from memory: **verify each against its
datasheet and stock before ordering**.

| Qty | Ref | Part | Package | Notes |
|---|---|---|---|---|
| 1 | U1 | **MCP6024-I/P** (Microchip) | PDIP-14 | quad, 10 MHz GBW, 7 V/µs, RRIO, 2.5–5.5 V, ~8.7 nV/√Hz (verify). Drop-in for the spec's MCP6004-I/P (1 MHz, 0.6 V/µs: too slow, see model). Alt: MCP6294-E/P (10 MHz, 6.5 V/µs; verify DIP availability). TLV2374IN (3 MHz) is marginal |
| 1 | U2 | **SN74HC74N** (TI) or 74HC74 any vendor | PDIP-14 | dual D-FF, reclock + Q//Q (required). CLK→Q ~18 ns at 3.3 V (verify). Try **SN74AC74N** / 74AHC74N too (faster, 6 ns; verify DIP): the edge-mismatch term varies by part, so it is worth swapping |
| 1 | U3 | LP2950CZ-3.3 | TO-92 | 3.3 V LDO for A3V3. Pinout I believe is **1 = OUT, 2 = GND, 3 = IN** (flat face toward you, leads down). **Verify against the datasheet before soldering**. TO-92 78Lxx regulators (e.g. 78L33) use the same order (1 = OUT, 2 = GND, 3 = IN), but other TO-92 regulators differ, so check the datasheet of whatever part is used |
| 1 | X1 | 12.500 MHz 3.3 V CMOS oscillator (optional, see Clock) | DIP-8/14 can | ≤ 5 ps rms jitter; or 25.000 MHz + a 74HC74 ÷2. 100 nF at its VDD pin |
| 2 | | 14-pin DIP sockets | | |
| 1 | C1 | 680 pF C0G 5 % (330 pF for the chip rate) | radial MLCC | |
| 1 | C2 | 68 pF C0G 5 % (33 pF) | radial MLCC | |
| 1 | C0 | 470 pF C0G (220 pF for the chip rate) | | DAC pre-pole |
| 1 | C1f | 470 pF C0G | | |
| 1 | C2f | 220 pF C0G | | |
| 1 | C_in | 47 nF film | | input coupling |
| 1 | C_out | 10 µF film or bipolar electrolytic | | output coupling |
| 1 | | 2200 µF 6.3 V+ electrolytic | | R3V3 |
| 3 | | 10 µF electrolytic | | A3V3 out, MCP6024 VDD, VMID |
| 1 | | 1 µF | | LDO input |
| 5 | | 100 nF X7R | | LDO output, U1 pin 4, U2 pin 14 (= R3V3), VMID, X1 VDD |
| 2 | Rin, Rf1 | 10 kΩ 1 % metal film | | |
| 2 | DAC R1, R2 | 47 kΩ 1 % (22 kΩ for the chip rate) | | Sallen-Key |
| 2 | | 10 kΩ 1 % | | VMID divider |
| 1 | R2 | 4.7 kΩ 1 % | | |
| 1 | Rz2 | 2.0 kΩ 1 % (2.7 kΩ for the chip rate) | | |
| 1 | Rf2 | 68 kΩ 1 % | | |
| 1 | | 1 MΩ | | input bias to VMID |
| 1 | R0 | 10 kΩ 1 % | | DAC pre-pole (not 1 kΩ: rail load, see Power) |
| 1 | | 47 kΩ | | output load |
| 1 | | 1 Ω | | A3V3 → R3V3 |
| 3 | | 100 Ω | | `ui[3]`, U2 D1, U2 D2 series |
| 1 | | 33 Ω | | MCLK series at B7 |
| 1 | | 330 Ω | | clk release test (temporary) |
| 1 | | 1 kΩ + LED | | clip LED on `uo[4]` |
| 1 | JP1 | 3-pin header + jumper | | DAC direct / reclocked |
| 2 | | 1/4" mono jacks | | in, out |
| 1 | | perfboard ~70 × 90 mm (or stripboard) | | |
| 2 | | 2×6 right-angle Pmod headers (male) + jumper wires | | to the kits' IN/OUT Pmods; short leads |
| 1 | | 2-pin header or screw terminal | | battery rail in |
| 4 | | test-point pins | | Vo1, Vo2, `uo[3]`, `uo[5]` |

QRZ option parts, if that RTL change happens: Rin 9.1 kΩ, Rf1 4.7 kΩ,
C1 1.5 nF, Rz2 510 Ω, Rf2 62 kΩ (3.125 MHz).

Build on perfboard (or stripboard with cut tracks), not a solderless
breadboard. A breadboard's 2–5 pF per contact row and long jumpers are on
the same scale as C2 and the edge timing that matters. Keep the MCLK, D and
Q/Q̄ wires short, and keep U2 next to U1B.

## Measurement (Step 3, Thomas)

Tools: a sound card that records 24-bit/48 kHz, and
`scripts/measure.py` (below). Record at least 5 s per measurement,
`--skip 0.5`. Use the FPGA band: `--band 20 10000`.

Levels: codec full scale is ±1.65 V at the buffer input, so
**-6 dBFS = 0.825 V peak = 0.583 Vrms** and -60 dBFS = 1.17 mVrms. Set the
sound card output with a DMM or scope at 1 kHz.

1. **Bench floor.** Record sound-card loopback. Then the existing chain:
   sine → PCM1808 → B7 (all DIPs off = digital clean) → PCM5102 → sound card.
   That is the reference floor. Both must be well above 85 dB, or the bench
   cannot judge the codec.
2. **Bring-up, no audio.** Load the codec image and do the clock procedure.
   Then **reset the codec after MCLK runs**: press the codec demoboard's
   project reset button, or from the raw REPL pulse `rst_n` low
   (`tt.reset_project(True)` then `tt.reset_project(False)`; check the
   name with `dir(tt)` on your firmware). Scope: `uo[5]` = 3.125 MHz; U2 Q1/Q̄1
   complementary and changing 1 clk after `uo[1]`; Vo1 and Vo2 are small
   triangle-ish waves around 1.65 V and the pin threshold. With no input
   the bitstream on `uo[3]` should look like a ~50 % busy pattern, not
   stuck. Stuck high or low means the loop sign is wrong (Q/Q̄ swapped) or
   a rail is missing.
3. **ADC.** Sine 1 kHz (any frequency; it need not be on a bin) at -6 dBFS
   into the input jack → codec ADC → I2S → B7 clean → PCM5102 → sound card.
   Record `adc_m6.wav`. Then at -60 dBFS: `adc_m60.wav`.
4. **DAC.** Move B7 `uio[1]` back to PCM1808 DOUT. Sine → PCM1808 → B7 clean
   → codec DAC (`ui[2]`) → DAC filter → sound card. Record `dac_m6.wav` and
   `dac_m60.wav`, first with JP1 = reclocked, then direct. For a quick
   audible check without the PCM1808, B7's DIP 8 test tone (94 Hz triangle)
   works, but a triangle is not a measurement signal.
5. **Guitar.** Restore `uio[1]` to the codec. Guitar → codec ADC → B7 (any
   effects) → codec DAC → amp. Compare against the PCM1808/PCM5102 chain by
   ear and on hard strums. The clip LED should only flicker on the hardest
   picking.

Reading the numbers:

```
.venv/bin/python scripts/measure.py adc_m6.wav --band 20 10000
.venv/bin/python scripts/measure.py adc_m60.wav --band 20 10000 --f0 1000 --fullscale-dbfs <L6+6>
```

Same for the DAC files. `--f0 1000` keeps the -60 dBFS tone from being
mistaken for hum or an idle tone. `<L6+6>` is the "tone ... dBFS" level that `adc_m6.wav` reported, + 6 dB: the
recorded level of a codec full-scale sine. The second command prints
**"DR AES17"** = THD+N at -60 dBFS + 60 dB re codec full scale. **Pass:
DR AES17 ≥ 85 dB for the ADC and for the DAC.** Also note SINAD (THD+N) and
THD at -6 dBFS. THD close to the SINAD figure, with HD2 dominant, is the
ISI signature.

## Troubleshooting

| Symptom | Likely cause | Try |
|---|---|---|
| `uo[3]` stuck at 0 or 1, Vo1/Vo2 at a rail | loop sign (Q1 and Q̄1 swapped), missing R3V3 or VMID, U2 /PRE or /CLR floating | check U2 pins 1/4/10/13 high; Q1 (5) → Rf2, Q̄1 (6) → Rf1 |
| big oscillation on Vo2 (hundreds of mV at kHz), noise floor 20 dB up | loop too slow or under-compensated: MCP6004 fitted, Rz2 missing or wrong, C2 far off | fit MCP6024; check C1/C2/Rz2/Rf2 against the table |
| SINAD fine at -20 dBFS, bad at -3 dBFS | overload: integrator clipping, input above full scale | lower the input; check the Vo1/Vo2 peaks (expect ±0.2 / ±0.55 V) |
| strong HD2, noise rising with level; DAC and ADC both affected | flip-flop edge mismatch (ISI), see model table | swap the 74HC74 for a 74AC74/74AHC74 (or another HC74 batch), shorten Q/Q̄ wiring, equal loads on Q and Q̄; then ask for the QRZ RTL option |
| flat noise floor too high, no HD2 | clock jitter (RP2350-derived MCLK), rail noise, ground loop through the sound card | external XO on both `clk`; check the R3V3 RC filter; run the sound card from a laptop on battery |
| DAC direct much worse than reclocked | FPGA VCCIO noise on the `uo[2]` high level (the spec's risk) | use reclocked (the spec's accepted fix) |
| whistles / idle tones at -60 dBFS | 2nd-order 1-bit idle tones (no dither on the bench) | note them; a small DC offset at the input (e.g. 10 MΩ from Vo1's summing node to R3V3) moves them out of band |
| codec silent, or ADC data garbage at B7 | clocks not shared (codec on its own RP2350 clock), BCLK/LRCLK swapped, codec not reset after MCLK started | redo the clock procedure; reset the codec |
| everything glitchy only on USB power | battery rail off on USB (sister doc lesson) | run on the battery rail |

## measure.py

`scripts/measure.py <wav> [--band LO HI] [--channel N] [--skip S] [--f0 HZ]
[--harmonics H] [--fullscale-dbfs X]` prints tone frequency and level, SNR
(harmonics removed), THD+N (= SINAD), THD, in-band noise, and DR.

`model.analysis.snr_db_pcm` refuses a tone that is not on an FFT bin (a
real recording's never is), so measure.py has its **own estimator**. It
finds the tone (Blackman-Harris FFT peak, parabolic interpolation, then
Gauss-Newton on a four-parameter sine fit). It then removes DC, the
fundamental and harmonics 2..H by a time-domain least-squares fit at that
f0. Nothing needs to be bin-centred, so it neither trims nor resamples. It
sums the residual's in-band power with `model.analysis._power_spectrum` (the
same windowed, Parseval-normalized spectrum), so out-of-band noise such as
the DAC's shaped noise cannot leak in. Tests: `scripts/test_measure.py`,
synthetic WAVs with exactly 80 dB in-band SNR at off-bin tones (997.3 Hz
and 1234.567 Hz; int16, int32, float), plus a 24.414 kHz / 10 kHz-band
case with a -85 dBc harmonic, an out-of-band noise case and the DR flag.
All read 80 ± 1 dB (measured 79.8–80.1).

## Results (Thomas, at the bench)

| Date | What | Clock | U2 part | JP1 | SINAD -6 dBFS | THD -6 | DR AES17 | pass? | notes |
|---|---|---|---|---|---|---|---|---|---|
| | bench floor: loopback | | | | | | | | |
| | bench floor: PCM1808 → B7 → PCM5102 | | | | | | | | |
| | codec ADC (ext loop) | | | | | | | | |
| | codec DAC | | | reclocked | | | | | |
| | codec DAC | | | direct | | | | | |
| | guitar through B7 | | | | (by ear) | | | | |

Open question answered? (RP2350 `clk` high-Z: yes / no / how): ______
