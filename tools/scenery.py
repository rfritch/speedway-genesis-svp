"""Scenery that moves smoothly: one sky all the way round, stands, cliffs and forest as flat surfaces, trees and signs as pictures
in many sizes. The chip places the pictures itself, from the same corner points as the track."""
import math, sys
from collections import defaultdict
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
sys.path.insert(0, str(Path(__file__).parent))
from scene import *; from shelf import fit

PANO, PROWS, PHOR = 1208, 100, 67           # the sky: pixels all the way round, rows, row of the horizon
STEP, ZNEAR, LEVELS, PAD, ROWS = 1.08, 176, 42, 5, 80       # picture sizes: from 11 m to 256 m; at most ROWS rows above the foot are ever on the screen
FAR = 3900                                  # the chip's depth table ends at 4095
SUN = np.array([.35, .85, -.35]) / np.linalg.norm([.35, .85, -.35])
rnd = np.random.RandomState(5)


def sky(d, yaw_mountain):
    """Clouds all the way round, the snowy mountain once; below the horizon a line of far woods, then grass."""
    a = d['sky'].astype(float); clouds = a[:, 160:470]; row = a[:, :150]
    for q in (clouds, clouds[:, ::-1], clouds, a[:, 420:]):
        k = 40; m = np.linspace(0, 1, k)[None, :, None]; row = np.hstack([row[:, :-k], row[:, -k:] * (1 - m) + q[:, :k] * m, q[:, k:]])
    im = np.stack([np.asarray(Image.fromarray(row[..., c].astype(np.float32)).resize((PANO, 100), Image.LANCZOS)) for c in range(3)], 2)
    o = np.zeros((PROWS, PANO, 3)); o[:PHOR] = im[92 - PHOR:92]; o[PHOR:] = (36, 109, 36)
    for x in range(PANO):
        t = x / PANO * 2 * np.pi; h = int(4 + 1.6 * math.sin(t * 23) + 1.3 * math.sin(t * 57 + 1) + 1.0 * math.sin(t * 131)); o[PHOR - h:PHOR + 3, x] = (18, 72, 58)
    return np.roll(o, int(round(yaw_mountain - 32 * PANO / row.shape[1])), 1).clip(0, 255)


def sample(f, u, v):
    rgb, cov = f['lv'][0]; h, w = cov.shape
    def wrap(c, n, m):
        i = np.floor(c).astype(int) % (n * 2 if m else n); return np.where(i >= n, n * 2 - 1 - i, i)
    ui, vi = wrap(u, w, f['mx']), wrap(v, h, f['my']); return rgb[vi, ui], cov[vi, ui]


def mean_colour(f):
    if not f['tex']: return f['col'], 1.
    a = (np.random.RandomState(1).dirichlet(np.ones(len(f['uv'])), 200) @ f['uv']).T
    c, m = sample(f, a[0], a[1]); return (c * m[:, None]).sum(0) / max(1e-6, m.sum()), m.mean()


def front(faces, look, dens):
    """Picture of some faces seen from the direction 'look' without perspective -> RGBA, pixels per metre = dens; and its foot."""
    look = np.array([look[0], 0, look[2]]); look /= np.linalg.norm(look); r = np.array([look[2], 0, -look[0]])
    P = [np.stack([f['v'] @ r, f['v'][:, 1], f['v'] @ look], 1) for f in faces]
    A = np.concatenate(P); x0, x1, y0, y1 = A[:, 0].min(), A[:, 0].max(), A[:, 1].min(), A[:, 1].max(); w, h = max(2, int((x1 - x0) * dens)), max(2, int((y1 - y0) * dens))
    im = np.zeros((h, w, 4)); zb = np.full((h, w), 1e9); xs, ys = np.meshgrid((np.arange(w) + .5) / dens + x0, y1 - (np.arange(h) + .5) / dens)
    for f, p in sorted(zip(faces, P), key=lambda t: t[0]['trn']):
        for k in range(1, len(p) - 1):
            a, b, c = p[0], p[k], p[k + 1]; ar = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            if abs(ar) < 1e-6: continue
            w0 = ((b[0] - xs) * (c[1] - ys) - (b[1] - ys) * (c[0] - xs)) / ar; w1 = ((c[0] - xs) * (a[1] - ys) - (c[1] - ys) * (a[0] - xs)) / ar; w2 = 1 - w0 - w1
            z = w0 * a[2] + w1 * b[2] + w2 * c[2]; hit = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6) & (z - .4 * f['trn'] < zb)
            if not hit.any(): continue
            if f['tex']:
                uv = f['uv']; q = w0[..., None] * uv[0] + w1[..., None] * uv[k] + w2[..., None] * uv[k + 1]; col, cov = sample(f, q[..., 0], q[..., 1]); hit &= cov > .42
            else: col = np.broadcast_to(f['col'], (h, w, 3))
            im[hit, :3] = np.clip(col[hit], 0, 255); im[hit, 3] = 255; zb[hit] = z[hit]
    foot = r * (x0 + x1) / 2 + look * A[:, 2].mean(); foot[1] = y0; return im, foot


