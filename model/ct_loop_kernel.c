/* Inner loop of model/ct_loop.py (continuous-time 2nd-order CIFB bench loop).
 * Compiled on first use by model/ct_loop.py (cc -O2 -shared -fPIC).  The
 * Python function ct_loop._run_py is the line-for-line reference; the test
 * checks they give the same bits.
 *
 * Per modulator period n (t in [nT, (n+1)T)):
 *   b[n] = (V2(nT) + cnoise[n]) > thr    thr = vth -/+ hyst/2 (prev bit 1/0)
 *   the reclock flip-flop output Q follows the feedback code of b[n]:
 *     coding 0 (NRZ): Q = b for one period, edge at nT + tau
 *     coding 1 (QRZ): Q = 1 at nT + tau, Q = 0 at nT + tau + T/4 (b = 0)
 *                     or nT + tau + 3T/4 (b = 1): one rise and one fall per
 *                     bit whatever the data (no data-dependent ISI)
 *   every edge: start time + jit (white) + (rising ? +dpd/2 : -dpd/2),
 *   linear ramp of tr (rising) / tf (falling); /Q = complementary edges.
 *   int1: /Q --Rf1--> node1 <--Rin-- (vmid + u[n]);   C1 (series Rz1) to Vo1
 *   int2:  Q --Rf2--> node2 <--R2--- Vo1;             C2 (series Rz2) to Vo2
 * each op-amp: single pole, unity-gain frequency wt (rad/s), output slew
 * limited to +-sr (V/s) and clamped to [vlo, vhi]; + input at vmid.
 */
#include <math.h>
#include <stdint.h>

enum { P_T, P_VDD, P_VMID, P_VTH, P_HYST, P_TAU, P_TR, P_TF,
       P_RIN, P_RF1, P_C1, P_RZ1, P_R2, P_RF2, P_C2, P_RZ2,
       P_WT, P_SR, P_VLO, P_VHI, P_M, P_CODING, P_DPD, P_N };

#define NE 8                               /* pending-edge ring */

/* integral of clip((t - te)/dur, 0, 1) from te to t */
static double ramp_int(double t, double te, double dur)
{
    if (t <= te) return 0.0;
    if (t >= te + dur) return t - te - 0.5 * dur;
    return (t - te) * (t - te) / (2.0 * dur);
}

static void integ(double *vo, double *vcap, double g, double vs, double rz,
                  double c, double vp, double wt, double sr, double vlo,
                  double vhi, double h, int *slewed)
{
    double grz = g * rz, beta = 1.0 / (1.0 + grz);
    double vstar = vp * (1.0 + grz) - *vcap - grz * vs;
    double vnew = vstar + (*vo - vstar) * exp(-wt * beta * h);
    double dv = vnew - *vo, lim = sr * h;
    if (dv > lim) { vnew = *vo + lim; (*slewed)++; }
    else if (dv < -lim) { vnew = *vo - lim; (*slewed)++; }
    if (vnew > vhi) vnew = vhi;
    if (vnew < vlo) vnew = vlo;
    *vo = vnew;
    double vn = (vnew + *vcap + grz * vs) * beta;
    double i = g * (vs - vn);
    *vcap += i * h / c;
}

/* stats: [max|V1-vmid|, max|V2-vmid|, slew1 frac, slew2 frac, v1 min, v1 max,
 *         v2 min, v2 max] */
