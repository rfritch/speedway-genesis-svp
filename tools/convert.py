"""32X assets -> SVP cartridge data: 16-colour backdrops, flat polygons per place, car sprites, driving data."""
import hashlib, pickle, re, struct, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from assets32x import *; from scene import *; from pack import pack_picture; from shelf import Shelf; from PIL import Image
OUT = Path(__file__).resolve().parent.parent / 'build'
BGROWS, BGPX = 68, 296
ASPHALT, GROUND = np.array([109., 109, 109]), 95
mdword = lambda c: (lambda v: (v[2] << 9) | (v[1] << 5) | (v[0] << 1))([int(round(x / 255 * 7)) for x in c])


def backdrop(im):
    im = np.pad(im[CROP:CROP + BGROWS].astype(np.uint8), ((0, 0), (0, 4), (0, 0)), 'edge')       # 372 -> 297.6
    return np.asarray(Image.fromarray(im).resize((298, BGROWS), Image.LANCZOS))[:, :BGPX].astype(float)


def bg_job(a): return pack_picture((a[0], a[1], 34))


def pair(rgb, pal, solid=False):
    """Best single colour or checkerboard of two for a flat polygon. Colour 0 means 'see-through' to the chip."""
    P = pal * SC; c = np.asarray(rgb, float) * SC; best = (1e18, 0)
    for i in range(1, 16):
        for j in range(1, i + 1):
            if solid and i != j: continue
            d = ((P[i] + P[j]) / 2 - c); e = (d @ d) + ((P[i] - P[j]) ** 2).sum() * .035
            if e < best[0]: best = (e, i << 4 | j)
    return best[1]


def tiles(im):
    h, w = im.shape; o = bytearray()
    for tx in range(0, w, 8):               # sprite order: down first
        for ty in range(0, h, 8):
            t = im[ty:ty + 8, tx:tx + 8]; o += ((t[:, 0::2] << 4) | t[:, 1::2]).astype(np.uint8).tobytes()
    return bytes(o)


