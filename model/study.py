"""Area-vs-quality study for the on-chip ADC front end (Task 5).

    .venv/bin/python -m model.study          # writes docs/study.md + PNG

Sweeps the first-integrator sampling cap c_samp (20 fF..2 pF) and the
op-amp size multiplier m (m parallel copies of the reference folded-cascode
OTA, i.e. m x current, m x gm), runs adc_behav -> decimate -> snr_db_pcm for
each point, and prices each point with the area model below.  Every number
used is a named constant with its source next to it.
"""
from dataclasses import dataclass
import math
import os
import sys

import numpy as np

from model.adc_behav import FS, FS_MOD, K_B, OSR, NoiseParams, adc_modulate
from model.analysis import snr_db_pcm
from model.decimator import decimate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")

# ---------------------------------------------------------------- sources
# Reference OTA: github.com/chennakeshavadasa/LPCAS_TTGF0P3_TP1 @ 823d255
# (2026-07-17).  Bounding box of cell `combined$1` (the OTA itself, without
# the pin straps to the tile edge) in SCH/XSCHEM_LAYOUT/
# TTGF0P3_LPCAS_FC_OTA.gds.gz, measured with gdstk 0.9.52 (measure_ota_gds).
OTA_REPO = "chennakeshavadasa/LPCAS_TTGF0P3_TP1 @ 823d255"
OTA_W_UM, OTA_H_UM = 37.995, 56.560
OTA_AREA = OTA_W_UM * OTA_H_UM                 # 2149.0 um^2
OTA_COMP_FRAC = 0.271      # COMP (active) layer 22/0 area / bbox, measured
OTA_FIXED_FRAC = 0.5       # ASSUMPTION: half the bbox is fixed overhead
OTA_I_REF = 15e-6          # README "~15 uA typical"
OTA_UGB_REF = 100e3        # README "UGB ~100 kHz", STB testbench load 50 pF
OTA_CL_REF = 50e-12
GM_REF = 2 * math.pi * OTA_UGB_REF * OTA_CL_REF   # 31.4 uS
OTA_SWING = (0.5, 3.0)     # README output swing -> V_CLIP 1.15 V at 1.65 V
FC_REF = 10e3              # ASSUMPTION: flicker corner of the m=1 OTA, CT.
                           # Input pair (spice netlist XM16/XM11, schematic
                           # m=4): NMOS W/L = 8.5/1 um x 4 = 34 um^2 each;
                           # generic Kf 1e-25..1e-24 V^2F gives a pair-only
                           # corner ~1..10 kHz; tail/folding devices add more.
FC_PESSIMISTIC = 100e3     # sensitivity case (small GF180 devices)
OTA_PAIR_WL_UM2 = 8.5 * 1.0 * 4

# MIM: gf180mcuD magic tech (libs.tech/magic/gf180mcuD.tech:4176) extracts
# the MiM layer as cap_mim_2f0_m4m5_noshield; its ngspice model
# (libs.tech/ngspice/sm141064_mim.ngspice:252-254) gives c_cox = 1.99e-3 F/m^2
# and c_capsw = 2.383e-10 F/m.  DRC (gf180mcuD.tech:3178-3196): top plate
# min width 5 um (MIMTM.8a), spacing 0.6 um (MIMTM.6), bottom-plate overlap
# 0.6 um (MIMTM.3), MiM to unrelated metal4 1.2 um (MIMTM.1).
PDK = ("~/.ciel/ciel/gf180mcu/versions/54435919abffb937387ec956209f9cf5fd2dfbee"
       "/gf180mcuD/libs.tech")
MIM_AREA_FF_UM2 = 1.99
MIM_PERI_FF_UM = 0.2383
MIM_MIN_SIDE = 5.0
MIM_OVH_UM = 2.4           # per side length: 2 x 0.6 overlap + 1.2 spacing
MIM_C_MIN = (MIM_AREA_FF_UM2 * 25 + MIM_PERI_FF_UM * 20) * 1e-15  # 54.5 fF

# Digital cell area (docs/area.md).  DIG_TASK4 / DIG_CENTRAL / DIG_HIGH are
# the Task 4 early estimate (kept as the Task 5 record); DIG_CODEC_CORE is
# the as-built `codec_core` (Task 8, re-measured at the final review after
# the dac_dsm run-from-reset change; generic yosys flow, no CTS/buffers) and
# drives the fit and the recommendation.
DIG_TASK4 = 136_454
DIG_CENTRAL = 145_000
DIG_HIGH = DIG_TASK4 * 1.2
DIG_CODEC_CORE = 104_118
CTS_BUF = (0.05, 0.15)     # P&R buffers + clock tree, fraction of cells
DIG_UTIL = 0.60
DIE_2X2 = 711.20 * 325.36
DIE_3X2 = 1075.76 * 325.36

# Allowances.  The brief's initial 2 x OTA was too small: the input buffer
# and the reference buffer each re-charge the 500 fF-class sampling cap
# every 81 ns, so each is budgeted at the first integrator's size (m1); the
# output stage (audio-rate, off-chip load) stays at 1 x OTA.
ALLOW_BUF_LIKE_INT1 = 2    # input buffer + reference buffer, each ota(m1)
ALLOW_OTAS = 1             # output stage, 1 x reference OTA
COMP_SW_AREA = 0.5 * OTA_AREA   # ASSUMPTION: latch comparator, switches, clk
ROUTING = 0.10

# Settling: half period of 6.144 MHz, settle to 0.1 % (7 tau)
T_HALF = 0.5 / FS_MOD
F_CL_REQ = 7 / (2 * math.pi * T_HALF)          # 13.7 MHz closed loop
C_PAR = 0.2e-12            # ASSUMPTION: parasitic at op-amp in/out nodes

