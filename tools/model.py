"""Runs the chip program on the strict model: single pictures for places on the track, with realistic cycle counts."""
import ctypes as C, os, re, subprocess, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent)); from scene import cam
ROOT = Path(__file__).resolve().parent.parent; B = ROOT / 'build'; GCC = os.environ.get('HOST_GCC', 'gcc')
PARTS = 'main verts vloop nextpoly near0 clip part emit spans row0 row1 finish overlay ADDEND edgeR RUNR edgeL RUNL RC'.split()


class Model:
    def __init__(self, rom=ROOT / 'output/speedway_svp.md'):
        dll, src = B / 'svpmodel.dll', ROOT / 'tools/svpmodel.c'; os.environ['PATH'] = str(Path(GCC).parent) + ';' + os.environ['PATH']
        if not dll.exists() or dll.stat().st_mtime < src.stat().st_mtime:
            tmp = dll.with_suffix(f'.{os.getpid()}.dll'); subprocess.run([GCC, '-O2', '-shared', '-Wl,--export-all-symbols', '-o', str(tmp), str(src)], check=True)
            try: os.replace(tmp, dll)                       # several may start at once
            except OSError: tmp.unlink()
        self.d = d = C.CDLL(str(dll), winmode=0); d.run.argtypes = [C.c_int, C.c_uint64]
        g = lambda n, t, k: np.ctypeslib.as_array((t * k).in_dll(d, n))
        self.rom, self.dram, self.prof, self.ram = g('rom', C.c_uint16, 0x100000), g('dram', C.c_uint16, 0x10000), g('prof', C.c_uint32, 0x10000), g('RAM', C.c_uint16, 512)
        r = np.frombuffer(Path(rom).read_bytes(), '>u2'); self.rom[:len(r)] = r; self.v = lambda n, t=C.c_uint16: t.in_dll(d, n)
        self.v('PC').value = 0x400; h = (B / 'layout.h').read_text(); a = (B / 'assets.h').read_text()
        self.at = {k: int(x, 16) for k, x in re.findall(r'#define (\w+) 0x(\w+)UL', h)}
        self.off = [int(x.rstrip('UL'), 16) for x in re.search(r'NODE_AT\[128\] = \{(.*?)\}', h)[1].split(',')]
        self.pics = [tuple(map(int, t)) for t in re.findall(r'\{(\d+),(\d+),(\d+),(-?\d+),(-?\d+)\}', a)]; self.sizes = [int(x) for x in re.search(r'SIZE_OF\[\] = \{(.*?)\}', a)[1].split(',')]
        self.svp = {k: int(x, 16) for k, x in re.findall(r'#define SVP_(\w+) 0x(\w+)', h)}; self.num = {k: int(x) for k, x in re.findall(r'#define (\w+) (\d+)\n', a)}
        self.ground = int(re.search(r'GROUND_COL (\d+)', a)[1]); self.seen = [int(x) for x in re.search(r'SKY_SEEN\[128\] = \{(.*?)\}', a)[1].split(',')]; self.yaw = [int(x) for x in re.search(r'SKY_YAW\[\] = \{(.*?)\}', a)[1].split(',')]

    def sprite(self, pic, x, y, buf):
        """One picture with its foot at x, y: the 13 words the chip wants. Same arithmetic as put_pic() in md/main.c."""
        at, w, h, ax, ay = self.pics[pic]; at += self.at['SHELF_ADDR'] >> 1; x -= ax; y -= ay; S = self.svp; stride = w
        if y < 0: h += y; at -= y * w; y = 0
        h = min(h, 176 - y); wx, s = x >> 2, x & 3; prime = 0; end = S['CARNEXT']
        if h <= 0 or wx >= 64 or wx + w < (0 if s else 1): return []
        if s and wx + w < 64: end = S['CARFLUSH']
        c = max(0, -wx); n = min(w, 64 - wx) - c; wx += c; at += c
        if s and c: prime = 1; at -= 1
        k = S['CARSH'] if s else S['CARST']
        return [at & 0xffff, 0x800 | at >> 16, stride, h, S['ROWT1' if buf else 'ROWT0'] + y, (wx >> 1) * 32 + (wx & 1), prime, (S['CARSHEND'] - 7 * (n & 7)) if s else S['CARSTEND'] - 2 * (n & 7), k, end, (S['LISTC'] & 255) + 8 - (n >> 3), 1 << 15 - 4 * s & 0x7fff, 0xffff >> 4 * s]

    def picture(self, p, node, frac=0., lat=-40., cost=4, buf=0, limit=20_000_000, cars=()):
        O, M = cam(p, node, frac, lat); bg = int(node + frac + .5) & 127; m = M * 32767; m[0] *= .8; m = np.clip(np.round(m[[2, 0, 1]]), -32768, 32767)
        na = self.off[bg] >> 1; cb = self.at['SKY_ADDR'] >> 1; k = int(node + frac) & 127; w = self.num['SKY_W']; a = self.yaw[k]; b = (self.yaw[k - 127] - a + w * 8) % (w * 16) - w * 8; pan = ((int(a + b * (frac % 1)) + 8 >> 4) - 128) % w; row = min(max(self.num['SKY_HOR'] - 60 - int(np.floor(M[2][1] * 240)), 0), self.num['SKY_ROWS'] - 68); ba = cb + 256 + row * 188 + (pan >> 3); two = lambda a: [a & 0xffff, 0x800 | a >> 16]
        q = [int(round(x)) for x in O] + [int(x) for x in m.ravel()] + [buf] + two(na) + two(cb) + two(ba) + [pan & 3, pan >> 2 & 1, self.ground, 0x800 | self.at['CORNERS_ADDR'] >> 17, 0, self.seen[bg]]
        l = [self.sprite(*t, buf) for t in cars]; l = [t for t in l if t]; self.dram[0xF010:0xF011 + 13 * len(l)] = [len(l)] + sum(l, [])
        self.dram[0x6000:0x6000 + len(q)] = np.array(q) & 0xffff; self.dram[0xF000] = 1; c = self.v('cyc', C.c_uint64); a = c.value
        ok = self.d.run(cost, limit); return ok, c.value - a

    def image(self, pal, buf=0):
        w = self.dram[buf * 0x3000:buf * 0x3000 + 11264].reshape(11, 32, 16, 2).transpose(0, 2, 1, 3).reshape(176, 64)
        i = np.stack([w >> 12, w >> 8 & 15, w >> 4 & 15, w & 15], 2).reshape(176, 256); return pal[i].astype(np.uint8)


