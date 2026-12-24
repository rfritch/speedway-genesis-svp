"""Sound: the arcade's song and voices for the Genesis' 8-bit sample channel, the Z80 program that plays them, and the engine
note for the FM chip. All recordings come from the 32X build's asset pack and keep its playing speed of 11 kHz.

Every sample is a step of a fixed table of 16 (4 bits). A step list is found by dynamic programming over all 256 levels,
and always starts and ends at the middle, so any bar of music can follow any other without a click."""
import sys
from pathlib import Path
import numpy as np, numba
sys.path.insert(0, str(Path(__file__).parent)); from assets32x import load; from z80 import assemble
B = Path(__file__).resolve().parent.parent / 'build'
table16 = lambda up, odd: np.array([0] + up + [odd] + [-x for x in up])
STEPS = np.array([table16([1, 3, 7, 13, 20, 34, 58], -95), table16([1, 3, 7, 21, 46, 71, 106], -113)])     # for music, for all others: found by trial
RATE = 3579545 / 324
PAIR, WORK = 648, 221
SCREECH_LOOP = 4096


@numba.njit(cache=True)
def encode(x, steps, limit):
    """x: wanted levels -128..127. Returns 4-bit codes; level starts and ends at 0 and stays within +-limit."""
    n = len(x); INF = 1e18; cost = np.full(256, INF); cost[128] = 0.; back = np.zeros((n, 256), np.uint8)
    for i in range(n):
        new = np.full(256, INF)
        for s in range(256):
            c = cost[s]
            if c >= INF: continue
            for k in range(16):
                t = s + steps[k]
                if t < 128 - limit or t > 128 + limit: continue
                e = c + (x[i] + 128 - t) ** 2
                if e < new[t]: new[t] = e; back[i, t] = k
        cost = new
    out = np.zeros(n, np.uint8); s = 128
    for i in range(n - 1, -1, -1): out[i] = back[i, s]; s -= steps[out[i]]
    return out


@numba.njit(parallel=True, cache=True)
def encode_all(X, L, limit, kind, steps):
    out = np.zeros(X.shape, np.uint8)
    for i in numba.prange(len(L)): out[i, :L[i]] = encode(X[i, :L[i]], steps[kind[i]], limit[i])
    return out


def ima(b, pred=0, idx=0):
    step = [7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767]
    o = np.zeros(len(b) * 2)
    for i, c in enumerate(np.stack([b & 15, b >> 4], 1).ravel().tolist()):
        s = step[idx]; d = (s >> 3) + (s if c & 4 else 0) + (s >> 1 if c & 2 else 0) + (s >> 2 if c & 1 else 0)
        pred = max(-32768, min(32767, pred - d if c & 8 else pred + d)); idx = max(0, min(88, idx + (-1 if c & 7 < 4 else ((c & 7) - 3) * 2 if c & 4 else -1))); o[i] = pred
    return o


def stretch(x, n): return np.interp(np.arange(n) * (len(x) - 1) / (n - 1), np.arange(len(x)), x)


def soft(x, top):
    """Keep peaks under top without hard clipping."""
    k = top * .75; a = np.abs(x); return np.where(a > k, np.sign(x) * (k + (top - k) * np.tanh((a - k) / (top - k))), x)


