"""What the chip draws at each of the 128 places: surfaces and pictures, far ones first, without what is hidden or too small."""
import struct, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
sys.path.insert(0, str(Path(__file__).parent))
from scene import *; from scenery import FAR, ZNEAR, STEP, LEVELS, PAD

MIN_SURFACE, MIN_PICTURE, PARTS, BUSY = 20, 150, 4, 210  # visible pixels; how often it may change between surfaces and pictures
_S = {}


def start(p, fp, polys, items, masks): _S.update(p=p, fp=fp, polys=polys, items=items, masks=masks)


def outline(V, C, M):
    c = (V - C) @ M.T
    if c[:, 2].max() < NEAR: return None
    o = clip_near(c)
    if len(o) < 3: return None
    x, y = W / 2 + o[:, 0] * FX / o[:, 2], HOR - o[:, 1] * FY / o[:, 2]; side = (x * np.roll(y, -1) - np.roll(x, -1) * y).sum(); x, y = np.clip(x, -300, W + 300), np.clip(y, -300, H + 100)
    return None if x.max() < 0 or x.min() > W or y.max() < 0 or y.min() > H else (x, y, 1 if side > 0 else -1)


def level(z, k): return int(np.clip(round(np.log(max(z, 1) / ZNEAR) / np.log(STEP)), 0, LEVELS - 1)) - k