class Scenery:
    """polys: (corners in 1/16 m, colour or name of a pattern); items = trees and signs: (foot, picture, steps larger than drawn)."""
    def __init__(self, d, p):
        self.d, self.p, self.polys, self.items, self.art = d, p, [], [], []
        have = {frozenset(map(tuple, p.verts[list(q['v'][:q['n']])])) for q in p.polys}; key = lambda f: frozenset(tuple(int(round(c * 16)) for c in v) for v in f['v'])
        T = defaultdict(list)
        for f in d['faces']:
            if key(f) not in have: T[f['tile'] if f['tex'] else f['cb']].append(f)
        self.trees(T); self.signs(T); self.surfaces(T)

    def picture(self, rgba, metres): self.art.append((rgba, metres)); return len(self.art) - 1

    def put(self, foot, art, scale=1.): self.items.append((np.round(np.array(foot) * 16).astype(int), art, int(round(math.log(scale) / math.log(STEP)))))

    def trees(self, T):
        for tile in ((0, 512, 768), (0, 1280, 256)):
            rgb, cov = T[tile][0]['lv'][0]; im = np.dstack([np.clip(rgb * (1.12 if tile[1] == 512 else 1.5), 0, 255), (cov > .42) * 255.]).transpose(1, 0, 2); low = np.where(im[..., 3].any(1))[0][-1] + 1
            a = self.picture(im[:low], 24. * low / len(im)); seen = {}
            for f in T[tile]:                       # every tree is folded or crossed from pieces that meet at its trunk
                v, uv = f['v'], f['uv']; m = np.abs(uv[:, 1] % 128 - 64) < 2
                if m.sum() < 2: continue
                c = v[m].mean(0); seen[round(c[0]), round(c[2])] = (c[0], v[:, 1].min(), c[2], np.ptp(v[:, 1]))
            for x, y, z, h in seen.values(): self.put((x, y, z), a, h / 24)
        self.ntrees = len(self.items)

    def signs(self, T):
        pts = self.d['pts']; take = lambda *ks: [f for k in ks for f in T.pop(k, [])]
        def sign(fs, dens=6., back=8, cut=0.):          # cut: metres at its foot that a wall hides
            c = np.mean([f['v'].mean(0) for f in fs], 0); n = int(np.linalg.norm((pts - c)[:, [0, 2]], axis=1).argmin())
            im, foot = front(fs, c - pts[(n - back) % 128], dens); im = im[:len(im) - int(cut * dens)]; foot[1] += cut; self.put(foot, self.picture(im, len(im) / dens))
        sign(take((0, 1408, 0), (0, 768, 768), (0, 768, 896), (0, 768, 640), (0, 896, 512), (0, 896, 640), (0, 768, 512)), cut=7.)        # roulette tower
        sign(take((0, 768, 256)), 10.)
        sign(take((0, 384, 0), (0, 256, 0)), 4., 14)                                                                             # the figure in the cliff
        im, foot = front(take((0, 1152, 0), (0, 1088, 0)), self.d['tan'][78], 14.); h, w = im.shape[:2]
        reel = Image.new('RGB', (w, h)); q = ImageDraw.Draw(reel)
        for k in range(3):                          # bell, seven, cherries behind the three windows
            x = int(w * (k + .5) / 3); s = w / 9; y = h - 42; q.rectangle((x - w / 6, 0, x + w / 6, h), fill=(255, 246, 215)); P = lambda *t: [(x + a * s, y + b * s) for a, b in t]
            if k == 1: q.polygon(P((-.6, -1), (.6, -1), (.6, -.6), (0, 1), (-.4, 1), (.15, -.6), (-.6, -.6)), fill=(236, 34, 26))
            elif k == 0: q.polygon(P((-.15, -1), (.15, -1), (.5, .4), (.75, .7), (-.75, .7), (-.5, .4)), fill=(252, 190, 24))
            else:
                q.line(P((-.4, 0), (.1, -1), (.4, 0)), fill=(40, 120, 30), width=3); q.ellipse(P((-.8, 0), (-.05, .8)), fill=(222, 26, 34)); q.ellipse(P((.05, -.1), (.8, .7)), fill=(222, 26, 34))
        hole = im[..., 3] == 0; im[hole, :3] = np.asarray(reel)[hole]; im[..., 3] = 255; self.arch = foot; self.put(foot, self.picture(im, h / 14.))
        [sign(take(k), 8.) for k in ((0, 640, 256), (0, 864, 576))]
        for f in take((0, 736, 576)): sign([f], 6.)
        fs = take((0, 960, 0), (0, 960, 64)); [sign([a, b], 14.) for a, b in zip(fs[:2], fs[2:])]

    def add(self, V, col, near=0, far=99999, least=20):
        if isinstance(col, str) and col in TEXTURES: col += f'.{len(self.polys) * 7 % 11 % 3}'
        self.polys.append((np.round(np.asarray(V) * 16).astype(int), col, near, far, least))      # drawn from 'near' to 'far' only

    def surfaces(self, T):
        skip = {622, (1, 768, 256), (1, 864, 352), (0, 640, 928), (1, 960, 640), (1, 960, 704), (0, 928, 0), (0, 0, 512), (0, 128, 512), (0, 128, 640), (0, 512, 768), (0, 1280, 256), (0, 576, 896)}
        self.rocks(T.pop((0, 0, 256)))
        for k, fs in T.items():
            for f in fs if k not in skip else ():
                if k == (1, 864, 288) and np.linalg.norm((f['v'].mean(0) - self.arch)[[0, 2]]) < 16: continue      # the back of the slot machine
                v = f['v']; nl = np.linalg.norm(f['n']); shade = min(1.16, .84 + .32 * abs(f['n'] @ SUN) / nl) if nl > 1e-4 else 1.; four = len(v) == 4
                if four:                                    # its lower and its upper edge, both in the same direction
                    i = min(range(4), key=lambda i: v[i, 1] + v[(i + 1) % 4, 1]); lo0, lo1, hi1, hi0 = (v[(i + j) % 4] for j in range(4))
                    at = lambda a, h: (lo0 * (1 - a) + lo1 * a) * (1 - h) + (hi0 * (1 - a) + hi1 * a) * h
                    box = lambda a, b, c, e: [at(a, b), at(c, b), at(c, e), at(a, e)]
                if k == (0, 0, 640) and four:               # the crowd: rows of seats
                    self.add(box(0, 0, 1, 1), 'crowd1' if v[:, 1].mean() > 15 else 'crowd0')
                elif k in ((0, 0, 768), (0, 896, 768), (1, 768, 128)) and four:     # the edge of the forest
                    body, top = (.50, .86) if k != (1, 768, 128) else (.22, .5); n = max(2, int(round(np.linalg.norm(lo1 - lo0) / 7))); g = f'forest{len(self.polys) % 2}'
                    self.add(box(0, 0, 1, body), g)
                    for m, near, far in ((n, 0, 1400), (max(1, n // 2), 1400, 99999)):
                        for j in range(m): self.add([at(j / m, body), at((j + 1) / m, body), at((j + .3 + .4 * rnd.rand()) / m, body + (top - body) * (.55 + .45 * rnd.rand()))], g, near, far)
                elif k == (1, 768, 448) and four:           # the glass stand
                    self.add(box(.03, .04, .97, .93), f'glass{len(self.polys) % 2}')
                elif k == (0, 1280, 0) and four:
                    c = mean_colour(f)[0]; self.add(box(0, 0, 1, .55), c * .8); self.add(box(0, .55, 1, 1), c * 1.3)
                else:
                    c, m = mean_colour(f)
                    if m >= .3: self.add(v[:4], c * shade, least=60)

    def rocks(self, fs):
        """The cliffs: neighbouring triangles that lie almost in one plane become one surface; five kinds of rock by brightness."""
        q = [(np.round(f['v'] * 16), f['n'] / max(1e-6, np.linalg.norm(f['n'])), mean_colour(f)[0] @ LUM) for f in fs]; tri = [i for i, t in enumerate(q) if len(t[0]) == 3]; edge = {}; done = set(); out = [t for t in q if len(t[0]) > 3]; pairs = []
        for i in tri:
            V = q[i][0]
            for a in range(3):
                e = frozenset((tuple(V[a]), tuple(V[(a + 1) % 3]))); o = edge.setdefault(e, (i, a))
                if o[0] != i: pairs.append((-abs(q[i][1] @ q[o[0]][1]), i, a, *o))
        for d, i, a, j, b in sorted(pairs):
            if d > -.80 or i in done or j in done: continue
            A, B = q[i][0], q[j][0]; R = np.array([A[(a + 2) % 3], A[a], B[(b + 2) % 3], A[(a + 1) % 3]]); n = q[i][1]; s = [np.cross(R[k - 3] - R[k], R[k - 2] - R[k - 3]) @ n for k in range(4)]
            if min(s) > 0 or max(s) < 0: done |= {i, j}; out.append((R, n, (q[i][2] + q[j][2]) / 2))
        out += [q[i] for i in tri if i not in done]; l = np.array([t[2] * (.7 + .5 * abs(t[1] @ SUN)) for t in out]); rank = np.argsort(np.argsort(l)) / len(l); print('cliffs: %d surfaces from %d' % (len(out), len(q)))
        for t, r in zip(out, rank): self.add(t[0][:4] / 16, f'rock{int(r * 2.99)}')

    def patterns(self, pal):
        """Two rows of four pixels each, for surfaces that are not smooth. As a number: 1, upper row, lower row."""
        P = pal * SC; out = {}
        def mix(name, src, bright, seed):
            want = src.mean(0) * bright; r = np.random.RandomState(seed); ix = (((src[:, None] * SC - P[None, 1:]) ** 2).sum(-1)).argmin(1) + 1
            Q = ix[r.randint(0, len(ix), (4000, 8))]; e = ((P[Q].mean(1) - want * SC) ** 2).sum(1) - 40 * np.array([len(set(q)) for q in Q]); a = Q[e.argmin()]
            w = lambda t: int(t[0]) << 12 | int(t[1]) << 8 | int(t[2]) << 4 | int(t[3]); out[name] = 1 << 32 | w(a[:4]) << 16 | w(a[4:])
        tex = lambda t: next(x for x in self.d['faces'] if x['tile'] == t)['lv']
        for k in range(2): mix(f'glass{k}', tex((1, 768, 448))[0][0].reshape(-1, 3), (1.04, .92)[k], 20 + k)
        for i, n in enumerate(TEXTURES): out.update({f'{n}.{j}': 1 << 32 | i * 4 * 1088 << 16 | j * 341 % 1024 for j in range(3)})      # first pixel of the lower row 0 = a texture and where in it to begin, see dsp.py
        return out


TEXTURES = 'rock0 rock1 rock2 crowd0 crowd1 forest0 forest1'.split()


def textures(d, pal):
    """64 x 64 pixels each, four times, shifted by one pixel each time; 64 rows and four more follow each other as one long strip."""
    tex = lambda t: next(x for x in d['faces'] if x['tile'] == t)['lv'][0]; out = b''; grey = pal.copy(); grey[np.ptp(pal, 1) > 0] = 9e3; dark = pal.copy(); dark[0] = 9e3; grey[0] = 9e3
    def small(im, w, h): return np.stack([np.asarray(Image.fromarray(im[..., c].astype(np.float32)).resize((w, h), Image.BOX)) for c in range(3)], 2)
    for n in TEXTURES:
        kind, k = n[:-1], int(n[-1])
        if kind == 'rock': im = small(tex((0, 0, 256))[0], 64, 64) @ LUM; im = (im - im.mean()) * .85 + (78, 100, 122)[k]; ix = dither(np.repeat(im[..., None], 3, 2).clip(20, 255), grey, 34)
        elif kind == 'crowd': im = tex((0, 0, 640))[0]; im = np.tile(small(im, 32, 32), (2, 2, 1)); im = (im - im.mean((0, 1))) * 1.1 + im.mean((0, 1)) * np.array([1.16, .95, .72]) * (1.0, .8)[k]; ix = dither(im.clip(0, 255), np.where((pal[:, :1] > 200) & (pal[:, 2:] < 60), 9e3, dark), 30)      # no bright yellow
        else:
            c, a = tex((0, 0, 768)); c = np.where(a[..., None] > .5, c, np.nan); w = c.shape[1]; full = np.where((a > .5).all(0))[0]; g = c[:, full[0]:full[-1] + 1] if len(full) else np.nan_to_num(c, nan=40.); g = tex((1, 896, 128))[0]
            im = small(g, 64, 64); im = ((im - im.mean((0, 1))) * 1.8 + im.mean((0, 1)) * (1.25, 1.0)[k]).clip(0, 255); ix = dither(im, dark, 30)
        s = np.concatenate([ix[r % 64] for r in range(69)]).astype(np.uint16)
        for sh in range(4): q = s[sh:sh + 4352].reshape(-1, 4); out += (q[:, 0] << 12 | q[:, 1] << 8 | q[:, 2] << 4 | q[:, 3]).astype('>u2').tobytes()
    return out


def level_z(k): return ZNEAR * STEP ** k


def art_job(a):
    """All sizes of one picture"""
    (rgba, metres), pal = a; out = []; h = len(rgba)
    for k in range(LEVELS):
        q = metres * FY / (level_z(k) / 16) / h; keep = min(h, int(math.ceil(ROWS / q))); im = rgba[h - keep:]; qx = q * FX / FY
        out.append(None if im.shape[1] * qx > 420 else fit(im, qx, q, pal, 0, im.shape[1] / 2, keep))
    first = next(x for x in out if x); return [x or first for x in out]


if __name__ == '__main__':                  # a look at the sky and at all pictures
    from scenery_data import load_faces; from assets32x import load
    d, p, B = load_faces(), load(), Path(__file__).parent.parent / 'build'; s = Scenery(d, p); pal = np.load(B / 'pal.npy')
    print('trees', s.ntrees, 'signs', len(s.items) - s.ntrees, 'surfaces', len(s.polys), {k: hex(v) for k, v in s.patterns(pal).items()}); T, kb = [], []
    for a in s.art: o = art_job((a, pal)); kb.append(sum(-(-i.shape[1] // 4) * 2 * i.shape[0] for i, _, _ in o) // 1024); T.append(o[16][0])
    print('KB', kb, sum(kb), [(a[0].shape[:2], round(a[1], 1)) for a in s.art]); o = np.zeros((290, PANO, 3)) + [90, 0, 90]; o[:PROWS] = sky(d, 600); x, y = 0, 195
    for t in T:
        if x + t.shape[1] > PANO: x, y = 0, 285
        if x + t.shape[1] <= PANO: o[y - t.shape[0]:y, x:x + t.shape[1]] = np.where(t[..., None] > 0, pal[t], [90, 0, 90]); x += t.shape[1] + 6
    Image.fromarray(o.astype(np.uint8)).save(B / 'arts.png')