int ct_run(int nbits, const double *p, const double *u, const double *jit,
           const double *cn, uint8_t *out, double *stats)
{
    const double T = p[P_T], vdd = p[P_VDD], vmid = p[P_VMID];
    const double tr = p[P_TR], tf = p[P_TF], dpd = p[P_DPD];
    const int M = (int)p[P_M], coding = (int)p[P_CODING];
    const double h = T / M;
    const double g1 = 1.0 / p[P_RIN] + 1.0 / p[P_RF1];
    const double g2 = 1.0 / p[P_R2] + 1.0 / p[P_RF2];
    double vo1 = vmid, vc1 = 0.0, vo2 = vmid, vc2 = 0.0;
    int bprev = 0, s1 = 0, s2 = 0;
    double qbase = 0.0;               /* Q level after all folded edges */
    double et[NE], ed[NE];            /* pending Q edges: start, +-1 */
    int ne = 0;
    double qlast = 0.0;               /* Q level after the newest edge */
    double v1lo = 1e9, v1hi = -1e9, v2lo = 1e9, v2hi = -1e9;
    for (int n = 0; n < nbits; n++) {
        double thr = p[P_VTH] + (bprev ? -0.5 : 0.5) * p[P_HYST];
        int b = (vo2 + cn[n]) > thr;
        out[n] = (uint8_t)b;
        bprev = b;
        double t0n = n * T + p[P_TAU] + jit[2 * n];
        if (coding == 0) {
            double lv = b ? 1.0 : 0.0;
            if (lv != qlast) {
                et[ne] = t0n + (lv > qlast ? 0.5 : -0.5) * dpd;
                ed[ne] = lv - qlast; ne++; qlast = lv;
            }
        } else {
            /* rise (always: the previous bit ended low) then fall */
            et[ne] = t0n + 0.5 * dpd; ed[ne] = 1.0; ne++;
            et[ne] = n * T + p[P_TAU] + (b ? 0.75 : 0.25) * T
                     + jit[2 * n + 1] - 0.5 * dpd;
            ed[ne] = -1.0; ne++;
        }
        double uin = vmid + u[n];
        for (int m = 0; m < M; m++) {
            double t0 = n * T + m * h, t1 = t0 + h;
            /* fold finished edges into the base level */
            while (ne > 0) {
                double end = et[0] + fabs(dpd) + (tr > tf ? tr : tf);
                if (t0 < end) break;
                qbase += ed[0];
                for (int k = 1; k < ne; k++) { et[k - 1] = et[k]; ed[k - 1] = ed[k]; }
                ne--;
            }
            double q = qbase, qn = 1.0 - qbase;
            for (int k = 0; k < ne; k++) {
                double durq = ed[k] > 0 ? tr : tf;     /* Q edge */
                double durn = ed[k] > 0 ? tf : tr;     /* /Q: opposite way */
                double tq = et[k];
                /* /Q edge timing: its own rising/falling dpd sign */
                double tn = et[k] - (ed[k] > 0 ? dpd : -dpd);
                q += ed[k] * (ramp_int(t1, tq, durq) - ramp_int(t0, tq, durq)) / h;
                qn -= ed[k] * (ramp_int(t1, tn, durn) - ramp_int(t0, tn, durn)) / h;
            }
            q *= vdd;
            qn *= vdd;
            double vs1 = (uin / p[P_RIN] + qn / p[P_RF1]) / g1;
            double v1old = vo1;
            integ(&vo1, &vc1, g1, vs1, p[P_RZ1], p[P_C1], vmid, p[P_WT],
                  p[P_SR], p[P_VLO], p[P_VHI], h, &s1);
            double v1avg = 0.5 * (v1old + vo1);
            double vs2 = (v1avg / p[P_R2] + q / p[P_RF2]) / g2;
            integ(&vo2, &vc2, g2, vs2, p[P_RZ2], p[P_C2], vmid, p[P_WT],
                  p[P_SR], p[P_VLO], p[P_VHI], h, &s2);
            if (vo1 < v1lo) v1lo = vo1;
            if (vo1 > v1hi) v1hi = vo1;
            if (vo2 < v2lo) v2lo = vo2;
            if (vo2 > v2hi) v2hi = vo2;
        }
        if (coding == 1) qlast = 0.0;
        if (ne > NE - 2) return -1;
    }
    stats[0] = fmax(v1hi - vmid, vmid - v1lo);
    stats[1] = fmax(v2hi - vmid, vmid - v2lo);
    stats[2] = (double)s1 / ((double)nbits * M);
    stats[3] = (double)s2 / ((double)nbits * M);
    stats[4] = v1lo; stats[5] = v1hi; stats[6] = v2lo; stats[7] = v2hi;
    return 0;
}