def place(n):
    """-> list of (part, kind, ...): ('s', corners, colour, group) and ('p', foot, picture, steps), in painting order; used sizes."""
    p, fp, polys, items, masks = (_S[k] for k in ('p', 'fp', 'polys', 'items', 'masks')); C, M = cam(p, n)
    old = [(C, M)] + [cam(p, n + (f < 0) * -1, f + (f < 0), lat) for f in (-.45, .45) for lat in (-100., 20.)]; cams = old + [cam(p, n + (f < 0) * -1, f + (f < 0), lat) for f in (-.5, .5) for lat in (-170., 90.)]
    L = []; near = set(p.pvs[n]); depth = lambda V: (V - C) @ M[2]
    def surface(V, rgb, g, z, pc, least, seen, whole=None):
        o = [outline(V, *c) for c in cams]; turn = next((q[2] for q in o if q), 0); big = 0
        if not turn: return
        for q in o[:5] if seen else o:
            if q: big = max(big, min(abs((q[0] * np.roll(q[1], -1) - np.roll(q[0], -1) * q[1]).sum()) / 2, np.ptp(q[0]) * np.ptp(q[1])))
        if big >= least: L.append(dict(kind='s', V=V if turn > 0 else V[::-1], col=rgb, g=g, z=z, pc=pc, o=o, must=seen, whole=whole))
    for k, q in enumerate(p.polys):
        V = p.verts[list(q['v'][:q['n']])]; z = depth(V).mean(); layer = q['layer']
        if k in near:
            z -= 48 if layer == 3 else 0
            for pc, (v, rgb, g) in enumerate(fp[k]): surface(v, rgb, g, z, pc, 1.2 if g else 2.5, True, k)
        elif 600 < z < FAR * 1.3 and layer != 4: v, rgb, g = fp[k][0]; surface(v, rgb, g, z, 0, 5, False)      # the course further on, without its paint
    for V, col, lo, hi, least in polys:
        z = depth(V)
        if z.max() > NEAR and z.min() < 7600 and lo <= z.mean() < hi: surface(V.astype(float), col, 0, z.mean() + (60 if isinstance(col, str) else 0), 0, 4, False); L and L[-1]['V'] is not None and L[-1].setdefault('least', least)
    for foot, a, k in items:
        z = depth(foot)
        if not 100 < z < 7600: continue
        o = []
        for c, m in cams:
            x, y, zz = m @ (foot - c)
            if zz < ZNEAR: o.append(None); continue
            pic = masks[a][min(LEVELS - 1, max(0, level(zz, k)))]; sx, sy = W / 2 + x * FX / zz - pic[1], HOR - y * FY / zz - pic[2]; w, h = pic[0].size
            o.append(None if sx > W or sx + w < 0 or sy > H or sy + h < 0 else (np.array([sx, sx + w]), np.array([sy, sy + h]), pic[0]))
        if any(o): L.append(dict(kind='p', V=foot, a=a, k=k, g=0, z=z, pc=0, o=o, must=False))
    L.sort(key=lambda t: (-t['g'], -t['z'], t['pc']))
    # ---- paint numbers instead of colours and count what is left of each
    def paint(L, ci):
        im = Image.new('I', (W, H)); d = ImageDraw.Draw(im)
        for i, t in enumerate(L):
            q = t['o'][ci]
            if not q: continue
            if t['kind'] == 's': d.polygon(list(zip(q[0].tolist(), q[1].tolist())), fill=i + 1)
            else: im.paste(i + 1, (int(q[0][0]), int(q[1][0])), q[2])
        return np.asarray(im)
    seen = np.max([np.bincount(paint(L, ci).ravel(), minlength=len(L) + 1) for ci in range(len(cams))], 0); ids = [paint(L, ci) for ci in range(len(cams))]; full = [q > 0 for q in ids]; cliff = np.array([False] + [t['kind'] == 's' and ('least' not in t or isinstance(t['col'], str) and t['col'].startswith('rock')) for t in L]); rock = [cliff[q] for q in ids]; total = {}
    for i, t in enumerate(L):
        if t.get('whole') is not None: total[t['whole']] = total.get(t['whole'], 0) + seen[i + 1]
    for i, t in enumerate(L):                               # what lies under lettering and stripes counts together with them
        if t.get('whole') is not None and not t['pc']: seen[i + 1] = total[t['whole']]
    least = lambda t, k: (2 if t['g'] > 1 else 6 if not t['pc'] else 6 * k) if t['must'] else (MIN_PICTURE if t['kind'] == 'p' else t.get('least', MIN_SURFACE)) * k
    for k in (1, 1.5, 2.2, 3):                              # stricter where there is too much to draw
        keep = [t for i, t in enumerate(L) if (seen[i + 1] > 2 and total[t['whole']] >= (400 * k if p.polys[t['whole']]['type'] == 3 else 12) if t['must'] and t['pc'] and not t['g'] else seen[i + 1] >= least(t, k))]     # lettering and fences: all of it or none
        if sum(1 if t['kind'] == 's' else 2 for t in keep) <= BUSY: break
    L = keep
    for ci, (c, m) in enumerate(cams):                      # where only small things were left out: plain rock far behind
        sea = max(0, int(HOR + FY * m[2][1]) + 2); hole = rock[ci] & (paint(L, ci) == 0); hole[sea:] = False; back = []      # above the horizon
        for x in range(0, W, 16):
            part = hole[:, x:x + 16]; ys = np.where(part.any(1))[0]
            if part.sum() < (8 if ci == 0 else 14): continue
            if back and back[-1][1] == x and abs(back[-1][2] - ys[0]) < 12: back[-1][1:] = [x + 16, min(back[-1][2], ys[0]), max(back[-1][3], ys[-1] + 2)]
            else: back.append([x, x + 16, ys[0], ys[-1] + 2])
        for x0, x1, y0, y1 in back:
            at = lambda x, y: c + (FAR - 120) * (m[2] + m[0] * (x - W / 2) / FX - m[1] * (y - HOR) / FY); V = np.array([at(x0, y0), at(x1, y0), at(x1, y1), at(x0, y1)])
            q = dict(kind='s', V=V, col='rock1.0', g=0, z=9e4, pc=0, o=[outline(V, *e) for e in cams], must=False)
            if ci and max(int(((paint([q] + L, k) == 1) & ~full[k])[:HOR - 8].sum()) for k in range(len(cams))) > 12: continue      # it would stand out against the sky
            L.insert(0, q)
    low = max(int(np.where((paint(L, ci) == 0)[:HOR + 8].any(1))[0].max(initial=0)) for ci in range(len(cams)))      # the lowest row where the sky shows
    sea = max(HOR + FY * m[2][1] for c, m in cams); rows = int(min(68, low + 6, max(50, sea + 5)))      # below the horizon the sky picture is as green as the ground
    # ---- parts: surfaces 0, pictures 0, surfaces 1, ... A thing waits for an earlier part only if it covers something there.
    box = np.array([[(q[0].min() - 4, q[1].min() - 4, q[0].max() + 4, q[1].max() + 4) if q else (9e9, 9e9, -9e9, -9e9) for q in t['o']] for t in L]).reshape(len(L), len(cams), 4); part = np.zeros(len(L), int); pics = np.array([t['kind'] == 'p' for t in L], bool)
    for i, t in enumerate(L):
        hit = ((box[:i, :, 0] < box[i, :, 2]) & (box[:i, :, 2] > box[i, :, 0]) & (box[:i, :, 1] < box[i, :, 3]) & (box[:i, :, 3] > box[i, :, 1])).any(1)
        if hit.any(): part[i] = min(PARTS - 1, (part[:i][hit] + (pics[:i][hit] & (not pics[i]))).max())
    out, used = [], set()
    for i in np.lexsort((np.arange(len(L)), pics, part)):
        t = L[i]; V = np.asarray(t['V'], float).reshape(-1, 3); z = depth(V); V = C + (V - C) * np.minimum(1, FAR / np.maximum(z, 1))[:, None]      # what is too far away moves nearer, along the line of sight
        if t['kind'] == 'p': zz = [(m @ (V[0] - c))[2] for c, m in cams]; used |= {(t['a'], level(q, t['k'])) for q in zz}; out.append((int(part[i]), 'p', V[0], t['a'], t['k']))
        else: out.append((int(part[i]), 's', V, t['col'], t['g']))
    return out, used, rows


