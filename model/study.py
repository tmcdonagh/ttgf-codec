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
FC_REF = 10e3              # ASSUMPTION: flicker corner of the m=1 OTA, CT
                           # (generic 0.18 um Kf ~ 1e-25 V^2F, W*L = 4 um^2)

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

# Task 4 (docs/area.md)
DIG_AS_BUILT = 136_454
DIG_CENTRAL = 145_000
DIG_HIGH = DIG_AS_BUILT * 1.2
DIG_UTIL = 0.60
DIE_2X2 = 711.20 * 325.36
DIE_3X2 = 1075.76 * 325.36

# Allowances (brief: initially 2 x OTA area + 10 % routing)
ALLOW_OTAS = 2             # input buffer, output stage + reference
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
TARGET_SNR = 86.0          # at -6 dBFS: DR ~92 dB, 7 dB over the 85 dB bench
                           # mark (margin for unmodelled buffer/bench noise)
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

    # cap inventory from adc_behav's loop (Cs/Ci = Cdac/Ci = 1/4 on int1;
    # Cs2/Ci2 = 1/4, Cdac2/Ci2 = 1/8 on int2)
    @property
    def c2(self):
        return max(self.c / 4, MIM_C_MIN)

    @property
    def caps(self):
        c, c2 = self.c, self.c2
        return [c, c, 4 * c, c2, c2 / 2, 4 * c2]

    def load(self, stage):
        c = self.c if stage == 1 else self.c2
        ci, cin = 4 * c, 2 * c if stage == 1 else 1.5 * c
        nxt = self.c2 if stage == 1 else 0.0       # comparator ~ nothing
        cl = ci * (cin + C_PAR) / (ci + cin + C_PAR) + nxt + C_PAR
        beta = ci / (ci + cin + C_PAR)
        return cl, beta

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
        return (self.mod_area + ALLOW_OTAS * OTA_AREA) * (1 + ROUTING)

    def noise_params(self):
        """SC integrator: op-amp thermal noise is sampled (folds), giving a
        per-sample variance g^2 * (8/3) kT beta / CL independent of gm, with
        g = (Cs + Cdac)/Cs = 2 the input referral.  Flicker (CT density)
        vn_ref^2 * FC_REF / m, also times g^2."""
        T = 300.0
        cl, beta = self.load(1)
        g2 = 4.0
        var_w = g2 * (8 / 3) * K_B * T * beta / cl
        s_w = var_w / (FS_MOD / 2)                      # V^2/Hz equivalent
        vn_ref2 = 2 * 16 * K_B * T / (3 * GM_REF)       # (37 nV/rtHz)^2
        k1 = g2 * vn_ref2 * FC_REF / self.m1            # V^2 (PSD = k1/f)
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
    return ideal, rows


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
                    textcoords="offset points", xytext=(-30, 12),
                    fontsize=8, color="#444")
    ax.axhline(ideal[0], color="#9c9c9c", ls="--", lw=1)
    x0 = min(d.analog_area for d, _, _ in rows) / 1e3
    ax.text(x0, ideal[0] + 0.3,
            f"noiseless ceiling {ideal[0]:.1f} dB (1-bit 2nd order + int16)",
            fontsize=8, color="#555")
    ax.axhline(79, color="#9c9c9c", ls=":", lw=1)
    ax.text(x0 + 6, 79.3,
            "85 dB DR pass mark (= 79 dB at -6 dBFS)", fontsize=8,
            color="#555")
    ax.set_ylim(78, 92)
    ax.set_xlabel("estimated analog area, 1000 um^2 (modulator + allowances "
                  "+ 10 % routing)")
    ax.set_ylabel("SNR, 20 Hz-15 kHz, 1 kHz at -6 dBFS (dB)")
    ax.set_title("ADC in-band SNR vs analog area (sweep of c_samp and op-amp "
                 "size)", fontsize=10)
    ax.grid(True, which="both", color="#e6e6e6", lw=0.6)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.legend(fontsize=8, frameon=False, loc="upper left",
              bbox_to_anchor=(0.0, 0.93))
    fig.tight_layout()
    fig.savefig(path)


def fmt_k(a):
    return f"{a / 1e3:,.1f}k"


