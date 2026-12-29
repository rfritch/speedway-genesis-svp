/* A strict model of the SVP, following ares (copyright ares team, Near et al; licence in THIRD_PARTY.md): instructions from ROM cost 4 cycles per word, from internal memory 1. 23 MHz. */
#include <stdint.h>
#include <string.h>
typedef uint16_t u16; typedef uint32_t u32; typedef int32_t s32; typedef int16_t s16; typedef uint8_t u8;
u16 rom[0x100000], dram[0x10000], iram[0x400], RAM[512], X, Y, ST, PC, FR[6]; u8 R[8];
u32 A, PMR[8], PMW[8], PMC; int SP, set, have, Z, N; uint64_t cyc; u32 prof[0x10000]; u32 bad, badpc;
static int fetchcost;
static u16 rd(u16 a) { if (a < 0x400) { cyc += 1; return iram[a]; } cyc += fetchcost; return rom[a]; }
static u32 P(void) { return (u32)((s32)(s16)X * (s16)Y) * 2u; }
static int inc(u16 m) { int i = m >> 11 & 7; if (!i) return 0; if (i != 7) i--; i = 1 << i; return m & 0x8000 ? -i : i; }
static void ow(u16 *d, u16 s) { for (int k = 0; k < 16; k += 4) if (s >> k & 15) *d = (u16)((*d & ~(15 << k)) | (s & 15 << k)); }
static void oops(void) { if (!bad++) badpc = PC; }

static u16 rext(int r) {
    if (r < 5) {
        if (set) { PMR[r] = PMC; set = 0; return 0; }
        have = 0;
        if (r != 4 && !(ST & 0x60)) { oops(); return 0; }
        u16 a = (u16)PMR[r], m = PMR[r] >> 16, d = 0;
        if ((m & 0xfff0) == 0x800) { PMR[r]++; d = rom[a | (m & 15) << 16]; }
        else if ((m & 0x47ff) == 0x18) { d = dram[a]; PMR[r] += inc(m); }
        else oops();
        PMC = PMR[r]; return d;
    }
    if (r == 6) { if (have) { set = 1; have = 0; return PMC >> 16; } have = 1; return (u16)PMC; }
    set = have = 0; return 0;
}
static void wext(int r, u16 d) {
    if (r < 5) {
        if (set) { PMW[r] = PMC; set = 0; return; }
        have = 0;
        if (r != 4 && !(ST & 0x60)) { oops(); return; }
        u16 a = (u16)PMW[r], m = PMW[r] >> 16;
        if ((m & 0x43ff) == 0x18) { if (m & 0x400) ow(&dram[a], d); else dram[a] = d; PMW[r] += inc(m); }
        else if ((m & 0xfbff) == 0x4018) { if (m & 0x400) ow(&dram[a], d); else dram[a] = d; PMW[r] += a & 1 ? 31 : 1; }
        else if ((m & 0x47ff) == 0x1c) { if (!(a & 0x8000)) oops(); /* a Mega EverDrive Pro needs bit 15 */ iram[a & 0x3ff] = d; PMW[r] += inc(m); }
        else oops();
        PMC = PMW[r]; return;
    }
    if (r == 6) { if (have) { PMC = (PMC & 0xffff) | (u32)d << 16; set = 1; have = 0; } else { PMC = (PMC & 0xffff0000) | d; have = 1; } return; }
    set = have = 0;
}
static u16 rg(int r) {
    switch (r) {
    case 0: return 0xffff; case 1: return X; case 2: return Y; case 3: return A >> 16; case 4: return ST;
    case 5: if (--SP < 0) SP = 5; return FR[SP];
    case 6: return PC; case 7: return P() >> 16; case 15: rext(7); return (u16)A;
    }
    return rext(r - 8);
}
static void wg(int r, u16 v) {
    switch (r) {
    case 0: case 7: return; case 1: X = v; return; case 2: Y = v; return; case 3: A = (A & 0xffff) | (u32)v << 16; return; case 4: ST = v; return;
    case 5: if (SP >= 6) { SP = 0; oops(); } FR[SP++] = v; return;
    case 6: PC = v; return; case 15: wext(7, v); A = (A & 0xffff0000) | v; return;
    }
    wext(r - 8, v);
}
static u16 *pr(int r, int b, int m) {
    u16 *p = RAM + (b << 8); u8 *i = R + (b << 2);
    if (r == 3) return p + m;
    u16 *q = p + i[r];
    if (m == 1 || m == 3) i[r]++;
    if (m == 2) i[r]--;
    return q;
}
#define PR1 pr(op & 3, op >> 8 & 1, op >> 2 & 3)
static u16 pr2(u16 op) { u16 *q = pr(op & 3, op >> 8 & 1, (op & 3) == 3 ? op >> 2 & 3 : 0); return rd((*q)++); }
static int test(u16 op) { int f = op >> 8 & 1; switch (op >> 4 & 7) { case 0: return !f; case 5: return Z == f; case 7: return N == f; } oops(); return 0; }
static void fl(u32 v) { Z = v == 0; N = v >> 31; }