def main():
    p = load(); fp = flat_polys(p); OUT.mkdir(exist_ok=True)
    bgs = [backdrop(np.asarray(p.back[n])) for n in range(128)]
    # ---- palette: fixed greys, whites and grass, the rest from the scenery itself
    fixed = [(0, 0, 0), (36, 109, 255), tuple(ASPHALT), (146, 146, 146), (182, 182, 182), (255, 255, 255), (36, 109, 36)]
    fixed = [md(np.array(f, float)) for f in fixed]
    pal = md(kmeans(np.concatenate([b[::2, ::2].reshape(-1, 3) for b in bgs[::2]]), 16, fixed)); print('palette', pal.astype(int).tolist())
    shelf = Shelf()
    here = Path(__file__).parent; key = hashlib.sha1(pal.tobytes() + b''.join(b.tobytes() for b in bgs) + b''.join((here / f).read_bytes() for f in ('pack.py', 'shelf.py', 'scene.py'))).hexdigest(); keep = OUT / 'packed.pkl'
    old = pickle.loads(keep.read_bytes()) if keep.exists() else (None,)            # half a minute of work, only when something changed
    if old[0] == key: _, packed, shelf = old
    else:
        with ProcessPoolExecutor(8) as ex: packed = list(ex.map(bg_job, [(b, pal) for b in bgs], chunksize=4)); shelf.fill(pal, ex)
        keep.write_bytes(pickle.dumps((key, packed, shelf)))
    swap = lambda b: np.frombuffer(b, np.uint8).reshape(-1, 2)[:, ::-1].tobytes()         # the chip takes the low byte of a word first
    bgbin = b''.join(cb.astype('>u2').tobytes() + swap(ix.tobytes()) for cb, ix in packed)
    # ---- polygons per place, in painting order, clockwise on screen, without what is too small to see
    allv = {}; cols = {pair(p.pal[GROUND], pal): 0}; cache = {}; colour = lambda rgb, g: cache.setdefault((tuple(np.round(rgb).astype(int)), g == 1), pair(rgb, pal, g == 1))
    nodebin, nodeoff, stat = bytearray(), [], []
    for n in range(128):
        C, M = cam(p, n); cams = [(C, M)] + [cam(p, n + (f < 0) * -1, f + (f < 0), lat) for f in (-.45, .45) for lat in (-100., 20.)]
        L = []
        for k in p.pvs[n]:
            q = p.polys[k]; z = ((p.verts[list(q['v'][:q['n']])] - C) @ M[2]).mean() - (48 if q['layer'] == 3 else 0)
            for pc, (V, rgb, g) in enumerate(fp[k]):
                big, turn = 0, 0
                for c_, m_ in cams:
                    c = (V - c_) @ m_.T
                    if c[:, 2].max() < NEAR: continue
                    o = clip_near(c)
                    if len(o) < 3: continue
                    sx = W / 2 + o[:, 0] * FX / o[:, 2]; sy = HOR - o[:, 1] * FY / o[:, 2]; side = (sx * np.roll(sy, -1) - np.roll(sx, -1) * sy).sum(); sx = np.clip(sx, -300, W + 300); sy = np.clip(sy, -100, H + 100)
                    if sx.max() < 0 or sx.min() > W or sy.max() < 0 or sy.min() > H: continue
                    ar = (sx * np.roll(sy, -1) - np.roll(sx, -1) * sy).sum() / 2; big = max(big, min(abs(ar), np.ptp(sx) * np.ptp(sy)))
                    if not turn or c_ is C: turn = 1 if side > 0 else -1
                if big < (1.2 if g else 2.5): continue
                L.append((g, z, pc, V if turn > 0 else V[::-1], colour(ASPHALT if g == 2 else rgb, g)))
        L.sort(key=lambda t: (-t[0], -t[1], t[2]))
        vs, body = {}, bytearray()
        for g, z, pc, V, col in L:
            V = [tuple(int(round(x)) for x in v) for v in V]; V += V[-1:] * (4 - len(V))
            a, b_, c, d = (vs.setdefault(v, len(vs)) for v in V); k = cols.setdefault(col, len(cols)); assert max(a, b_, c, d) < 1024 and k < 64
            body += struct.pack('>3H', a << 6 | d >> 4, b_ << 6 | (d & 15) << 2, c << 6 | k)
        nodeoff.append(len(nodebin)); stat.append((len(vs), len(L)))
        nodebin += struct.pack('>2H', len(vs), len(L)) + b''.join(struct.pack('>H', 3 * allv.setdefault(v, len(allv))) for v in vs) + body
    corners = b''.join(struct.pack('>3h', *v) for v in allv); assert len(corners) <= 0x20000, len(corners)
    st = np.array(stat); print('per place: corners mean %d max %d, polygons mean %d max %d' % (st[:, 0].mean(), st[:, 0].max(), st[:, 1].mean(), st[:, 1].max()))
    # ---- your car: seven views as sprites of 88 x 88
    fr, dx = [], []
    for i in range(2, 9):
        im = p.carpix(i); _, w, h, ax, ay = p.cars[i][:5]; rgba = np.dstack([p.pal[im], (im != 0) * 255.]).astype(np.uint8)
        sh = np.zeros((92, 240, 4), np.uint8); ox = 120 - ax; sh[92 - h - 4:92 - 4, ox:ox + w] = rgba
        nw = 192; al = sh[..., 3:] / 255.; big = lambda x: np.stack([np.asarray(Image.fromarray(x[..., c].astype(np.float32)).resize((nw, 92), Image.HAMMING)) for c in range(x.shape[2])], 2)
        am = big(al); s = np.dstack([np.clip(big(sh[..., :3] * al) / np.maximum(am, .01), 0, 255), am * 255])[4:]
        xs = np.where((s[..., 3] > 128).any(0))[0]; x0 = (xs[0] + xs[-1] + 1) // 2 - 44; dx.append(x0 - (nw // 2 - 44)); fr.append(s[:, x0:x0 + 88])
    px = np.concatenate([f[f[..., 3] > 128][:, :3] for f in fr]).astype(float); cpal = md(kmeans(px, 15, [(0, 0, 0), (72, 109, 145), (109, 145, 182)], .8)); print('car colours', cpal.astype(int).tolist()); cars = b''
    prev = []
    for f in fr:
        ix = np.where(f[..., 3] > 128, (((f[..., None, :3] - cpal) * SC) ** 2).sum(-1).argmin(-1) + 1, 0)
        ys, xs = np.where(ix); lo, hi = xs[ys > 70].min(), xs[ys > 70].max()
        for y in range(78, 88):             # shadow under the car, as a checkerboard
            for x in range(max(0, lo - 2 + (y - 78) // 3), min(88, hi + 3 - (y - 78) // 3)):
                if not ix[y, x] and (x + y) & 1: ix[y, x] = 1
        cars += b''.join(tiles(ix[ty:ty + th, tx:tx + tw]) for ty, th in ((0, 32), (32, 32), (64, 24)) for tx, tw in ((0, 32), (32, 32), (64, 24)))
        prev.append(np.vstack([np.zeros(3), cpal])[ix])
    Image.fromarray(np.hstack(prev).astype(np.uint8)).save(OUT / 'cars.png')
    # ---- lettering from the 32X game's own HUD font
    src = (X32 / 'sh_src/hud.c').read_text(); m = re.search(r'font5x7\[[^\]]*\]\[(\d+)\]\s*=\s*\{(.*?)\n\};', src, re.S); nb = int(m[1])
    vals = [int(v, 0) for v in re.findall(r'0x[0-9A-Fa-f]+|\b\d+\b', re.sub(r'/\*.*?\*/|//[^\n]*', '', m[2]))]; font = np.array(vals).reshape(-1, nb)
    (OUT / 'font.txt').write_text(re.search(r'static[^\n]*char_idx.*?\n\}', src, re.S)[0] + '\n' + str(font[:3]))
    fb = bytearray()
    for g in font:
        t = np.zeros((9, 9), int)
        for y in range(7):
            for x in range(5):
                if g[y] >> (4 - x) & 1: t[y, x + 1] = 1
        o = np.where(t, 1, np.where(np.roll(t, 1, 0) | np.roll(t, 1, 1) | np.roll(np.roll(t, 1, 0), 1, 1), 2, 0))[:8, :8]
        fb += ((o[:, 0::2] << 4) | o[:, 1::2]).astype(np.uint8).tobytes()
    # ---- big digits, a map of the track, the bars of the rev counter, a dot for the map, sparks
    di = re.search(r"c >= '0' && c <= '9'\)\s*return (\d*)", src); d0 = int(di[1] or 0) if di else 0
    extra = bytearray()
    for g in font[d0:d0 + 10]:
        t = np.zeros((18, 18), int)
        for y in range(7):
            for x in range(5):
                if g[y] >> (4 - x) & 1: t[y * 2 + 1:y * 2 + 3, x * 2 + 2:x * 2 + 5] = 1
        e = t.copy()
        for dy, dx_ in ((1, 0), (0, 1), (1, 1), (-1, 0), (0, -1)): e |= np.roll(np.roll(t, dy, 0), dx_, 1)
        extra += tiles(np.where(t, 1, np.where(e, 2, 0))[:16, :16])
    x, z = p.nodes[:, 0].astype(float), p.nodes[:, 2].astype(float); k = min(33 / np.ptp(x), 25 / np.ptp(z)); mx = (x - x.min()) * k; my = np.ptp(z) * k - (z - z.min()) * k
    mx += (40 - mx.max()) / 2; my += (32 - my.max()) / 2; m_ = np.zeros((32, 40), int)
    for i in range(128):
        for f in np.arange(0, 1, .1): m_[int(round(my[i] + (my[i - 127] - my[i]) * f)), int(round(mx[i] + (mx[i - 127] - mx[i]) * f))] = 1
    e = m_.copy()
    for dy, dx_ in ((1, 0), (0, 1), (-1, 0), (0, -1)): e |= np.roll(np.roll(m_, dy, 0), dx_, 1)
    extra += tiles(np.where(m_, 1, np.where(e, 2, 0)))
    bar = np.full((8, 8), 2); bar[1:7, 1:7] = 1; hollow = np.where(bar == 1, 6, 2); dot = np.zeros((8, 8), int); dot[:4, :4] = 2; dot[0:4:3, 0:4:3] = 0; dot[1:3, 1:3] = 1
    extra += tiles(bar) + tiles(hollow) + tiles(dot); sparks = b''
    for f in range(2):
        i = p.num['SPARK_FRAME'] + f; im = p.carpix(i); im = im[:16, 2:34]; im = np.pad(im, ((0, 16 - im.shape[0]), (0, 32 - im.shape[1]))); c = (((p.pal[im][:, :, None] - cpal[None, None]) * SC) ** 2).sum(-1).argmin(-1) + 1; sparks += tiles(np.where(im, c, 0))
    (OUT / 'extra.bin').write_bytes(bytes(extra) + sparks); dots = [(int(round(a)) - 1, int(round(b)) - 1) for a, b in zip(mx, my)]
    N = p.nodes.astype('>i2').tobytes()
    (OUT / 'backdrops.bin').write_bytes(bgbin); (OUT / 'nodes.bin').write_bytes(bytes(nodebin)); (OUT / 'corners.bin').write_bytes(corners); (OUT / 'shelf.bin').write_bytes(bytes(shelf.data)); (OUT / 'cars.bin').write_bytes(cars); (OUT / 'font.bin').write_bytes(bytes(fb)); (OUT / 'track.bin').write_bytes(N)
    np.save(OUT / 'pal.npy', pal); (OUT / 'colours.txt').write_text(' '.join(map(str, cols))); print(len(cols), 'colour pairs for the track')
    arr = lambda n, v: f'static const unsigned short {n}[] = {{' + ','.join(map(str, v)) + '};\n'
    hud = [0, 0x0EEE, 0x0000, 0x00EE, 0x000E, 0x00E0, 0x0666] + [0] * 9; hud2 = [0, 0x02CE, 0x0000, 0, 0, 0, 0x0666] + [0] * 9
    (OUT / 'assets.h').write_text(arr('PALETTE', [mdword(c) for c in pal] + hud + [0] + [mdword(c) for c in cpal] + hud2) + 'static const unsigned long NODE_OFF[] = {' + ','.join(map(str, nodeoff)) + '};\n'
        + 'static const signed char CAR_DX[] = {' + ','.join(map(str, dx)) + '};\n' + f'#define BG_BYTES {512 + BGROWS * BGPX // 4}\n' + shelf.header() + 'static const unsigned char MAP_DOT[128][2] = {' + ','.join('{%d,%d}' % d for d in dots) + '};\n' + f'#define CAR_VIEWS {len(fr)}\n#define CAR_BYTES {len(cars) // len(fr)}\n#define FONT_CHARS {len(font)}\n#define GROUND_COL 0\n')
    print('KB: backdrops %d, polygons %d, corners %d, your car %d, other pictures %d' % tuple(len(x) // 1024 for x in (bgbin, nodebin, corners, cars, shelf.data)))


if __name__ == '__main__': main()