# Other non-idealities at their nominal (assumed) values in the sweep
COMP_OFFSET = 20e-3
COMP_HYST = 10e-3
JITTER = 100e-12
VREF_NOISE = 10e-6

C_SWEEP = [20e-15, 50e-15, 100e-15, 200e-15, 500e-15, 1e-12, 2e-12]
M_SWEEP = [1, 2, 4, 8, 16]
F0 = 1000
N_PCM = 4800
LEAD = 480
AMP_DBFS = -6.0
DR_DBFS = -60.0
TARGET_DR = 91.0           # dB (-60 dBFS method): 6 dB over the 85 dB bench
                           # mark (margin for unmodelled buffer/bench noise)
SENS_C = [200e-15, 500e-15, 1e-12]   # flicker-sensitivity rerun
SEEDS = (0, 1, 2)          # noise seeds averaged (in power) per point


def measure_ota_gds(path, cell="combined$1"):
    """Bounding box (w, h) in um of `cell` in a (possibly .gz) GDS."""
    import gzip
    import tempfile
    import gdstk
    if path.endswith(".gz"):
        with gzip.open(path) as f, tempfile.NamedTemporaryFile(
                suffix=".gds", delete=False) as t:
            t.write(f.read())
            path = t.name
    lib = gdstk.read_gds(path)
    c = next(c for c in lib.cells if c.name == cell)
    (x0, y0), (x1, y1) = c.bounding_box()
    return x1 - x0, y1 - y0


def ota_area(m):
    return OTA_AREA * (OTA_FIXED_FRAC + (1 - OTA_FIXED_FRAC) * m)


def mim_area(c):
    """Footprint (um^2) of one MIM cap of value c (F), incl. DRC margins."""
    cf = max(c, MIM_C_MIN) * 1e15
    a, b = MIM_AREA_FF_UM2, 4 * MIM_PERI_FF_UM
    s = max((-b + math.sqrt(b * b + 4 * a * cf)) / (2 * a), MIM_MIN_SIDE)
    return (s + MIM_OVH_UM) ** 2


@dataclass
class Design:
    c: float
    m1: int
    fc: float = FC_REF

    # Cap inventory from adc_behav's loop.  int1 uses the SHARED-cap
    # topology (ruling R14): Cs samples Vin, then is dumped onto +-Vref, so
    # it is also the 1-bit feedback DAC cap (a1 = b1 = Cs/Ci = 1/4).  int2
    # has unequal input/feedback gains (1/4, 1/8), so separate Cs2, Cdac2.
    @property
    def c2(self):
        return max(self.c / 4, MIM_C_MIN)

    @property
    def caps(self):
        c, c2 = self.c, self.c2
        return [c, 4 * c, c2, c2 / 2, 4 * c2]

    def _stage(self, stage):
        """(signal cap, total cap at the virtual ground excl. Cp, Ci)."""
        if stage == 1:
            return self.c, self.c, 4 * self.c
        return self.c2, 1.5 * self.c2, 4 * self.c2

    def load(self, stage):
        _, cin, ci = self._stage(stage)
        nxt = self.c2 + 0.5 * self.c2 if stage == 1 else 0.0  # comp ~ 0
        cl = ci * (cin + C_PAR) / (ci + cin + C_PAR) + nxt + C_PAR
        beta = ci / (ci + cin + C_PAR)
        return cl, beta

    def noise_gain(self, stage=1):
        """Op-amp noise input referral g = (Cs + Cp)/Cs (shared Cs)."""
        cs, cin, _ = self._stage(stage)
        return (cin + C_PAR) / cs

    def m_req(self, stage):
        cl, beta = self.load(stage)
        gm = 2 * math.pi * (F_CL_REQ / beta) * cl
        return gm / GM_REF

    @property
    def m2(self):
        return max(1, 2 ** math.ceil(math.log2(max(self.m_req(2), 1))))

    @property
    def settles(self):
        return self.m1 >= self.m_req(1)

    @property
    def cap_area(self):
        return sum(mim_area(c) for c in self.caps)

    @property
    def mod_area(self):
        return (self.cap_area + ota_area(self.m1) + ota_area(self.m2)
                + COMP_SW_AREA)

    @property
    def analog_area(self):
        return (self.mod_area + self.allow_area) * (1 + ROUTING)

    @property
    def allow_area(self):
        return (ALLOW_BUF_LIKE_INT1 * ota_area(self.m1)
                + ALLOW_OTAS * OTA_AREA)

    def noise_params(self):
        """SC integrator: op-amp thermal noise is sampled (folds), giving a
        per-sample variance g^2 * (8/3) kT beta / CL independent of gm, with
        g = (Cs + Cp)/Cs the input referral (same Cp as in beta and CL).
        Flicker (CT density) vn_ref^2 * fc / m, also times g^2."""
        T = 300.0
        cl, beta = self.load(1)
        g2 = self.noise_gain(1) ** 2
        var_w = g2 * (8 / 3) * K_B * T * beta / cl
        s_w = var_w / (FS_MOD / 2)                      # V^2/Hz equivalent
        vn_ref2 = 2 * 16 * K_B * T / (3 * GM_REF)       # (37 nV/rtHz)^2
        k1 = g2 * vn_ref2 * self.fc / self.m1            # V^2 (PSD = k1/f)
        return NoiseParams(c_samp=self.c, opamp_vn=math.sqrt(s_w),
                           opamp_fc=k1 / s_w, comp_offset=COMP_OFFSET,
                           comp_hyst=COMP_HYST, jitter_rms=JITTER,
                           vref_noise=VREF_NOISE, T=T)


