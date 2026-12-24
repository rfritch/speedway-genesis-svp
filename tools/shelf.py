"""The other cars, cones, smoke and the roll: ready-made in every size, in the colours of the picture."""
import sys
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0, str(Path(__file__).parent))
from assets32x import load; from scene import SC, FX, FY

LIVERIES, VIEWS = [0, 1, 2, 3, 4, 5], 9      # the last two of the arcade's eight look like others in 16 colours
STEP, QMAX, QMIN = 1.22, 1.3, .1
BIG = .85                                   # so near, a car is either straight ahead or well to one side
RIVAL_FRAME = 22                            # after eleven views of your car, whole and damaged
SMOKE = (12, 18, 26, 36)


def fit(rgba, qx, qy, pal, shadow=0, ax=0, ay=0):
    """Scale a picture and put it into the 16 colours; 0 = see-through. Returns (index picture, foot x, foot y)."""
    h, w = rgba.shape[:2]; al = rgba[..., 3:] / 255.; src = np.dstack([rgba[..., :3] * al, al])
    nw, nh = max(3, int(round(w * qx))), max(2, int(round(h * qy)))
    big = np.stack([np.asarray(Image.fromarray(src[..., c].astype(np.float32)).resize((nw, nh), Image.BOX if qx < .7 else Image.HAMMING)) for c in range(4)], 2)
    a = big[..., 3]; rgb = np.clip(big[..., :3] / np.maximum(a, .01)[..., None], 0, 255); P = pal[1:]
    ix = np.where(a > .5, (((rgb[:, :, None] - P[None, None]) * SC) ** 2).sum(-1).argmin(-1) + 1, 0)
    fx, fy = ax * qx, ay * qy
    if shadow:                                              # a checkerboard of dark pixels on the road
        low = np.where((ix[int(nh * .75):] > 0).any(0))[0]; lo, hi = low[0], low[-1] + 1; sh = max(2, int(round(shadow * qy))); m = max(1, int(round(3 * qx)))
        ix = np.pad(ix, ((0, sh // 2 + (qy > .5)), (m, m)))
        for y in range(max(0, nh - sh), ix.shape[0]):
            d = int(abs(y - nh + .5) / sh * 5 * qx)
            for x in range(max(0, lo + d), min(ix.shape[1], hi + 2 * m - d)):
                if not ix[y, x] and (x + y) & 1: ix[y, x] = 13
        fx += m
    return ix, int(round(fx)), int(round(fy))


def levels():
    q, k = [], QMAX
    while k > QMIN: q.append(k); k /= STEP
    return q


def picture(p, i):
    im = p.carpix(i); _, w, h, ax, ay = p.cars[i][:5]; return np.dstack([p.pal[im], (im != 0) * 255.]), ax, ay


def car_job(a):
    pal, l, v = a; p = load(); im, ax, ay = picture(p, RIVAL_FRAME + l * 9 + v)
    return [fit(im, q * FX / 240, q * FY / 240, pal, 7, ax, ay) for q in levels()]


class Shelf:
    """All pictures one after another as 4-pixel words; none may cross a 128 KB border."""
    def __init__(self): self.data, self.table = bytearray(), []

    def add(self, ix, fx, fy):
        ix = np.pad(ix, ((0, 0), (0, -ix.shape[1] % 4))); h, w = ix.shape; d = ((ix[:, 0::2] << 4) | ix[:, 1::2]).astype(np.uint8).tobytes()
        if (len(self.data) & 0x1ffff) + len(d) > 0x20000: self.data += bytes(-len(self.data) % 0x20000)
        self.table.append((len(self.data) // 2, w // 4, h, fx, fy)); self.data += d

    def fill(self, pal, ex):
        p, q = load(), levels()
        jobs = [(pal, l, v) for l in LIVERIES for v in range(VIEWS)]
        for (_, l, v), c in zip(jobs, list(ex.map(car_job, jobs))):
            for k, t in enumerate(c):
                if q[k] > BIG and v in (3, 5): self.table.append((l * VIEWS + 4) * len(q) + k)      # the same as straight ahead, see below
                else: self.add(*t)
        self.table = [self.table[t] if isinstance(t, int) else t for t in self.table]
        self.cone = len(self.table); print('opponents: %d sizes, %d KB' % (len(q), len(self.data) // 1024))
        for f in range(8):                      # standing, then tumbling
            im, ax, ay = picture(p, p.num['CONE_FRAME'] + f)
            for n, k in enumerate(q):
                if f and n & 1: self.table.append(self.table[-1]); continue
                self.add(*fit(im, k * FX / 240, k * FY / 240, pal, 0, ax, ay))
        self.smoke = len(self.table)            # a cloud that thins out, as a pattern of light pixels
        sm = np.frombuffer(p.raw, np.uint8, 32 * 24 * 4, p.off['SMOKE_BASE_PTR']).reshape(4, 24, 32)
        for f in range(4):
            for wd in SMOKE:
                im = np.asarray(Image.fromarray(((sm[f] != 0) * 255).astype(np.uint8)).resize((wd, wd * 11 // 13), Image.BOX)) > 100
                y, x = np.mgrid[:im.shape[0], :wd]; m = im & ((x + y) % 2 == 0 if f < 3 else (x % 2 == 0) & (y % 2 == 0))
                self.add(np.where(m, np.where((x * 7 + y * 3) % 5 < 2, 4, 5), 0), wd // 2, im.shape[0])
        y, x = np.mgrid[:11, :84]; self.shadow = len(self.table); self.add(np.where(((x - 41.5) / 42) ** 2 + ((y - 5) / 5.5) ** 2 < 1, np.where((x + y) & 1, 13, 0), 0), 42, 7)
        self.roll = len(self.table)
        for f in range(2, 16, 2):               # your car going over, in eighths of a turn; the first is the normal picture
            im, ax, ay = picture(p, p.num['ROLL_FRAME'] + f); self.add(*fit(im, .8, 1, pal, 0, ax, ay))
        print('with cones, smoke and the roll: %d KB' % (len(self.data) // 1024))

    def header(self):
        q = levels(); size = [min(range(len(q)), key=lambda k: abs(np.log(q[k] * z / 137))) for z in range(8, 2400, 16)]; bk = lambda v: '{' + ','.join(map(str, v)) + '}'
        return (f'#define SIZES {len(q)}\n#define LIVERIES {len(LIVERIES)}\n#define CONE_PIC {self.cone}\n#define SMOKE_PIC {self.smoke}\n#define ROLL_PIC {self.roll}\n#define SHADOW_PIC {self.shadow}\n'
                f'static const unsigned char SIZE_OF[] = {bk(size)};\nstatic const struct {{ unsigned long at; unsigned char w, h; short ax, ay; }} PICS[] = {bk([bk(t) for t in self.table])};\n')


if __name__ == '__main__':                      # python tools/shelf.py: a look at the first sizes
    pal = np.load(Path(__file__).parent.parent / 'build/pal.npy'); rows = []
    for l in range(8):
        for k in (1, 4, 7):
            r = [np.pad(car_job((pal, l, v))[k][0], ((0, 0), (0, 6))) for v in (0, 2, 4, 6, 8)]; h = max(x.shape[0] for x in r); rows.append(np.hstack([np.pad(x, ((h - x.shape[0], 0), (0, 0))) for x in r]))
    w = max(x.shape[1] for x in rows); a = np.vstack([np.pad(x, ((0, 3), (0, w - x.shape[1]))) for x in rows]); im = np.where(a[..., None] > 0, pal[a], 120).astype(np.uint8)
    Image.fromarray(im).resize((im.shape[1] * 2, im.shape[0] * 8 // 5), 0).save(Path(__file__).parent.parent / 'build/shelf.png')
