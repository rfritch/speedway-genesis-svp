"""32X assets -> SVP cartridge data: the sky, surfaces and pictures per place, car sprites, driving data."""
import hashlib, pickle, re, struct, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from assets32x import *; from scene import *; from pack import pack_picture; from shelf import Shelf; from PIL import Image
from scenery import *; from scenery_data import load_faces; import places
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
    import time; t0 = time.time(); tick = lambda s: print('  %5.1f s %s' % (time.time() - t0, s), flush=True)
    p = load(); fp = flat_polys(p); OUT.mkdir(exist_ok=True)
    bgs = [backdrop(np.asarray(p.back[n])) for n in range(128)]
    # ---- palette: fixed greys, whites and grass, the rest from the scenery itself
    fixed = [(0, 0, 0), (36, 109, 255), tuple(ASPHALT), (146, 146, 146), (182, 182, 182), (255, 255, 255), (36, 109, 36)]
    fixed = [md(np.array(f, float)) for f in fixed]
    pal = md(kmeans(np.concatenate([b[::2, ::2].reshape(-1, 3) for b in bgs[::2]]), 16, fixed)); print('palette', pal.astype(int).tolist())
    shelf = Shelf()
    here = Path(__file__).parent; key = hashlib.sha1(pal.tobytes() + b''.join(b.tobytes() for b in bgs) + b''.join((here / f).read_bytes() for f in ('shelf.py', 'scene.py'))).hexdigest(); keep = OUT / 'packed.pkl'
    old = pickle.loads(keep.read_bytes()) if keep.exists() else (None,)            # half a minute of work, only when something changed
    if old[0] == key: _, packed, shelf = old
    else:
        with ProcessPoolExecutor(8) as ex: shelf.fill(pal, ex)
        packed = None
        keep.write_bytes(pickle.dumps((key, packed, shelf)))
    swap = lambda b: np.frombuffer(b, np.uint8).reshape(-1, 2)[:, ::-1].tobytes()         # the chip takes the low byte of a word first
    tick('cars and palette')
    # ---- the sky, all the way round and a screen more
    world = load_faces(); yaw = np.arctan2(p.nodes[:, 3], p.nodes[:, 5]) % (2 * np.pi) * FX; sk = sky(world, yaw[70]); kept = OUT / 'sky.pkl'; tag = hashlib.sha1(sk.tobytes() + pal.tobytes()).hexdigest(); old = pickle.loads(kept.read_bytes()) if kept.exists() else (None,)
    cb, ix = old[1] if old[0] == tag else pack_picture((np.hstack([sk, sk[:, :296]]), pal, 34)); kept.write_bytes(pickle.dumps((tag, (cb, ix)))); skybin = cb.astype('>u2').tobytes() + swap(ix.tobytes())
    yaw = np.round(yaw * PANO / (2 * np.pi * FX) * 16).astype(int)
    tick('sky')
    # ---- what is drawn at each place, in painting order
    (OUT / 'tex.bin').write_bytes(textures(world, pal)); scn = Scenery(world, p); special = scn.patterns(pal); cache = {}
    def colour(rgb, g):
        if rgb is None: return pair(p.pal[GROUND], pal)
        if isinstance(rgb, str): return special[rgb]
        rgb = np.clip(rgb, 0, 255); k = (tuple(np.round(rgb / 6).astype(int)), g == 1)
        if k not in cache:
            grey = np.ptp(rgb) < .16 * rgb.max(); use = pal.copy()
            if grey: use[np.ptp(pal, 1) > 0] = 9e3; rgb = np.full(3, rgb @ LUM)      # no green or blue specks in concrete
            cache[k] = pair(rgb, use, g == 1)
        return cache[k]
    with ProcessPoolExecutor(8) as ex: art = list(ex.map(art_job, [(a, pal) for a in scn.art]))
    masks = [[(Image.fromarray(((i > 0) * 255).astype(np.uint8)), x, y) for i, x, y in a] for a in art]
    tick('pictures')
    import copy; q = copy.copy(p); del q.carpix, q.back      # what the helpers need
    with ProcessPoolExecutor(8, initializer=places.start, initargs=(q, fp, scn.polys, scn.items, masks)) as ex: res = list(ex.map(places.place, range(128), chunksize=4))
    tick('places')
    nodebin, nodeoff, corners, cols = places.encode([r[0] for r in res], colour, ASPHALT); assert len(corners) <= 0x20000, len(corners)
    # ---- the scenery pictures in the sizes that occur, after the cars; a table finds them
    big = lambda a, l: l // 2 * 2 if a in (2, 4) else l          # tower and cliff figure: coarser steps, they are huge
    used = {(a, big(a, min(LEVELS - 1, max(0, l + e)))) for _, u, *_ in res for a, l in u for e in (-1, 0, 1)}; first = len(shelf.table); size0 = len(shelf.data); at = {}
    for a, l in sorted(used): at[a, l] = len(shelf.table); shelf.add(*art[a][l])
    never = [a for a in range(len(art)) if not any(k[0] == a for k in at)]; print('pictures never seen:', never); at.update({(a, 0): next(iter(at.values())) for a in never})
    pictab = [shelf.table[at[min((k for k in at if k[0] == a), key=lambda k: abs(k[1] - (l - PAD)))]] for a in range(len(art)) for l in range(LEVELS + 2 * PAD)]; del shelf.table[first:]
    levels = [6 * min(LEVELS - 1, max(0, round(math.log(max(1, z * 8 + 4) / ZNEAR) / math.log(STEP)))) for z in range(512)]
    (OUT / 'pictab.txt').write_text(repr((levels, pictab))); print('scenery pictures: %d KB' % ((len(shelf.data) - size0) // 1024), {a: sum(-(-art[a][l][0].shape[1] // 4) * 2 * art[a][l][0].shape[0] for b, l in used if b == a) // 1024 for a in range(len(art))})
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
    (OUT / 'sky.bin').write_bytes(skybin); (OUT / 'nodes.bin').write_bytes(nodebin); (OUT / 'corners.bin').write_bytes(corners); (OUT / 'shelf.bin').write_bytes(bytes(shelf.data)); (OUT / 'cars.bin').write_bytes(cars); (OUT / 'font.bin').write_bytes(bytes(fb)); (OUT / 'track.bin').write_bytes(N)
    np.save(OUT / 'pal.npy', pal); (OUT / 'colours.txt').write_text(' '.join(map(str, cols))); print(len(cols), 'colour pairs for the track')
    arr = lambda n, v: f'static const unsigned short {n}[] = {{' + ','.join(map(str, v)) + '};\n'
    hud = [0, 0x0EEE, 0x0000, 0x00EE, 0x000E, 0x00E0, 0x0666] + [0] * 9; hud2 = [0, 0x02CE, 0x0000, 0, 0, 0, 0x0666] + [0] * 9
    (OUT / 'assets.h').write_text(arr('PALETTE', [mdword(c) for c in pal] + hud + [0] + [mdword(c) for c in cpal] + hud2) + 'static const unsigned long NODE_OFF[] = {' + ','.join(map(str, nodeoff)) + '};\n'
        + 'static const signed char CAR_DX[] = {' + ','.join(map(str, dx)) + '};\n' + f'static const unsigned char SKY_SEEN[128] = {{' + ','.join(str(r[2]) for r in res) + '};\n' + f'#define SKY_W {PANO}\n#define SKY_ROWS {PROWS}\n#define SKY_HOR {PHOR}\nstatic const short SKY_YAW[] = {{' + ','.join(map(str, yaw)) + '};\n' + shelf.header() + 'static const unsigned char MAP_DOT[128][2] = {' + ','.join('{%d,%d}' % d for d in dots) + '};\n' + f'#define CAR_VIEWS {len(fr)}\n#define CAR_BYTES {len(cars) // len(fr)}\n#define FONT_CHARS {len(font)}\n#define GROUND_COL 0\n')
    print('KB: sky %d, polygons %d, corners %d, your car %d, other pictures %d' % tuple(len(x) // 1024 for x in (skybin, nodebin, corners, cars, shelf.data)))


if __name__ == '__main__': main()