def tone(n_pcm, swing=1.4, amp_dbfs=AMP_DBFS):
    t = np.arange(n_pcm * OSR) / FS_MOD
    return swing * 10 ** (amp_dbfs / 20) * np.sin(2 * np.pi * F0 * t + 0.3)


def measure(p, seeds=SEEDS, amp_dbfs=AMP_DBFS):
    """(SNR 20..15k dB at amp_dbfs, noise 15..24 kHz in dBFS), noise powers
    averaged over `seeds`."""
    snr, hf = [], []
    for seed in seeds:
        x = tone(LEAD + N_PCM, p.swing, amp_dbfs)
        y = decimate(adc_modulate(x, p, seed=seed))
        y = y[LEAD:LEAD + N_PCM]
        snr.append(snr_db_pcm(y, F0, FS))
        hf.append(snr_db_pcm(y, F0, FS, band=(15000, 23990)))
    pw = lambda v: -10 * np.log10(np.mean(10 ** (-np.asarray(v) / 10)))
    return pw(snr), amp_dbfs - pw(hf)


def measure_dr(p, seeds=SEEDS):
    """Dynamic range (dB), AES17-style: SNR+N of a -60 dBFS 1 kHz tone
    + 60 dB, 20 Hz..15 kHz, unweighted."""
    return measure(p, seeds, DR_DBFS)[0] - DR_DBFS


def die_needed(analog, digital):
    return digital / DIG_UTIL + analog


def dig_max_2x2(analog):
    return DIG_UTIL * (DIE_2X2 - analog)


def fit_as_built(analog):
    need = die_needed(analog, DIG_CODEC_CORE)
    return "2x2" if need <= DIE_2X2 else "3x2" if need <= DIE_3X2 else "no"


def fit_text(a, dm):
    """Recommendation sentence on the die, from the as-built digital."""
    need = die_needed(a, DIG_CODEC_CORE)
    margin = dm / DIG_CODEC_CORE - 1
    if need <= DIE_2X2:
        util = DIG_CODEC_CORE / (DIE_2X2 - a)
        return (f"With the as-built digital ({DIG_CODEC_CORE:,} um^2 of "
                f"cells) this point **fits 2x2**: die needed "
                f"{fmt_k(need)} of {fmt_k(DIE_2X2)} um^2 at "
                f"{DIG_UTIL:.0%} utilization (it would still fit at a utilization "
                f"as low as {util:.0%}); "
                f"the 2x2 holds up to {fmt_k(dm)} of cells here, a digital "
                f"margin of {margin:.1%} before clock tree and P&R buffers "
                f"({CTS_BUF[0]:.0%}-{CTS_BUF[1]:.0%}). That margin is thin "
                "and shrinks to single digits if the first op-amp has to "
                "double (see Risks), so trial-harden codec_core (R22b) "
                "before committing to 2x2; 3x2 "
                f"({fmt_k(DIE_3X2)} um^2) remains the fallback.")
    return (f"With the as-built digital ({DIG_CODEC_CORE:,} um^2 of cells) "
            f"this point needs {fmt_k(need)} um^2 and does not fit 2x2 "
            f"({fmt_k(DIE_2X2)}; the 2x2 holds only {fmt_k(dm)} of cells "
            f"here, {margin:.1%}); plan on 3x2 ({fmt_k(DIE_3X2)} um^2).")


def run():
    ideal = measure(NoiseParams()) + (measure_dr(NoiseParams()),)
    rows = []
    for c in C_SWEEP:
        for m in M_SWEEP:
            d = Design(c, m)
            if not d.settles:
                continue
            snr, hf = measure(d.noise_params())
            d.dr = measure_dr(d.noise_params())
            rows.append((d, snr, hf))
            print(f"c={c*1e15:6.0f} fF m={m:2d} m2={d.m2} "
                  f"area={d.analog_area:8.0f} SNR={snr:6.2f} DR={d.dr:6.2f} "
                  f"hf={hf:7.2f}",
                  file=sys.stderr)
    sens = []
    for c in SENS_C:
        for m in M_SWEEP:
            d = Design(c, m, fc=FC_PESSIMISTIC)
            if not d.settles or m > 16:
                continue
            d.dr = measure_dr(d.noise_params())
            sens.append((d, measure(d.noise_params())[0]))
    return ideal, rows, sens