DRIVER = '''
 .equ LO, 0x0E
 .equ RING, 0x18
 .equ ZERO, 0x1A00
 .equ V, 0x1A40
 .equ BARTAB, 0x1B
 .equ ORDER, 0x1C
 .equ FQ, 0x1D
 .equ FLAG, V
 .equ VNEW, V+1
 .equ VCN, V+2
 .equ VNN, V+4
 .equ VPAGE, V+6
 .equ VLOOP, V+7
 .equ BASEVOL, V+8
 .equ MNEW, V+9
 .equ FQN, V+10
 .equ VOLP, V+16
 .equ OUT1, V+17
 .equ OUT2, V+18
 .equ MMARK, V+19
 .equ VMARK, V+20
 .equ VMVOL, V+21
 .equ MWR, V+22
 .equ VWR, V+23
 .equ MC, V+24
 .equ MN, V+26
 .equ VC, V+28
 .equ VN, V+30
 .equ MSEQ, V+32
 di
 ld sp,0x1FF0
 ld de,RING*256
 ld b,128
 ld c,128
 ld ix,CMDV
 jp PAIR
; two samples per round, 324 cycles each. b, c = levels of music and voice, de = place in the two rings (music, voice page after)
PAIR:
 .start
 ld a,0x2A
 ld (0x4000),a
 ld a,(OUT2)
 ld (0x4001),a
 ld a,(de)
 ld l,a
 ld h,LO
 ld a,b
 add a,(hl)
 ld iyl,a
 inc h
 add a,(hl)
 ld b,a
 inc d
 ld a,(de)
 dec d
 inc e
 ld l,a
 inc h
 ld a,c
 add a,(hl)
 ld iyh,a
 inc h
 add a,(hl)
 ld c,a
 ld a,(VOLP)
 ld h,a
 ld a,iyl
 ld l,a
 ld a,(hl)
 add a,iyh
 ld (OUT1),a
 ld l,b
 ld a,(hl)
 add a,c
 ld (OUT2),a
 .pad! PAIR_HALF
 ld a,0x2A
 ld (0x4000),a
 ld a,(OUT1)
 ld (0x4001),a
 ld a,e
 and 31
 jp z,BOUND
 exx
 jp (ix)
BACK:
 exx
 jp PAIR
; every 32 bytes: does a new piece begin here? Then its level starts in the middle
BOUND:
 .at PAIR_HALF+67
 ld a,(MMARK)
 cp e
 jp nz,BO1
 ld b,128
 ld a,1
 ld (MMARK),a
 jp BO2
BO1:
 .at PAIR_HALF+94
 .pad! PAIR_HALF+131
BO2:
 .at PAIR_HALF+131
 ld a,(VMARK)
 cp e
 jp nz,BO3
 ld c,128
 ld a,(VMVOL)
 ld (VOLP),a
 ld a,1
 ld (VMARK),a
 .pad! PAIR_ALL-10
 jp PAIR
BO3:
 .at PAIR_HALF+158
 .pad! PAIR_ALL-10
 jp PAIR
; ---- one of these per round
CMDV:
 .start
 ld a,(VNEW)
 or a
 jp z,CV0
 xor a
 ld (VNEW),a
 ld hl,(VCN)
 ld (VC),hl
 ld hl,(VNN)
 ld (VN),hl
 exx
 ld a,e
 exx
 and 0xE0
 add a,96
 ld (VWR),a
 ld (VMARK),a
 ld a,(VPAGE)
 ld (VMVOL),a
CV1:
 ld ix,CMDM
 .pad WORK
 jp BACK
CV0:
 .at 27
 ld ix,CMDM
 .pad WORK
 jp BACK
CMDM:
 .start
 ld a,(MNEW)
 or a
 jp z,CM0
 dec a
 ld (MSEQ),a
 xor a
 ld (MNEW),a
 exx
 ld a,e
 exx
 and 0xE0
 add a,96
 ld (MWR),a
 ld (MMARK),a
 ld ix,MBAR
 .pad WORK
 jp BACK
CM0:
 .at 27
 ld ix,FM
 .pad WORK
 jp BACK
MBAR:
 .start
 ld a,(MSEQ)
 ld l,a
 ld h,ORDER
 ld a,(hl)
 add a,a
 add a,a
 ld l,a
 ld h,BARTAB
 ld a,(hl)
 ld (MC),a
 inc l
 ld a,(hl)
 ld (MC+1),a
 inc l
 ld a,(hl)
 ld (MN),a
 inc l
 ld a,(hl)
 ld (MN+1),a
 ld ix,FM
 .pad WORK
 jp BACK
FM:
 .start
 ld a,(FQN)
 or a
 jp z,FM0
 dec a
 ld (FQN),a
 add a,a
 ld l,a
 ld h,FQ
 ld a,(hl)
 ld (0x4000),a
 inc l
 ld a,(hl)
 ld (0x4001),a
 .pad WORK
 jp BACK
FM0:
 .at 27
 ld ix,MCHK
 .pad WORK
 jp BACK
MCHK:
 .start
 exx
 ld a,e
 exx
 ld hl,MWR
 sub (hl)
 cp 32
 jp c,MC0
 ld ix,MBANK
 .pad WORK
 jp BACK
MC0:
 .at 46
 ld ix,VCHK
 .pad WORK
 jp BACK
VCHK:
 .start
 exx
 ld a,e
 exx
 ld hl,VWR
 sub (hl)
 cp 32
 jp c,VC0
 ld hl,(VN)
 ld a,h
 or l
 jp z,VC1
 ld ix,VBANK
 .pad WORK
 jp BACK
VC0:
 .at 46
 ld ix,CMDV
 .pad WORK
 jp BACK
VC1:
 .at 80
 ld hl,ZERO
 ld a,(VWR)
 ld e,a
 ld d,RING+1
 ld ix,VCPY0
 .pad WORK
 jp BACK
'''


