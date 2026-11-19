// HDR output's pure parts (nvn/hdr.h): DM_HDR's values, the per-screen decision through screen changes (the setting is never changed by them), the peak the game is told,
// paper white, the PQ (ST 2084) decode at known code values, the RGB10A2 unpack, the PQ → extended linear sRGB mapping fs_edr does, the screenshots' SDR curve, and the
// HDR10 encoding of frame generation's window picture (PQ encode, BT.709 → BT.2020, the compose of a generated frame).
// CPU only; the GPU side of the same mapping is in t_present_crop
#include "../nvn/hdr.h"
#include <stdio.h>
static int failed, cases;
#define EXPECT(n, w, v) do { long a = (w), b = (v); cases++; printf("%s expected %ld → got %ld %s\n", n, a, b, a == b ? "✓" : "✗"); failed += a != b; } while (0)
#define NEAR(n, w, v, tol) do { double a = (w), b = (v); cases++; int ok = fabs(a - b) <= (tol); printf("%s expected %.5g → got %.5g %s\n", n, a, b, ok ? "✓" : "✗"); failed += !ok; } while (0)

int main(void) {
    int bad;
    // DM_HDR: auto | 0, unset = the game profile's default, anything else reported and the default kept
    EXPECT("unset: the profile's default (auto)", HDR_PREF_AUTO, hdr_pref_parse(NULL, HDR_PREF_AUTO, &bad)); EXPECT("unset: not bad", 0, bad);
    EXPECT("unset: the profile's default (off)", HDR_PREF_OFF, hdr_pref_parse(NULL, HDR_PREF_OFF, &bad));
    EXPECT("empty: the default", HDR_PREF_AUTO, hdr_pref_parse("", HDR_PREF_AUTO, &bad));
    EXPECT("auto", HDR_PREF_AUTO, hdr_pref_parse("auto", HDR_PREF_OFF, &bad)); EXPECT("auto: not bad", 0, bad);
    EXPECT("0", HDR_PREF_OFF, hdr_pref_parse("0", HDR_PREF_AUTO, &bad)); EXPECT("0: not bad", 0, bad);
    const char *wrong[] = {"1", "on", "Auto", "yes", "2", " auto"};
    for (unsigned i = 0; i < sizeof wrong / sizeof *wrong; i++) { EXPECT(wrong[i], HDR_PREF_AUTO, hdr_pref_parse(wrong[i], HDR_PREF_AUTO, &bad)); EXPECT("reported", 1, bad); }

    // Capability: potential EDR headroom at least HDR_CAPABLE_POTENTIAL (4.0; the play test measured the XDR panel at 16, the Studio Display at 2 then 1)
    EXPECT("MacBook Pro XDR (16): capable", 1, hdr_screen_capable(16.0));
    EXPECT("SDR screen (1.0): not capable", 0, hdr_screen_capable(1.0));
    EXPECT("just above 1: not capable", 0, hdr_screen_capable(1.01));
    EXPECT("Studio Display at start (2.0): not capable", 0, hdr_screen_capable(2.0));
    EXPECT("3.99: not capable", 0, hdr_screen_capable(3.99));
    EXPECT("4.0: capable (the threshold is inclusive)", 1, hdr_screen_capable(4.0));
    EXPECT("0 (no screen value): not capable", 0, hdr_screen_capable(0));
    EXPECT("NaN: not capable", 0, hdr_screen_capable(NAN));
    // setting × capability
    EXPECT("auto × capable: on", 1, hdr_decide(HDR_PREF_AUTO, 1)); EXPECT("auto × not capable: off", 0, hdr_decide(HDR_PREF_AUTO, 0));
    EXPECT("0 × capable: off", 0, hdr_decide(HDR_PREF_OFF, 1)); EXPECT("0 × not capable: off", 0, hdr_decide(HDR_PREF_OFF, 0));

    // Screen changes: MacBook → Studio Display → MacBook, then clamshell on the Studio Display and the lid opened again; the setting is the same after every step
    const double screens[] = {16.0, 2.0, 16.0, 16.0, 1.0, 2.0, 16.0};   // the Studio Display as measured: 2 at start, then 1
    const int want_auto[] = {1, 0, 1, 1, 0, 0, 1};
    for (int pref = HDR_PREF_OFF; pref <= HDR_PREF_AUTO; pref++) {
        hdr_decision d = {.pref = pref};
        for (unsigned i = 0; i < sizeof screens / sizeof *screens; i++) {
            char name[96];
            snprintf(name, sizeof name, "DM_HDR=%s, screen %u (potential %.0f): %s", pref ? "auto" : "0", i, screens[i], pref && want_auto[i] ? "HDR" : "SDR");
            EXPECT(name, pref ? want_auto[i] : 0, hdr_decision_screen(&d, screens[i]));
            EXPECT("the setting is unchanged", pref, d.pref);
        }
    }

    // The peak the game is told: potential × paper white within [paper white, 1600]
    EXPECT("XDR, 203: 1600 (the cap)", 1600, hdr_peak_nits(16.0, 203));
    EXPECT("potential 4, 203: 812", 812, hdr_peak_nits(4.0, 203));
    EXPECT("potential 1.01, 203: at least paper white", 205, hdr_peak_nits(1.01, 203));
    EXPECT("potential 0.5: paper white", 203, hdr_peak_nits(0.5, 203));
    EXPECT("NaN: paper white", 203, hdr_peak_nits(NAN, 203));
    // DM_HDR_PAPER_WHITE
    EXPECT("paper white unset: 203", 203, hdr_paper_white_parse(NULL));
    EXPECT("paper white 250", 250, hdr_paper_white_parse("250"));
    EXPECT("paper white 79: refused", -1, hdr_paper_white_parse("79")); EXPECT("paper white 1001: refused", -1, hdr_paper_white_parse("1001"));
    EXPECT("paper white 2x: refused", -1, hdr_paper_white_parse("2x"));

    // PQ (SMPTE ST 2084) at known code values: (code, nits) from the inverse EOTF
    const double pq[][2] = {{0, 0}, {0.062337, 0.1}, {0.508078, 100}, {0.580689, 203}, {0.751827, 1000}, {0.902572, 4000}, {1.0, 10000}};
    for (unsigned i = 0; i < sizeof pq / sizeof *pq; i++) {
        char name[64]; snprintf(name, sizeof name, "PQ %.6f → %.1f nits", pq[i][0], pq[i][1]);
        NEAR(name, pq[i][1], hdr_pq_nits(pq[i][0]), fmax(pq[i][1] * 1e-3, 1e-4));
    }
    NEAR("PQ below 0 → 0", 0, hdr_pq_nits(-0.1), 0); NEAR("PQ above 1 → 10000", 10000, hdr_pq_nits(1.5), 1e-6);
    // 10-bit: code 594 (of 1023) is paper white to within a 10-bit step
    NEAR("10-bit code 594 → about 203 nits", 203, hdr_pq_nits(594 / 1023.0), 2.0);
    // RGB10A2 unpack: R bits 0-9, G 10-19, B 20-29
    double c[3]; hdr_rgb10a2_codes(1023u | 594u << 10 | 0u << 20 | 3u << 30, c);
    NEAR("RGB10A2 R", 1.0, c[0], 1e-9); NEAR("RGB10A2 G", 594 / 1023.0, c[1], 1e-9); NEAR("RGB10A2 B", 0, c[2], 1e-9);
    // PQ → extended linear sRGB: paper white grey is 1.0 in every channel (the matrix's rows sum to 1), 1000 nits grey 4.93, clamped at the headroom
    double g[3] = {0.580689, 0.580689, 0.580689}, e[3];
    hdr_pq_to_edr(g, 203, 8, e); for (int i = 0; i < 3; i++) NEAR("paper white grey → 1.0", 1.0, e[i], 2e-3);
    double k[3] = {0.751827, 0.751827, 0.751827}; hdr_pq_to_edr(k, 203, 8, e); NEAR("1000 nits grey → 4.93", 1000 / 203.0, e[1], 5e-3);
    hdr_pq_to_edr(k, 203, 3, e); NEAR("1000 nits grey at headroom 3 → 3", 3, e[0], 0);
    // a BT.2020 primary red at paper white: outside BT.709, so negative green and blue in extended sRGB (kept), red above 1
    double r[3] = {0.580689, 0, 0}; hdr_pq_to_edr(r, 203, 8, e);
    NEAR("BT.2020 red: R 1.66", 1.660491, e[0], 4e-3); EXPECT("BT.2020 red: G below 0", 1, e[1] < 0); EXPECT("BT.2020 red: B below 0", 1, e[2] < 0);
    // The screenshots' SDR curve: unchanged to 0.8, paper white 0.926 (sRGB 247), continuous at the knee, never above 1
    NEAR("SDR shoulder: 0.5 unchanged", 0.5, hdr_sdr_shoulder(0.5), 0);
    NEAR("SDR shoulder: paper white", 1 - 0.2 * exp(-1), hdr_sdr_shoulder(1.0), 1e-12);
    EXPECT("SDR shoulder: paper white in sRGB bytes", 247, lround(hdr_srgb_encode(hdr_sdr_shoulder(1.0)) * 255));
    NEAR("SDR shoulder: continuous at 0.8", 0.8, hdr_sdr_shoulder(0.8 + 1e-9), 1e-8);
    EXPECT("SDR shoulder: 50 × paper white stays below 1", 1, hdr_sdr_shoulder(50) <= 1.0);

    // PQ encode (the inverse EOTF) at the same known points, and the round trip code → nits → code over the 10-bit range
    for (unsigned i = 0; i < sizeof pq / sizeof *pq; i++) {
        char name[64]; snprintf(name, sizeof name, "%.1f nits → PQ %.6f", pq[i][1], pq[i][0]);
        NEAR(name, pq[i][0], hdr_pq_code(pq[i][1]), 2e-5);
    }
    { double worst = 0; for (int v = 0; v <= 1023; v++) { double d = fabs(hdr_pq_code(hdr_pq_nits(v / 1023.0)) - v / 1023.0); if (d > worst) worst = d; }
      EXPECT("PQ round trip: every 10-bit code within a tenth of a step", 1, worst < 0.1 / 1023); }
    NEAR("PQ encode below 0 → 0", 0, hdr_pq_code(-1), 0); NEAR("PQ encode above 10000 → 1", 1, hdr_pq_code(20000), 1e-12);
    // BT.709 → BT.2020 → BT.709 is the identity (the two matrices are inverses), and white stays white
    { double worst = 0; for (int i = 0; i < 3; i++) for (int j = 0; j < 3; j++) { double v = 0; for (int m = 0; m < 3; m++) v += HDR_BT2020_TO_709[i][m] * HDR_BT709_TO_2020[m][j]; double d = fabs(v - (i == j)); if (d > worst) worst = d; }
      EXPECT("BT.709 → BT.2020 → BT.709: the identity within 1e-4", 1, worst < 1e-4); }
    // Frame generation's window picture in HDR (hdr_fg_encode, hdr_fg_comp; the shader is nvn_framegen.inc's fg_comp, encode 2)
    { double white[3] = {1, 1, 1}, code[3]; hdr_fg_encode(white, 203, code);
      for (int i = 0; i < 3; i++) NEAR("generated frame: scene white 1.0 → the paper-white code", 0.580689, code[i], 2e-4); }
    { double neg[3] = {-0.5, -0.5, -0.5}, code[3]; hdr_fg_encode(neg, 203, code); NEAR("generated frame: a negative scene value → code 0", 0, code[0], 0); }
    // a still scene: generated = real scene, so the picture is the real frame's window code, bit for bit, whatever the window holds (the game's own grading included)
    { const double wins[][3] = {{0.580689, 0.2, 0.9}, {0, 0, 0}, {1, 1, 1}, {594 / 1023.0, 12 / 1023.0, 1000 / 1023.0}}; const double scenes[][3] = {{0.3, 0.7, 1.9}, {0, 0, 0}, {40, 40, 40}, {0.01, 2.5, 0.4}};
      int same = 1; for (unsigned n = 0; n < 4; n++) { double out[3]; hdr_fg_comp(wins[n], scenes[n], scenes[n], 203, out); for (int i = 0; i < 3; i++) same &= out[i] == wins[n][i]; }
      EXPECT("generated frame, still scene: the real frame's code exactly", 1, same); }
    // a window that follows the model (window = encode(real scene)): the generated picture, decoded as the present decodes a real HDR frame (hdr_pq_to_edr, fs_edr), is the
    // generated scene's linear colour with paper white = 1: the generated and the real frame go through one transfer
    { const double reals[][3] = {{0.2, 0.2, 0.2}, {0.9, 0.1, 0.05}, {0, 0, 0}, {3.0, 2.0, 1.0}}; const double gens[][3] = {{0.6, 0.6, 0.6}, {0.1, 0.8, 0.3}, {2.5, 2.5, 2.5}, {0.05, 0.05, 0.05}};
      for (unsigned n = 0; n < 4; n++) { double win[3], out[3], edr[3]; hdr_fg_encode(reals[n], 203, win); hdr_fg_comp(win, gens[n], reals[n], 203, out); hdr_pq_to_edr(out, 203, 16, edr);
          for (int i = 0; i < 3; i++) { char name[96]; snprintf(name, sizeof name, "generated frame %u channel %d: shown as the generated scene's light", n, i); NEAR(name, gens[n][i], edr[i], fmax(gens[n][i] * 4e-3, 2e-3)); } } }
    // the old path for comparison: the linear scene value written as a PQ code (what the generated frame held before): scene white 1.0 is code 1.0, 10000 nits, 49 times the
    // real frame's paper white
    { double lin[3] = {1, 1, 1}, e2[3]; hdr_pq_to_edr(lin, 203, 100, e2); EXPECT("the linear value as a PQ code is not the real frame's light (white → 49 × paper white)", 1, e2[1] > 40); }
    // a brighter generated pixel gives a larger code, a darker one a smaller, and the result stays within 0..1
    { double win[3] = {0.5, 0.5, 0.5}, sc[3] = {0.2, 0.2, 0.2}, up[3] = {0.4, 0.4, 0.4}, dn[3] = {0.1, 0.1, 0.1}, big[3] = {1e6, 1e6, 1e6}, o1[3], o2[3], o3[3];
      hdr_fg_comp(win, up, sc, 203, o1); hdr_fg_comp(win, dn, sc, 203, o2); hdr_fg_comp(win, big, sc, 203, o3);
      EXPECT("generated frame: brighter scene, larger code", 1, o1[0] > win[0]); EXPECT("generated frame: darker scene, smaller code", 1, o2[0] < win[0]); EXPECT("generated frame: clamped to 1", 1, o3[0] <= 1.0); }
    // paper white moves the code: the same scene at 400 nits paper white is brighter than at 203
    { double white[3] = {1, 1, 1}, c203[3], c400[3]; hdr_fg_encode(white, 203, c203); hdr_fg_encode(white, 400, c400); EXPECT("generated frame: a higher paper white, a larger code", 1, c400[0] > c203[0]); NEAR("400 nits", 400, hdr_pq_nits(c400[1]), 0.5); }
    printf("== %d checks, %d failed ==\n", cases, failed);
    return failed != 0;
}