def plot(ideal, rows, path, pick=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ramp = {1: "#84b9f3", 2: "#519ced", 4: "#257de0", 8: "#1b64be",
            16: "#0e3d7e"}
    fig, ax = plt.subplots(figsize=(8, 5), dpi=120)
    for m in M_SWEEP:
        pts = [(d.analog_area / 1e3, s, d.c) for d, s, _ in rows if d.m1 == m]
        if not pts:
            continue
        x, y, c = zip(*pts)
        ax.plot(x, y, "-o", lw=2, ms=6, color=ramp[m],
                label=f"op-amp m={m} ({m * 15} uA)")
    for d, s, _ in rows:          # label each c once, at its smallest m
        if d.m1 == min(e.m1 for e, _, _ in rows if e.c == d.c):
            ax.annotate(f"{d.c * 1e15:.0f} fF", (d.analog_area / 1e3, s),
                        textcoords="offset points", xytext=(6, -12),
                        fontsize=8, color="#444")
    if pick is not None:
        d, s, _ = pick
        ax.plot(d.analog_area / 1e3, s, "o", ms=14, mfc="none", mec="#f47230",
                mew=2)
        ax.annotate("recommended", (d.analog_area / 1e3, s),
                    textcoords="offset points", xytext=(10, 6),
                    fontsize=8, color="#444")
    ax.axhline(ideal[0], color="#9c9c9c", ls="--", lw=1)
    x0 = min(d.analog_area for d, _, _ in rows) / 1e3
    ax.text(x0, ideal[0] + 0.3,
            f"noiseless ceiling {ideal[0]:.1f} dB (1-bit 2nd order + int16)",
            fontsize=8, color="#555")
    ax.axhline(79, color="#9c9c9c", ls=":", lw=1)
    ax.text(x0 + 20, 79.3,
            "85 dB DR pass mark (= 79 dB at -6 dBFS)", fontsize=8,
            color="#555")
    ax.set_ylim(72, 92)
    ax.set_xlabel("estimated analog area, 1000 um^2 (modulator + allowances "
                  "+ 10 % routing)")
    ax.set_ylabel("SNR, 20 Hz-15 kHz, 1 kHz at -6 dBFS (dB)")
    ax.set_title("ADC in-band SNR vs analog area (sweep of c_samp and op-amp "
                 "size)", fontsize=10)
    ax.grid(True, which="both", color="#e6e6e6", lw=0.6)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.legend(fontsize=8, frameon=False, loc="lower right",
              bbox_to_anchor=(0.85, 0.02))
    fig.tight_layout()
    fig.savefig(path)


def fmt_k(a):
    return f"{a / 1e3:,.1f}k"


def report(ideal, rows, path_md, png_name, sens=()):
    L = []
    w = L.append
    best = [r for r in rows if r[0].dr >= TARGET_DR]
    pick = min(best, key=lambda r: r[0].analog_area) if best else None
    w("# ADC area-vs-quality study (Task 5)\n")
    w("Generated by `.venv/bin/python -m model.study` (model/study.py); "
      "rerun it after changing any constant. Numbers are estimates for "
      "choosing a target, not sign-off values.\n")
    w("## What this answers\n")
    w("How good should the on-chip ADC front end be? Better means a bigger "
      "sampling capacitor (less kT/C hiss) and bigger op-amps (faster "
      "settling, less flicker noise), and that costs silicon. The question "
      "that matters for Tiny Tapeout is whether it still fits in 2x2 tiles "
      "next to the digital filters, or forces 3x2.\n")
    w("Signal chain modelled: input (volts about mid-rail, +-1.4 V full "
      "scale) -> 2nd-order 1-bit switched-capacitor modulator at 6.144 MHz "
      "(model/adc_behav.py, with noise) -> the real integer decimator "
      "(model/decimator.py) -> int16 PCM at 48 kHz -> SNR over 20 Hz-15 kHz "
      "(model.analysis.snr_db_pcm). Two numbers per point: SNR of a 1 kHz "
      "tone at -6 dBFS, and dynamic range (DR) = SNR of a 1 kHz tone at "
      "-60 dBFS + 60 dB, the AES17-style method datasheets use. Both are "
      "unweighted over 20 Hz-15 kHz.\n")
    w("Topology assumed (ruling R14): single-ended switched-capacitor "
      "integrators. In the first integrator the sampling cap Cs is shared "
      "with the 1-bit feedback DAC: phase 1 samples Vin onto Cs, phase 2 "
      "dumps Cs onto +Vref or -Vref (chosen by the comparator) into the "
      "integrating cap Ci = 4 Cs. That gives the loop's a1 = b1 = 1/4 with "
      "one cap, so there is no separate Cdac and the kT/C is 2kT/Cs per "
      "sample. The second integrator's input and feedback gains differ "
      "(1/4 and 1/8), so it has separate Cs2 and Cdac2.\n")

    pd = pick[0] if pick else None
    w("## Headline\n")
    w("| | DR (-60 dBFS method) | SNR at -6 dBFS |")
    w("|---|---|---|")
    w(f"| PCM1808 datasheet | 99 dB "
      "(A-weighted, 20 Hz-20 kHz, 24-bit output) | - |")
    w("| 16-bit I2S word alone, theory | ~98 dB undithered over the full "
      "24 kHz; ~93 dB with TPDF dither | - |")
    w(f"| This chain, noiseless analog (best case) | {ideal[2]:.1f} dB | "
      f"{ideal[0]:.1f} dB |")
    if pd:
        w(f"| This chain, recommended point ({pd.c * 1e15:.0f} fF, m={pd.m1}) "
          f"| **{pd.dr:.1f} dB** | **{pick[1]:.1f} dB** |")
    w("| Bench pass mark (spec fallback) | 85 dB | - |")
    w("")
    w("Plainly: **the 16-bit I2S link caps this codec's best case near "
      "93-96 dB DR** as datasheets measure it (20 kHz band, dither, real "
      "filters), whatever the analog does. The noiseless "
      f"{ideal[2]:.1f} dB above is measured over 20 Hz-15 kHz, which reads "
      "about 1-2 dB kinder than a 20 kHz band. So the PCM1808's 99 dB "
      "(which also gains ~2-3 dB from A-weighting and uses a 24-bit "
      "output) is not reachable and is not the target. The 1-bit "
      "2nd-order modulator lands in the same range on its own, so the two "
      "limits are matched. The analog choice below trades a few dB inside "
      "that ceiling against area.\n")

    w("## The curve\n")
    w(f"![SNR vs area]({png_name})\n")
    w(f"Noiseless ceiling: **{ideal[0]:.1f} dB** at -6 dBFS (DR "
      f"{ideal[2]:.1f} dB). It is set by the architecture, not the analog: "
      "the 1-bit 2nd-order modulator leaves about -102 dBFS of quantization "
      "noise in 20 Hz-15 kHz, and the 16-bit output word adds about "
      "-101 dBFS of rounding noise. Analog noise only adds on top of that, "
      "so beyond about 85-87 dB extra area buys very little.\n")

    w("## Sweep table\n")
    w("Only points whose op-amp is big enough to settle in half a clock "
      "(0.1 % in 81 ns) are listed; smaller op-amps for that capacitor are "
      "physically invalid. m = op-amp size as multiples of the reference "
      "OTA (m x 15 uA, m x gm). m2 = second-integrator op-amp size "
      "(chosen automatically for settling). \"m needed\" is the settling "
      "minimum before rounding up to a power of two (a non-power-of-two "
      "op-amp, e.g. m = 6 for 1 pF, would save a little area).\n")
    w("| c_samp | op-amp m (I) | m needed | m2 | caps um^2 | analog um^2 | SNR @-6 dBFS | "
      f"DR (-60 dBFS) | noise 15-24 kHz | die needed, Task 4 dig 136k / 145k / 164k | fits (Task 4) "
      f"| die needed, as-built dig {fmt_k(DIG_CODEC_CORE)} | fits (as-built) |")
    w("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for d, s, hf in rows:
        a = d.analog_area
        need = [die_needed(a, dg) for dg in (DIG_TASK4, DIG_CENTRAL,
                                              DIG_HIGH)]
        fit = ("2x2" if need[0] <= DIE_2X2 else
               "3x2" if need[2] <= DIE_3X2 else
               "3x2 (not at +20 %)" if need[0] <= DIE_3X2 else "no")
        nb = die_needed(a, DIG_CODEC_CORE)
        w(f"| {d.c * 1e15:.0f} fF | {d.m1} ({d.m1 * 15} uA) | "
          f"{d.m_req(1):.1f} | {d.m2} | "
          f"{d.cap_area:,.0f} | {a:,.0f} | {s:.1f} dB | {d.dr:.1f} dB | "
          f"{hf:.1f} dBFS | {' / '.join(fmt_k(n) for n in need)} | {fit} | "
          f"{fmt_k(nb)} | {fit_as_built(a)} |")
    w("")
    w(f"Noiseless reference: SNR {ideal[0]:.1f} dB, DR {ideal[2]:.1f} dB, 15-24 kHz noise "
      f"{ideal[1]:.1f} dBFS. 2x2 die = {DIE_2X2:,.0f} um^2, 3x2 = "
      f"{DIE_3X2:,.0f} um^2. \"die needed\" = digital cell area / "
      f"{DIG_UTIL:.0%} utilization + analog area, for the Task 4 estimate, "
      f"its central and +20 % values, and the Task 8 as-built codec_core "
      f"({DIG_CODEC_CORE:,} um^2, no CTS/buffers). Noise averaged over "
      f"{len(SEEDS)} seeds per point: expect about +-0.2 dB scatter.\n")

    w("### 15-24 kHz output noise floor\n")
    hfs = [hf for _, _, hf in rows]
    inb = AMP_DBFS - ideal[0]
    w("The column \"noise 15-24 kHz\" is the integrated PCM noise between "
      "15 kHz and 24 kHz (Nyquist), in dBFS. This band is outside the "
      "guaranteed passband: the decimator only rejects images that fold into "
      "0-15 kHz (ruling R7), and shaped modulator noise from 24-33 kHz folds "
      "into 15-24 kHz with only about -48 dB of rejection. Measured: "
      f"{ideal[1]:.1f} dBFS noiseless and {min(hfs):.1f} to {max(hfs):.1f} "
      "dBFS across the sweep, versus an in-band (20 Hz-15 kHz, 15 kHz wide) "
      f"noiseless floor of {inb:.1f} dBFS. So the 9 kHz-wide band above the "
      f"audio carries about {ideal[1] - inb + 10 * math.log10(15 / 9):.0f} dB "
      "more noise per Hz than the audio band, mostly folded quantization "
      "noise, and still far below full scale. In the pedal's "
      "distortion it could intermodulate into the audio band, but at "
      f"{max(hfs):.0f}..{min(hfs):.0f} dBFS that product would sit well below the in-band floor "
      "for any realistic distortion; if it ever matters, a 15 kHz digital "
      "low-pass after the ADC removes it at no analog cost.\n")

    w("## Area model, per block\n")
    w("| Block | Model | Source |")
    w("|---|---|---|")
    w(f"| Op-amp (each integrator) | reference OTA bbox {OTA_W_UM:.3f} x "
      f"{OTA_H_UM:.3f} um = {OTA_AREA:,.0f} um^2 at m=1; area(m) = "
      f"{OTA_AREA:,.0f} x ({OTA_FIXED_FRAC} + {1 - OTA_FIXED_FRAC} m) | "
      f"{OTA_REPO}, cell `combined$1` in SCH/XSCHEM_LAYOUT/"
      "TTGF0P3_LPCAS_FC_OTA.gds.gz, measured with gdstk (`measure_ota_gds`). "
      f"Active (COMP) layer is {OTA_COMP_FRAC:.0%} of the bbox; the 50/50 "
      "fixed/scaling split is an assumption. |")
    w(f"| Capacitors | MIM {MIM_AREA_FF_UM2} fF/um^2 + {MIM_PERI_FF_UM} "
      f"fF/um perimeter; square plate side s, footprint (s + "
      f"{MIM_OVH_UM} um)^2; minimum 5 x 5 um = {MIM_C_MIN * 1e15:.1f} fF | "
      f"`{PDK}/ngspice/sm141064_mim.ngspice` lines 252-254 "
      "(cap_mim_2f0_m4m5_noshield: c_cox = 1.99e-3 F/m^2, c_capsw = "
      "2.383e-10 F/m), the device the gf180mcuD magic tech extracts "
      "(`magic/gf180mcuD.tech` line 4176); DRC MIMTM.8a/.6/.3/.1 in "
      "`magic/gf180mcuD.tech` lines 3178-3196. |")
    w("| Cap inventory | int1: Cs = c (shared with the DAC, R14), Ci = 4c; "
      "int2: Cs2 = c2 = max(c/4, min MIM), Cdac2 = c2/2, Ci2 = 4 c2 | the "
      "loop scaling in model/adc_behav.py (integrators peak < 1 V) |")
    w(f"| Comparator, switches, clocking | {COMP_SW_AREA:,.0f} um^2 "
      "(0.5 x OTA) | assumption |")
    w("| Input buffer + reference buffer | 2 x op-amp at the first "
      "integrator's size, 2 x area(m1) | each must re-charge Cs every "
      "81 ns, so they need the same speed as the integrator (raised from "
      "the brief's initial 2 x OTA after review). A large off-chip-style "
      "reference decap instead would be about +10k um^2 of MIM. |")
    w(f"| Output stage | 1 x OTA = {OTA_AREA:,.0f} um^2 | audio-rate, "
      "allowance |")
    w(f"| Routing | +{ROUTING:.0%} on all analog | brief allowance |")
    w(f"| Digital | as-built codec_core {DIG_CODEC_CORE:,} um^2 cells (Task 8; "
      f"Task 4 estimate {DIG_TASK4:,} +-20 %, central ~145k) at "
      f"{DIG_UTIL:.0%} utilization | docs/area.md |")
    w("")
    w("Caps sit on metal 4/5, so they could in principle stack over "
      "transistors; this study assumes they don't (conservative). Caps "
      "below 54.5 fF use the minimum MIM size (a MOM cap could be smaller, "
      "but the area is negligible either way).\n")

    w("## Noise model and assumptions\n")
    cl, beta = Design(500e-15, 4).load(1)
    w("Assumed switched-capacitor (SC) integrators. Per modulator sample, "
      "referred to the input:\n")
    w("- kT/C: variance 2kT/C (sampling + integrating phase), C = c_samp.")
    w("- Op-amp thermal noise: in an SC integrator it is sampled over the "
      "op-amp's whole closed-loop bandwidth, so it behaves like kT/C of the "
      "load: variance g^2 x (8/3) kT beta / CL, independent of op-amp "
      "current. g = (Cs + Cp)/Cs is the input referral, and Cp = "
      f"{C_PAR * 1e12:.1f} pF (assumed op-amp input + wiring parasitic) is the "
      "same Cp used in beta and CL. Examples: 500 fF: g = "
      f"{Design(500e-15, 4).noise_gain():.1f}, CL = {cl * 1e12:.2f} pF, beta = "
      f"{beta:.2f}; 20 fF: g = {Design(20e-15, 4).noise_gain():.0f} (g^2 = "
      f"{Design(20e-15, 4).noise_gain() ** 2:.0f}), which is why tiny caps "
      "do much worse than kT/C alone predicts: the parasitic, not Cs, sets "
      "the op-amp noise gain. A bigger op-amp does not lower this white "
      "floor.")
    w(f"- Op-amp flicker: CT density vn_ref^2 x fc / f with vn_ref = "
      f"{math.sqrt(2 * 16 * K_B * 300 / (3 * GM_REF)) * 1e9:.0f} nV/rtHz "
      f"(2 x 16kT/3gm, gm = 2 pi x 100 kHz x 50 pF = {GM_REF * 1e6:.1f} uS) and "
      f"fc = {FC_REF / 1e3:.0f} kHz at m=1 (assumption), scaled 1/m "
      "(m x the gate area), times the same g^2. Bigger op-amps help only "
      "through this term. The corner is NOT validated: the reference OTA's "
      "netlist (SCH/XSCHEM_SCH/SPICE_SCH, XM16/XM11; schematic m=4) has an "
      f"NMOS input pair of W/L = 8.5/1 um x 4 = {OTA_PAIR_WL_UM2:.0f} um^2 per "
      "device (the README says PMOS input; the netlist says NMOS). With a "
      "generic 0.18 um Kf of 1e-25..1e-24 V^2F that pair alone gives a "
      "corner of roughly 1-10 kHz, but the 2/3 um NMOS current sinks and "
      "the PMOS folding devices add flicker too, so up to ~100 kHz is "
      "credible for small GF180 devices. See the sensitivity table below.")
    w(f"- Settling: closed-loop bandwidth >= {F_CL_REQ / 1e6:.1f} MHz "
      "(7 time constants in 81 ns), so gm >= 2 pi (f_cl / beta) CL; m must "
      "be at least gm / 31.4 uS. Slew rate not checked.")
    w(f"- Comparator offset {COMP_OFFSET * 1e3:.0f} mV, hysteresis "
      f"{COMP_HYST * 1e3:.0f} mV, input-sampling jitter {JITTER * 1e12:.0f} ps "
      f"rms, reference noise {VREF_NOISE * 1e6:.0f} uV rms in band: all "
      "included, all negligible at these values (tests show 20 mV offset "
      "costs < 0.5 dB).")
    w("- Integrator outputs clip at +-1.15 V (reference OTA 0.5-3.0 V "
      "swing). Single-ended model. A fully differential version at the "
      "same per-node swing doubles the signal (2x amplitude) while each "
      "side's kT/C adds, so it reaches the same SNR with the same total "
      "cap (C/2 per side); cap area per dB is unchanged, and it buys much "
      "better supply/substrate rejection (see Risks).\n")

    if sens:
        w(f"### Flicker sensitivity (fc = {FC_PESSIMISTIC / 1e3:.0f} kHz "
          "instead of 10 kHz)\n")
        w("| c_samp, m | DR fc=10k | DR fc=100k | SNR -6 dBFS fc=10k | "
          "SNR fc=100k |")
        w("|---|---|---|---|---|")
        base = {(d.c, d.m1): (d.dr, sn) for d, sn, _ in rows}
        for d, sn in sens:
            b = base.get((d.c, d.m1))
            if b:
                w(f"| {d.c * 1e15:.0f} fF, m={d.m1} | {b[0]:.1f} dB | "
                  f"{d.dr:.1f} dB | {b[1]:.1f} dB | {sn:.1f} dB |")
        w("")
        w("So the claim \"a bigger op-amp barely helps\" holds only for a "
          "low flicker corner: at 10 kHz, m = 8 -> 16 changes DR by "
          "< 0.5 dB; at 100 kHz each doubling of m buys about 1-1.5 dB. "
          "The contingency if ngspice shows a high corner is chopping the "
          "first op-amp (or correlated double sampling), which removes the "
          "flicker term for a few switches, rather than doubling the "
          "op-amp. An ngspice noise analysis of the actual first op-amp "
          "(.noise with the PDK flicker models) is a Plan-2 must-do.\n")

    r_ct = 1 / (500e-15 * FS_MOD)
    w("If the integrators are continuous-time (CT, resistor + cap) instead: "
      "there is no kT/C and no half-clock settling requirement, and CT gives "
      "built-in anti-aliasing. The input resistor's 4kTR replaces kT/C: the "
      "same in-band noise as an SC c_samp of C needs R = 1/(C x 6.144 MHz) "
      f"(500 fF -> {r_ct / 1e3:.0f} kohm, {math.sqrt(4 * K_B * 300 * r_ct) * 1e9:.0f} "
      "nV/rtHz), only a few hundred um^2 of high-resistance poly "
      "(ppolyf_u_1k, 1 kohm/sq per sm141064.ngspice line 405). The "
      "integrating cap for the same 1/4-per-clock gain is 4/(R x 6.144 MHz) "
      "= 4C, the same as the SC Ci, so CT saves only the shared Cs "
      "(1/5 of int1's cap area) and lets the op-amp be sized for loop gain "
      "rather than settling. Op-amp vn then "
      "appears directly (no folding), so flicker matters more. The costs: "
      "RC varies about +-20 % so the loop coefficients drift, and clock "
      "jitter on the feedback DAC causes error on every transition (needs "
      "~10 ps rms for 90 dB, where 100 ps is irrelevant in SC). For the area "
      "curve, CT would move each point left by roughly 15-30 % at most; it "
      "does not change the 2x2 vs 3x2 conclusion, which is set by the "
      "digital.\n")

    w("## Fitting the die\n")
    d0 = dig_max_2x2(0)
    w(f"With no analog at all, the 2x2 holds {fmt_k(d0)} um^2 of digital "
      f"cells at {DIG_UTIL:.0%} utilization.\n")
    w(f"**As built (Task 8):** `codec_core` measures **{DIG_CODEC_CORE:,} "
      f"um^2** of cells (docs/area.md), {1 - DIG_CODEC_CORE / DIG_TASK4:.1%} "
      f"below the Task 4 estimate of {DIG_TASK4:,} um^2. Die needed = "
      f"{fmt_k(DIG_CODEC_CORE)} / {DIG_UTIL:.0%} + analog:\n")
    w("| c_samp, m | analog um^2 | die needed | fits | max digital for 2x2 "
      "| digital margin |")
    w("|---|---|---|---|---|---|")
    for d, s, _ in rows:
        a = d.analog_area
        dm = dig_max_2x2(a)
        w(f"| {d.c * 1e15:.0f} fF, m={d.m1} | {a:,.0f} | "
          f"{fmt_k(die_needed(a, DIG_CODEC_CORE))} | {fit_as_built(a)} | "
          f"{fmt_k(dm)} | {dm / DIG_CODEC_CORE - 1:+.1%} |")
    w("")
    w(f"Digital margin = max digital cells for 2x2 / as-built - 1. The "
      f"as-built number has no clock tree or P&R buffers, which typically "
      f"add {CTS_BUF[0]:.0%}-{CTS_BUF[1]:.0%}. 2x2 die = {DIE_2X2:,.0f} um^2.\n")
    w("### Task 4 record (estimate, superseded)\n")
    w(f"With the Task 4 estimate of {DIG_TASK4:,} um^2, 2x2 was effectively "
      "full before any analog was added; every point fit 3x2 (the sweep "
      "table's Task 4 columns say which still fit at +20 %).\n")
    w("Digital area that would have made 2x2 fit (60 % utilization) against "
      "the Task 4 estimate, per analog point:\n")
    w("| c_samp, m | analog um^2 | max digital cells for 2x2 | reduction "
      "needed vs 136k / 145k |")
    w("|---|---|---|---|")
    seen = set()
    for d, s, _ in rows:
        if d.c in seen:
            continue
        seen.add(d.c)
        a = d.analog_area
        dm = dig_max_2x2(a)
        w(f"| {d.c * 1e15:.0f} fF, m={d.m1} | {a:,.0f} | {dm:,.0f} | "
          f"{(1 - dm / DIG_TASK4):.0%} / {(1 - dm / DIG_CENTRAL):.0%} |")
    w("")
    w("(Smallest valid op-amp for each cap shown.) Task 7's levers were "
      "non-reset flops for the delay lines (860 dffrnq flops are 47 % of the "
      "digital), circulating HB storage instead of muxed taps, and one "
      "shared accumulator. Utilization is the other lever: at 70 % instead "
      "of 60 %, the 2x2 holds about "
      f"{fmt_k(0.7 * DIE_2X2)} um^2 of cells before analog.\n")

    w("## Risks / what Plan 2 must confirm in ngspice\n")
    w("- This is a behavioural model only (float loop, noise sources "
      "added at the input, settling as a pass/fail rule). Plan 2 must "
      "simulate the real integrators: settling and slew in 81 ns with the "
      "real op-amp, and op-amp noise including flicker (.noise).")
    w(f"- Substrate and supply coupling: about {DIG_CODEC_CORE // 1000}k um^2 "
      "of switching digital (the decimator rings rotate every clk even at "
      "idle) sits beside a single-ended loop. Fully "
      "differential integrators are the main defence; otherwise guard "
      "rings, separate analog supply/ground straps, and on-chip analog "
      "decaps are needed (not in the area budget beyond the 10 % routing).")
    w("- Mid-rail / VCM noise adds straight to the input in a "
      "single-ended design: the mid-rail reference needs its own filtering "
      "and noise budget (VREF_NOISE here covers only the +-Vref feedback).")
    w("- Input buffer and reference buffer must settle the Cs charge "
      "every 81 ns; their sizing above is an allowance, not a design.")
    w("- Slew rate of the first op-amp is not checked.")
    if pick:
        pd_ = pick[0]
        w(f"- The 2x2 conclusion is fragile. The recommended m = {pd_.m1} "
          f"first op-amp has a thin settling margin: m needed "
          f"{pd_.m_req(1):.2f}, so m = {pd_.m1} is only "
          f"{pd_.m1 / pd_.m_req(1) - 1:.0%} above the minimum, "
          "from a linear (small-signal) settling rule only; slew is "
          "unchecked and the switch non-overlap gaps eat into the "
          f"{T_HALF * 1e9:.0f} ns half-period. If Plan 2 needs m = "
          f"{2 * pd_.m1}, the 2x2 cell limit becomes {DIG_UTIL:.1f} x "
          f"({DIE_2X2:,.0f} - {Design(pd_.c, 2 * pd_.m1).analog_area:,.0f}) "
          f"= {fmt_k(dig_max_2x2(Design(pd_.c, 2 * pd_.m1).analog_area))} vs "
          f"{fmt_k(DIG_CODEC_CORE)} as-built (about "
          f"{dig_max_2x2(Design(pd_.c, 2 * pd_.m1).analog_area) / DIG_CODEC_CORE - 1:.0%} "
          f"margin before CTS/buffers, which add {CTS_BUF[0]:.0%}-"
          f"{CTS_BUF[1]:.0%}). Trial-harden codec_core (ruling R22b) before "
          "committing to 2x2.")
    w("- Idle tones: a 1-bit 2nd-order loop has idle tones near DC/small "
      "inputs; the -60 dBFS DR measurement sees some of them, but a "
      "dither/idle-channel check on the real design is needed.")
    w("- Flicker corner unvalidated (see sensitivity table); chopping is "
      "the contingency.\n")

    w("## Recommendation\n")
    if pick:
        d, s, hf = pick
        a = d.analog_area
        dm = dig_max_2x2(a)
        w(f"Target **c_samp = {d.c * 1e15:.0f} fF with an op-amp of m = "
          f"{d.m1} ({d.m1 * 15} uA)** for the first integrator (second "
          f"integrator m = {d.m2}). The model gives {s:.1f} dB SNR at "
          f"-6 dBFS and {d.dr:.1f} dB dynamic range, "
          f"{d.dr - 85:.0f} dB above the 85 dB bench pass mark (target "
          f"was DR >= {TARGET_DR:.0f} dB, 6 dB of margin) and within "
          f"{ideal[0] - s:.1f} dB of the noiseless ceiling, for about "
          f"{a:,.0f} um^2 of analog including allowances. "
          "Going bigger buys little because the 1-bit modulator and 16-bit "
          "output already limit the result, and a bigger op-amp costs "
          "three times over (integrator + input buffer + reference "
          "buffer); going smaller saves almost no area (the caps are a "
          "small part) but loses ~2.5 dB at 200 fF. With a pessimistic "
          f"{FC_PESSIMISTIC / 1e3:.0f} kHz flicker corner this point drops to "
          f"{next((x.dr for x, _ in sens if x.c == d.c and x.m1 == d.m1), float('nan')):.1f} dB DR, "
          "still above the pass mark; chopping the first op-amp is the "
          "contingency, not upsizing. "
          + fit_text(a, dm) +
          " Plan 2 must confirm in ngspice: first op-amp "
          "settling/slew and flicker noise, buffer/reference settling, "
          "and (strongly suggested) a fully differential loop for "
          "substrate/supply rejection next to the digital.\n")
    else:
        w("No swept point reached the target; see the table.\n")
    with open(path_md, "w") as f:
        f.write("\n".join(L))
    return pick


def main():
    ideal, rows, sens = run()
    png = "study-snr-vs-area.png"
    pick = report(ideal, rows, os.path.join(DOCS, "study.md"), png, sens)
    plot(ideal, rows, os.path.join(DOCS, png), pick)
    print("ideal", ideal, "pick", pick and (pick[0].c, pick[0].m1, pick[1]))


if __name__ == "__main__":
    main()