def stream(p, ring):
    """Fetch 32 bytes from the cartridge: choose the 32 KB window, work out the place, copy; never while the picture is being copied."""
    s = f'''{p}BANK:
 .start
 ld a,({p}C+1)
 srl a
 srl a
 ld hl,0x6000
''' + ' ld (hl),a\n rrca\n' * 6 + f''' xor a
 ld (hl),a
 ld (hl),a
 ld (hl),a
 ld ix,{p}SRC
 .pad WORK
 jp BACK
{p}SRC:
 .start
 ld hl,({p}C)
''' + ' add hl,hl\n' * 5 + f''' set 7,h
 ld a,({p}WR)
 ld e,a
 ld d,{ring}
 ld ix,{p}CPY0
 .pad WORK
 jp BACK
'''
    for k in range(4): s += f'''{p}CPY{k}:
 .start
 ld a,(FLAG)
 or a
 jp nz,{p}CP{k}
''' + ' ldi\n' * 8 + f''' ld ix,{p}CPY{k + 1}
 .pad WORK-24
 jp BACK
{p}CP{k}:
 .at 27
 .pad WORK
 jp BACK
'''
    return s + f'.equ {p}DUMMY, 0\n{p}CPY4:\n .start\n ld a,({p}WR)\n add a,32\n ld ({p}WR),a\n'


END_M = ''' ld hl,(MC)
 inc hl
 ld (MC),hl
 ld hl,(MN)
 dec hl
 ld (MN),hl
 ld a,h
 or l
 jp z,ME0
 ld ix,VCHK
 .pad WORK
 jp BACK
ME0:
 .at 127
 ld a,(MSEQ)
 inc a
 cp BARS
 jp nz,ME1
 ld a,LOOP
 ld (MSEQ),a
 ld ix,MBAR
 .pad WORK
 jp BACK
ME1:
 .at 161
 ld (MSEQ),a
 ld ix,MBAR
 .pad WORK
 jp BACK
'''
END_V = ''' ld hl,(VN)
 ld a,h
 or l
 jp z,VE0
 dec hl
 ld (VN),hl
 ld a,h
 or l
 jp z,VE1
 ld hl,(VC)
 inc hl
 ld (VC),hl
 ld ix,CMDV
 .pad WORK
 jp BACK
VE0:
 .at 67
 ld ix,CMDV
 .pad WORK
 jp BACK
VE1:
 .at 107
 ld a,(VLOOP)
 or a
 jp z,VE2
 ld hl,(VCN)
 ld (VC),hl
 ld a,(VNN)
 ld (VN),a
 ld ix,CMDV
 .pad WORK
 jp BACK
VE2:
 .at 134
 ld a,(VWR)
 ld (VMARK),a
 ld a,(BASEVOL)
 ld (VMVOL),a
 ld ix,CMDV
 .pad WORK
 jp BACK
'''