if __name__ == '__main__':
    from assets32x import load; from PIL import Image; import dsp
    p = load(); m = Model(); pal = np.load(B / 'pal.npy'); ims = []; tot = []
    _, S = dsp.build(); prof = np.zeros(0x10000)
    N = m.num['SIZES']; cars = [(l * 9 * N + v * N + k, x, y) for l, v, k, x, y in ((0, 4, 9, 128, 74), (1, 3, 6, 90, 85), (2, 5, 5, 170, 90), (3, 4, 4, 121, 100), (4, 7, 2, 240, 130), (5, 1, 0, 11, 170), (0, 6, 1, 263, 172))]
    for n in range(0, 128, 4):
        ok, cy = m.picture(p, n, .3, cars=cars); tot.append(cy); prof += m.prof
        if n % 16 == 0: ims.append(m.image(pal))
        if not ok: print('place', n, 'did not finish, pc', hex(m.v('PC').value)); break
    print('bad accesses', m.v('bad', C.c_uint32).value, 'first at', hex(m.v('badpc', C.c_uint32).value))
    t = np.array(tot) / 23e6 * 1000; print('ms per picture: mean %.0f max %.0f -> %.1f pictures/s' % (t.mean(), t.max(), 1000 / t.mean()))
    iv = sorted([(v, k) for k, v in S.items() if k in 'RUNR RUNL vloop nextpoly spans row0 row1 FILLEND'.split()]); iv = [(0, 'swapped')] + iv
    names = sorted([(S[k], k) for k in PARTS if S.get(k, 0) >= 0x400] + [(0, 'internal')])
    for (a, k), (b, _) in zip(names, names[1:] + [(0x10000, '')]):
        if prof[a:b].sum(): print('  %-9s %5.1f%%' % (k, 100 * prof[a:b].sum() / prof.sum()))
    Image.fromarray(np.vstack([np.hstack(ims[k:k + 4]) for k in range(0, len(ims), 4) if len(ims[k:k + 4]) == 4] or ims[:1])).save(B / 'model.png')
    print('internal memory:', ' '.join('%s %.1f%%' % (k, 100 * prof[a:b].sum() / prof.sum()) for (a, k), (b, _) in zip(iv, iv[1:] + [(0x400, '')])))