def report(ideal, rows, path_md, png_name):
    L = []
    w = L.append
    best = [r for r in rows if r[1] >= TARGET_SNR]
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
      "minimum before rounding up to a power of two (an m = 6 op-amp would "
      "do for 500 fF and save about 2k um^2).\n")
    w("| c_samp | op-amp m (I) | m needed | m2 | caps um^2 | analog um^2 | SNR @-6 dBFS | "
      "DR (-60 dBFS) | noise 15-24 kHz | die needed (dig 136k / 145k / 164k) | fits |")
    w("|---|---|---|---|---|---|---|---|---|---|---|")
    for d, s, hf in rows:
        a = d.analog_area
        need = [die_needed(a, dg) for dg in (DIG_AS_BUILT, DIG_CENTRAL,
                                              DIG_HIGH)]
        fit = ("2x2" if need[0] <= DIE_2X2 else
               "3x2" if need[2] <= DIE_3X2 else
               "3x2 (not at +20 %)" if need[0] <= DIE_3X2 else "no")
        w(f"| {d.c * 1e15:.0f} fF | {d.m1} ({d.m1 * 15} uA) | "
          f"{d.m_req(1):.1f} | {d.m2} | "
          f"{d.cap_area:,.0f} | {a:,.0f} | {s:.1f} dB | {d.dr:.1f} dB | "
          f"{hf:.1f} dBFS | {' / '.join(fmt_k(n) for n in need)} | {fit} |")
    w("")
    w(f"Noiseless reference: SNR {ideal[0]:.1f} dB, DR {ideal[2]:.1f} dB, 15-24 kHz noise "
      f"{ideal[1]:.1f} dBFS. 2x2 die = {DIE_2X2:,.0f} um^2, 3x2 = "
      f"{DIE_3X2:,.0f} um^2. \"die needed\" = digital cell area / "
      f"{DIG_UTIL:.0%} utilization + analog area, for the Task 4 as-built, "
      f"central and +20 % digital estimates. Noise averaged over "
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
      "noise, and it is still about 90 dB below full scale. In the pedal's "
      "distortion it could intermodulate into the audio band, but at "
      "-88..-92 dBFS that product would sit well below the in-band floor "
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
    w("| Cap inventory | int1: Cs = Cdac = c, Ci = 4c; int2: c2 = max(c/4, "
      "min MIM), Cdac2 = c2/2, Ci2 = 4 c2 | the loop scaling in "
      "model/adc_behav.py (integrators peak < 1 V) |")
    w(f"| Comparator, switches, clocking | {COMP_SW_AREA:,.0f} um^2 "
      "(0.5 x OTA) | assumption |")
    w(f"| Input buffer, output stage, reference | {ALLOW_OTAS} x OTA = "
      f"{ALLOW_OTAS * OTA_AREA:,.0f} um^2 | brief allowance (initial) |")
    w(f"| Routing | +{ROUTING:.0%} on all analog | brief allowance |")
    w(f"| Digital | {DIG_AS_BUILT:,} um^2 cells (+-20 %, central ~145k) at "
      f"{DIG_UTIL:.0%} utilization | docs/area.md (Task 4) |")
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
      "load: variance (Cs+Cdac)^2/Cs^2 x (8/3) kT beta / CL, independent of "
      f"op-amp current (CL, beta from the cap inventory plus {C_PAR * 1e12:.1f} "
      f"pF parasitic; e.g. 500 fF: CL = {cl * 1e12:.2f} pF, beta = {beta:.2f}). "
      "This is why a bigger op-amp does not lower the white floor.")
    w(f"- Op-amp flicker: CT density vn_ref^2 x fc / f with vn_ref = "
      f"{math.sqrt(2 * 16 * K_B * 300 / (3 * GM_REF)) * 1e9:.0f} nV/rtHz "
      f"(2 x 16kT/3gm, gm = 2 pi x 100 kHz x 50 pF = {GM_REF * 1e6:.1f} uS) and "
      f"fc = {FC_REF / 1e3:.0f} kHz at m=1 (assumption), scaled 1/m "
      "(m x the gate area), times the same x4 input referral. Bigger "
      "op-amps help only through this term. Chopping or correlated double "
      "sampling would remove most of it.")
    w(f"- Settling: closed-loop bandwidth >= {F_CL_REQ / 1e6:.1f} MHz "
      "(7 time constants in 81 ns), so gm >= 2 pi (f_cl / beta) CL; m must "
      "be at least gm / 31.4 uS. Slew rate not checked.")
    w(f"- Comparator offset {COMP_OFFSET * 1e3:.0f} mV, hysteresis "
      f"{COMP_HYST * 1e3:.0f} mV, input-sampling jitter {JITTER * 1e12:.0f} ps "
      f"rms, reference noise {VREF_NOISE * 1e6:.0f} uV rms in band: all "
      "included, all negligible at these values (tests show 20 mV offset "
      "costs < 0.5 dB).")
    w("- Integrator outputs clip at +-1.15 V (reference OTA 0.5-3.0 V "
      "swing). Single-ended model; a fully differential version needs 2x "
      "the caps for the same SNR, so the cap area per dB is the same.\n")
    r_ct = 1 / (500e-15 * FS_MOD)
    w("If the integrators are continuous-time (CT, resistor + cap) instead: "
      "there is no kT/C and no half-clock settling requirement, and CT gives "
      "built-in anti-aliasing. The input resistor's 4kTR replaces kT/C: the "
      "same in-band noise as an SC c_samp of C needs R = 1/(C x 6.144 MHz) "
      f"(500 fF -> {r_ct / 1e3:.0f} kohm, {math.sqrt(4 * K_B * 300 * r_ct) * 1e9:.0f} "
      "nV/rtHz), only a few hundred um^2 of high-resistance poly "
      "(ppolyf_u_1k, 1 kohm/sq per sm141064.ngspice line 405). The "
      "integrating cap for the same 1/4-per-clock gain is 4/(R x 6.144 MHz) "
      "= 4C, the same as the SC Ci, so CT saves only the Cs and Cdac caps "
      "(1/3 of int1's cap area) and lets the op-amp be sized for loop gain "
      "rather than settling (probably m = 2-4 instead of 4-8). Op-amp vn then "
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
      f"cells at {DIG_UTIL:.0%} utilization. The as-built digital is "
      f"{DIG_AS_BUILT:,} um^2, so 2x2 is effectively full before any analog "
      "is added. Every point in the table fits 3x2 with the as-built "
      "digital estimate; the table says which still fit at +20 %.\n")
    w("Digital area that would make 2x2 fit (60 % utilization), per analog "
      "point:\n")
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
          f"{(1 - dm / DIG_AS_BUILT):.0%} / {(1 - dm / DIG_CENTRAL):.0%} |")
    w("")
    w("(Smallest valid op-amp for each cap shown.) Task 7's levers are "
      "non-reset flops for the delay lines (860 dffrnq flops are 47 % of the "
      "digital), circulating HB storage instead of muxed taps, and one "
      "shared accumulator. Utilization is the other lever: at 70 % instead "
      "of 60 %, the 2x2 holds about "
      f"{fmt_k(0.7 * DIE_2X2)} um^2 of cells before analog.\n")

    w("## Recommendation\n")
    if pick:
        d, s, hf = pick
        a = d.analog_area
        dm = dig_max_2x2(a)
        w(f"Target **c_samp = {d.c * 1e15:.0f} fF with an op-amp of m = "
          f"{d.m1} ({d.m1 * 15} uA)** for the first integrator (second "
          f"integrator m = {d.m2}). The model gives {s:.1f} dB SNR at "
          f"-6 dBFS and {d.dr:.1f} dB dynamic range, "
          f"{d.dr - 85:.0f} dB above the 85 dB bench pass mark and within "
          f"{ideal[0] - s:.1f} dB of the noiseless ceiling, for about "
          f"{a:,.0f} um^2 of analog including allowances. "
          "Going bigger buys at most a couple of dB because the 1-bit "
          "modulator and 16-bit output already limit the result; going "
          f"smaller saves little (200 fF saves ~{a - min(r[0].analog_area for r in rows if r[0].c == 200e-15):,.0f} "
          f"um^2, {(a - min(r[0].analog_area for r in rows if r[0].c == 200e-15)) / DIE_2X2:.1%} of the 2x2 die, "
          "for ~1.5 dB less), because below ~1 pF the op-amps and "
          "allowances, not the caps, set the area. This point "
          f"fits 3x2 comfortably (die needed {fmt_k(die_needed(a, DIG_AS_BUILT))} "
          f"of {fmt_k(DIE_3X2)} um^2; {fmt_k(die_needed(a, DIG_HIGH))} even with "
          f"the digital at {fmt_k(DIG_HIGH)}). It fits 2x2 only if the digital comes down to "
          f"about {dm:,.0f} um^2 of cells "
          f"({(1 - dm / DIG_AS_BUILT):.0%} below the as-built estimate) "
          "or packs denser than 60 %, which is exactly what Task 7 will "
          "try; the analog is not the problem, the digital is. So: pick this "
          "analog point now, plan on 3x2, and drop to 2x2 only if Task 7's "
          "shrink lands. The two cheapest improvements to keep in mind for "
          "Plan 2 are a real (SPICE) settling check on the first op-amp, "
          "since its size is set by settling, not noise (m = 8 vs 16 "
          "changes SNR by < 0.5 dB), and an optional 15 kHz digital "
          "low-pass for the 15-24 kHz noise before the distortion.\n")
    else:
        w("No swept point reached the target; see the table.\n")
    with open(path_md, "w") as f:
        f.write("\n".join(L))
    return pick


def main():
    ideal, rows = run()
    png = "study-snr-vs-area.png"
    pick = report(ideal, rows, os.path.join(DOCS, "study.md"), png)
    plot(ideal, rows, os.path.join(DOCS, png), pick)
    print("ideal", ideal, "pick", pick and (pick[0].c, pick[0].m1, pick[1]))


if __name__ == "__main__":
    main()