def engine(p):
    """The arcade's engine recording as a sum of 12 sine waves on three FM channels: (chip register writes, pitch factors)."""
    e = np.frombuffer(p.raw, np.int8, 8192, p.off['ENGINE_PCM_PTR']).astype(float); S = np.abs(np.fft.rfft(e)) * 2 / 8192; f0 = 8192 / 168.3
    amp = {h: np.sqrt((S[int(f0 * h) - 9:int(f0 * h) + 10] ** 2).sum()) for h in range(1, 17)}
    chans = [(1., (4, 5, 6, 8)), (1.007, (3, 10, 12, 15)), (.994, (5, 11, 13, 14))]                        # nearly the same pitch: the beating makes it rough
    use = {}
    for _, hs in chans:
        for h in hs: use[h] = use.get(h, 0) + 1
    norm = .19 / np.sqrt(sum(v * v for v in amp.values())); w = []
    for c, (_, hs) in enumerate(chans):
        w += [(0xB0 + c, 7), (0xB4 + c, 0xC0)]
        for h, op in zip(hs, (0, 4, 8, 12)):
            tl = int(np.clip(round(-20 * np.log10(max(amp[h] * norm / np.sqrt(use[h]), 1e-4)) / .75), 0, 127))
            w += [(0x30 + op + c, h), (0x40 + op + c, tl), (0x50 + op + c, 31), (0x60 + op + c, 0), (0x70 + op + c, 0), (0x80 + op + c, 0x0F)]
    hz = f0 / 8192 * 557 / 256 / 65536 * 11063                   # Hz of the note per Hz of the arcade's playing rate
    return w, [round(hz * m * 2 ** 20 / 53267 * 65536) for m, _ in chans]          # fnum in block 1 = rate * factor >> 16