def encode(lists, colour, asphalt):
    """The lists as the chip reads them: corners used, then parts: surfaces, number of pictures, where the next part starts, pictures."""
    allv, cols, data, off, stat = {}, {}, bytearray(), [], []; from_ = lambda P, k: [t for t in P if t[1] == k]; whole = lambda v: tuple(int(round(x)) for x in v)
    cols[colour(None, 0)] = 0
    for L in lists:
        vs, parts = {}, []; ix = lambda v: vs.setdefault(whole(v), len(vs))
        for k in range(max(t[0] for t in L) + 1):
            P = [t for t in L if t[0] == k]; body, pics = [], []
            for _, _, V, col, g in from_(P, 's'):
                V = list(V) + [V[-1]] * (4 - len(V)); a, b, c, d = map(ix, V); q = cols.setdefault(colour(asphalt if g == 2 else col, g), len(cols)); assert q < 64, 'too many colours'
                body += [a << 6 | d >> 4, b << 6 | (d & 15) << 2, c << 6 | q]
            for _, _, V, a, s in from_(P, 'p'): pics += [ix(V) * 8 + 0x7000, 0xA200 + 6 * ((LEVELS + 2 * PAD) * a + PAD - s)]
            parts.append((body, pics))
        assert len(vs) < 1024, len(vs); w = [len(vs)]; head = [3 * allv.setdefault(v, len(allv)) for v in vs]; nsurf = npic = 0
        for i, (body, pics) in enumerate(parts):
            w.append(len(body) // 3); w += head if i == 0 else []; w += body; nsurf += len(body) // 3; npic += len(pics) // 2
            if i < len(parts) - 1 or pics: w += [len(pics) // 2, len(w) + 2 + len(pics)] + pics
        if parts[-1][1]: w += [0]                           # one more part without surfaces
        w += [0]; d = struct.pack(f'>{len(w)}H', *w)
        off.append(len(data)); data += d; stat.append((len(vs), nsurf, npic, len(parts)))
    st = np.array(stat); print('most corners', np.sort(st[:, 0])[-12:]); print('per place (mean, most): corners %d %d, surfaces %d %d, pictures %d %d, parts %.1f %d' % sum(((st[:, k].mean(), st[:, k].max()) for k in range(4)), ()))
    return bytes(data), off, b''.join(struct.pack('>3h', *v) for v in allv), list(cols)