/* runs until DONE (word F001) becomes nonzero or the limit is reached */
#ifdef _WIN32
__declspec(dllexport)
#endif
int run(int cost, uint64_t limit) {
    fetchcost = cost; uint64_t end = cyc + limit; dram[0xF001] = 0; memset(prof, 0, sizeof prof);
    while (cyc < end && !dram[0xF001]) {
        uint64_t c0 = cyc; u16 pc0 = PC, op = rd(PC++); int h = op >> 9, d = op >> 4 & 15; u32 v = 0;
        switch (h) {
        case 0: if (!op) break; if ((op & 15) == 7 && d == 3) A = P(); else wg(d, rg(op & 15)); break;
        case 1: wg(d, *PR1); break;
        case 2: { u16 t = rg(d); *PR1 = t; break; }
        case 3: A = (A & 0xffff) | (u32)RAM[op & 511] << 16; break;
        case 4: { u16 i = rd(PC++); wg(d, i); break; }
        case 5: wg(d, pr2(op)); break;
        case 6: { u16 i = rd(PC++); *PR1 = i; break; }
        case 7: RAM[op & 511] = A >> 16; break;
        case 9: wg(d, R[(op & 3) | (op >> 6 & 4)]); break;
        case 10: R[(op & 3) | (op >> 6 & 4)] = (u8)rg(d); break;
        case 12: case 13: case 14: case 15: R[op >> 8 & 7] = (u8)op; break;
        case 0x24: { u16 t = rd(PC++); if (test(op)) { if (SP >= 6) { SP = 0; oops(); } FR[SP++] = PC; PC = t; } break; }
        case 0x25: wg(d, rd(A >> 16)); break;
        case 0x26: { u16 t = rd(PC++); if (test(op)) PC = t; break; }
        case 0x48:
            if (!test(op)) break;
            switch (op & 7) { case 2: A = (u32)((s32)A >> 1); break; case 3: A <<= 1; break; case 6: A = 0u - A; break; case 7: if (A >> 31) A = 0u - A; break; }
            fl(A); break;
        case 0x1b: case 0x4b: case 0x5b:
            if (h == 0x5b) { A = 0; Z = 1; N = 0; } else { if (h == 0x4b) A += P(); else A -= P(); fl(A); }
            X = *pr(op & 3, 0, op >> 2 & 3); Y = *pr(op >> 4 & 3, 1, op >> 6 & 3); break;
        default: {
            int o = h >> 4, k = h & 15;
            if (o != 1 && o < 3) { oops(); break; }
            switch (k) {
            case 0: v = (op & 15) == 3 ? A : (op & 15) == 7 ? P() : (u32)rg(op & 15) << 16; break;
            case 1: v = (u32)*PR1 << 16; break;
            case 3: v = (u32)RAM[op & 511] << 16; break;
            case 4: v = (u32)rd(PC++) << 16; break;
            case 5: v = (u32)pr2(op) << 16; break;
            case 9: v = (u32)R[(op & 3) | (op >> 6 & 4)] << 16; break;
            case 12: v = (u32)(op & 255) << 16; break;
            default: oops();
            }
            switch (o) { case 1: A -= v; fl(A); break; case 3: fl(A - v); break; case 4: A += v; fl(A); break; case 5: A &= v; fl(A); break; case 6: A |= v; fl(A); break; case 7: A ^= v; fl(A); break; }
        } }
        prof[pc0] += (u32)(cyc - c0);
    }
    return dram[0xF001] != 0;
}