def main():
    p = load(); u4 = lambda o, n: np.frombuffer(p.raw, '>u4', n, o).astype(int); O = p.off
    bars = np.frombuffer(p.raw, np.dtype([('o', '>u4'), ('l', '>u4'), ('p', '>i2'), ('i', '>u2')]), (O['MUSIC_ORDER_PTR'] - O['MUSIC_BAR_PTR']) // 12, O['MUSIC_BAR_PTR'])
    order = np.frombuffer(p.raw, np.uint8, p.num['MUSIC_BARS'], O['MUSIC_ORDER_PTR'])
    clips = [('music', ima(np.frombuffer(p.raw, np.uint8, int(b['l']), O['MUSIC_ADPCM_PTR'] + int(b['o'])), int(b['p']), int(b['i']) >> 4)) for b in bars]
    for i in range(15):
        a, l = u4(O['SFX_TABLE_PTR'] + 8 * i, 2); clips.append(('hit' if i in (11, 12, 13) else 'voice', ima(np.frombuffer(p.raw, np.uint8, int(l), O['SFX_DATA_PTR'] + int(a)))))
    sc = np.frombuffer(p.raw, np.int8, SCREECH_LOOP, O['SCREECH_PCM_PTR']).astype(float); clips.append(('screech', sc))
    top = dict(music=110, voice=98, hit=72, screech=42); peak = {k: max(np.percentile(np.abs(x), 99.95) for t, x in clips if t == k) for k in top}; X, L, lim, start, snr = [], [], [], [], {}
    for t, x in clips:
        g = top[t] / (peak[t] if t in ('music', 'screech') else np.percentile(np.abs(x), 99.9))
        n = max(1, int(round(len(x) / 64))) if t in ('music', 'screech') else -(-(len(x) + 24) // 64)
        y = soft((stretch(x, n * 64) if t in ('music', 'screech') else np.concatenate([x, np.zeros(n * 64 - len(x))])) * g * (1 if t != 'music' else 1.06), top[t]); X.append(y); L.append(n * 64); lim.append(top[t] + 2)
    A = np.zeros((len(X), max(L)))
    for i, y in enumerate(X): A[i, :len(y)] = y
    C = encode_all(A, np.array(L), np.array(lim), np.array([t != 'music' for t, _ in clips], int), STEPS); blob = bytearray(); table = []; lev = []
    for i, (t, _) in enumerate(clips):
        c = C[i, :L[i]]; v = np.cumsum(STEPS[int(t != 'music')][c]); assert v[-1] == 0 and np.abs(v).max() <= 127; lev.append(v); snr.setdefault(t, []).append(10 * np.log10((X[i] ** 2).sum() / ((X[i] - v) ** 2).sum()))
        table.append((len(blob) // 32, L[i] // 64)); blob += (c[0::2] | c[1::2] << 4).astype(np.uint8).tobytes()
    nb = len(bars); print('sound: %d KB;' % (len(blob) // 1024), 'signal to noise in dB:', ', '.join('%s %.0f' % (k, np.mean(v)) for k, v in snr.items()))
    np.save(B / 'sound_check.npy', np.array(lev, object), allow_pickle=True)
    # ---- the Z80's memory
    text = DRIVER + stream('M', 'RING') + END_M + stream('V', 'RING+1') + END_V
    z, S, end = assemble(text, dict(PAIR_HALF=PAIR // 2, PAIR_ALL=PAIR, WORK=WORK, BARS=len(order), LOOP=p.num['MUSIC_LOOP_BAR'])); z = bytearray(z); assert end < 0xE00
    b_ = np.arange(256); s8 = lambda v: bytes(int(x) & 255 for x in v)
    for k in (0, 1): z[0xE00 + k * 512:0xF00 + k * 512] = s8(STEPS[k][b_ & 15]); z[0xF00 + k * 512:0x1000 + k * 512] = s8(STEPS[k][b_ >> 4])
    for k, vol in enumerate((1, .75, .5, .27, 0)): z[0x1200 + k * 256:0x1300 + k * 256] = s8(np.round((b_ - 128) * vol))
    z[0x1C00:0x1C00 + len(order)] = bytes(order.tolist())
    v = S['V']; z[S['VOLP']] = z[S['BASEVOL']] = z[S['VMVOL']] = 0x12; z[S['MMARK']] = z[S['VMARK']] = 1; z[S['OUT1']] = z[S['OUT2']] = 128
    (B / 'sound.bin').write_bytes(bytes(blob)); (B / 'z80.bin').write_bytes(bytes(z[:0x1D00]))
    lead = sum(table[order[k]][1] for k in range(p.num['MUSIC_LEAD_BARS'])) * 64; w, pitch = engine(p); arr = lambda x: '{' + ','.join(x) + '}'
    names = 'FLAG VNEW MNEW FQN BASEVOL VOLP'.split()
    (B / 'sound.h').write_text(f'#define COUNTDOWN_LEN {round(lead / RATE * 59.92)}\n#define MUSIC_LEAD {p.num["MUSIC_LEAD_BARS"]}\n#define NUM_BARS {nb}\n#define SCREECH 15\n' + ''.join(f'#define Z_{n} 0x{S[n]:04X}\n' for n in names)
        + 'static const struct { unsigned short at, len; } SOUNDS[] = ' + arr('{%d,%d}' % t for t in table) + ';      /* in units of 32 bytes = 64 samples: bars, then sounds */\n'
        + 'static const unsigned char SOUND_KIND[] = ' + arr(str(dict(voice=0, hit=1, screech=2)[t]) for t, _ in clips[nb:]) + ';\n'
        + 'static const unsigned char ENGINE_FM[][2] = ' + arr('{%d,%d}' % t for t in w) + ';\nstatic const unsigned short ENGINE_PITCH[3] = ' + arr(map(str, pitch)) + ';\n')
    print('Z80 program', end, 'bytes; countdown', round(lead / RATE * 59.92), 'refreshes')


if __name__ == '__main__': main()
