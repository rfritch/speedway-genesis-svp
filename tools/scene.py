"""Turns the textured 32X track into flat polygons, and the camera maths shared by converter and tests."""
import math
import numpy as np

# Screen row 0 = row 32 of the 32X picture. Pixels are 5/4 as wide as on the 32X (256 across instead of 320).
W, H, HOR, FX, FY, CROP = 256, 176, 60, 192.0, 240.0, 32
NEAR = 34
LUM = np.array([.3, .59, .11])


def cam(p, node, frac=0.0, lat=-40.0, eye=38.0):
    a, b = p.nodes[node % 128].astype(float), p.nodes[(node + 1) % 128].astype(float)
    m = a * (1 - frac) + b * frac
    o = m[0:3] + (a[3:6] - b[3:6]) / 16384 * frac * (1 - frac) * 97
    f, r, u = m[3:6] / 16384, m[6:9] / 16384, m[9:12] / 16384
    hl = math.hypot(f[0], f[2]); lr = np.array([f[2] / hl, 0, -f[0] / hl]); lu = np.cross(f, lr)
    cr = (lr * 11 + r * 5) / 16; cu = (lu * 11 + u * 5) / 16; s, c = 629 / 16384, 16372 / 16384
    return o + r * lat + u * eye, np.array([cr, cu * c + f * s, f * c - cu * s])


def _rects(mask):
    """Rows x columns mask -> list of (u0, v0, u1, v1) rectangles."""
    out = []; h, w = mask.shape; cols = mask.mean(0); u = 0
    while u < w:
        if cols[u] <= .12: u += 1; continue
        e = u
        while e < w and cols[e] > .12: e += 1
        rows = mask[:, u:e].mean(1) > .45
        if rows.mean() > .85: out.append((u, 0, e, h))
        else:
            v = 0
            while v < h:
                if not rows[v]: v += 1; continue
                k = v
                while k < h and rows[k]: k += 1
                if k - v >= 3: out.append((u, v, e, k))
                v = k
        u = e
    return out


def _bil(U, T, V, u, v):
    """Position on a polygon for a texture coordinate."""
    if len(U) == 3:
        M = np.stack([U, T, np.ones(3)], 1); return np.linalg.lstsq(M, V, rcond=None)[0].T @ np.array([u, v, 1.0])
    a = b = .5; P = np.stack([U, T], 1)
    for _ in range(6):
        w = np.array([(1 - a) * (1 - b), a * (1 - b), a * b, (1 - a) * b]); e = w @ P - (u, v)
        J = np.stack([(1 - b) * (P[1] - P[0]) + b * (P[2] - P[3]), (1 - a) * (P[3] - P[0]) + a * (P[2] - P[1])], 1)
        d = np.linalg.lstsq(J, e, rcond=None)[0]; a -= d[0]; b -= d[1]
    return np.array([(1 - a) * (1 - b), a * (1 - b), a * b, (1 - a) * b]) @ V


def _quad(U, T, V, a, b, c, d):
    return np.array([_bil(U, T, V, a, b), _bil(U, T, V, c, b), _bil(U, T, V, c, d), _bil(U, T, V, a, d)])


def _cells(out, U, T, V, r, rgb, g, tw):
    """Put a texture rectangle (repeating) on the polygon, cut to the polygon's own texture range."""
    u0, u1, v0, v1 = U.min(), U.max(), T.min(), T.max(); a, b, c, d = r
    full = (b, d) == (0, 64)
    for ku in range(int(u0 // tw), int(math.ceil(u1 / tw))):
        ua, ub = max(u0, a + ku * tw), min(u1, c + ku * tw)
        if ub - ua < .5: continue
        for kv in ([0] if full else range(int(v0 // 64), int(math.ceil(v1 / 64)))):
            va, vb = (v0, v1) if full else (max(v0, b + kv * 64), min(v1, d + kv * 64))
            if vb - va >= 1: out.append((_quad(U, T, V, ua, va, ub, vb), rgb, g))


def flat_polys(p):
    """Every 32X polygon -> list of (points, rgb, group). Group: 3 grass, 2 road, 1 paint, 0 everything else."""
    res = []; lines, tl = {}, {}
    for m in (0, 1, 2):
        l = p.pal[p.wide[m]] @ LUM; lines[m] = _rects(l > np.median(l) + 38)
    for m in (0, 1, 3):
        l = p.pal[p.tex[m]] @ LUM; tl[m] = _rects(l > np.median(l) + 45)
    for q in p.polys:
        n = q['n']; V = p.verts[list(q['v'][:n])].astype(float); g = {0: 3, 1: 2, 4: 1}.get(q['layer'], 0)
        t = p.wide[q['mat']] if q['type'] == 3 else (p.tex[q['mat']] if q['type'] in (1, 2) else None)
        su = 2.0 if q['type'] == 3 else 1.0
        U = np.array(q['u'][:n], float) * su; T = np.array(q['tv'][:n], float)
        if t is None: res.append([(V, p.pal[q['flat']], g)]); continue
        mine = []; opaque = t != 0
        avg = lambda mask: p.pal[t[mask]].mean(0) if mask.any() else p.pal[q['flat']]
        if q['type'] == 2 and opaque.mean() < .75:      # see-through: a few bars
            if opaque.mean(0).std() > opaque.mean(1).std(): rc = _rects(opaque)
            else: rc = [(b, a, d, c) for a, b, c, d in _rects(opaque.T)]
            for r in rc[:4]: _cells(mine, U, T, V, r, avg(opaque), g, 64)
        elif q['type'] == 3 and q['mat'] < 3 or q['type'] == 1 and q['mat'] in (0, 1, 3):
            ls = lines[q['mat']] if q['type'] == 3 else tl[q['mat']]
            mk = np.zeros(t.shape, bool)
            for a, b, c, d in ls: mk[b:d, a:c] = True
            mine.append((V, avg(~mk), g))
            for r in ls: _cells(mine, U, T, V, r, avg(mk), 1, t.shape[1])
        elif q['type'] == 3 and q['mat'] == 3:          # start line: 2 x 14 squares
            P = lambda a, b: (V[0] * (1 - a) + V[1] * a) * (1 - b) + (V[3] * (1 - a) + V[2] * a) * b
            mine.append((V, np.array([36., 36, 36]), 1))
            for a in range(14):
                b = a & 1; mine.append((np.array([P(a / 14, b / 2), P((a + 1) / 14, b / 2), P((a + 1) / 14, (b + 1) / 2), P(a / 14, (b + 1) / 2)]), np.array([255., 255, 255]), 1))
        elif q['type'] == 3 and n == 4:                 # banner: coloured blocks
            u0, u1, v0, v1 = U.min(), U.max(), T.min(), T.max(); nu, nv = (8, 3) if q['mat'] > 3 else (8, 4)
            top = np.bincount(t[opaque].ravel(), minlength=256); main = p.pal[(top * (.25 + np.minimum(np.ptp(p.pal, 1) / 255, .55)) * (p.pal.max(1) > 90)).argmax()]; mine.append((V, main, g))
            for a in range(nu):
                for b in range(nv):
                    ua, ub = u0 + (u1 - u0) * a / nu, u0 + (u1 - u0) * (a + 1) / nu
                    va, vb = v0 + (v1 - v0) * b / nv, v0 + (v1 - v0) * (b + 1) / nv
                    uu = np.arange(int(ua), max(int(ua) + 1, int(ub))) % 256; vv = np.arange(int(va), max(int(va) + 1, int(vb))) % 64
                    mine.append((_quad(U, T, V, ua, va, ub, vb), p.pal[np.bincount(t[np.ix_(vv, uu)].ravel(), minlength=256).argmax()], g))
        else: mine.append((V, avg(opaque), g))
        res.append(mine)
    return close_gaps(res)


def close_gaps(res):
    """Where a neighbour's corner lies halfway along an edge of a ground piece, split the piece there: no hairline gaps."""
    base = [(k, i) for k, m in enumerate(res) for i, (V, c, g) in enumerate(m) if g in (2, 3)]
    pts = np.array(sorted({tuple(v) for k, i in base for v in res[k][i][0]}))
    for k, i in reversed(base):
        V, c, g = res[k][i]; ring = []
        for a, b in zip(V, np.roll(V, -1, 0)):
            ring.append(a); d = b - a; L = d @ d
            if L == 0: ring.pop(); continue
            t = (pts - a) @ d / L; off = np.sqrt(((pts - a - t[:, None] * d) ** 2).sum(1)); on = (t > .001) & (t < .999) & (off < 3)
            ring += list(pts[on][np.argsort(t[on])])
        if len(ring) <= 4: continue
        n = len(ring); R = np.array(ring); area = lambda a, b, c: np.linalg.norm(np.cross(b - a, c - a)); best = None
        for s0 in range(n):
            q = np.roll(R, -s0, 0); bad = min(area(q[0], q[j], q[j + 1]) for j in range(1, n - 1))
            if best is None or bad > best[0]: best = (bad, q)
        q = best[1]; res[k][i:i + 1] = [(np.array([q[0], q[j], q[j + 1]]), c, g) for j in range(1, n - 1)]
    return res


def clip_near(c):
    o = []
    for a, b in zip(c, np.roll(c, -1, 0)):
        if a[2] >= NEAR: o.append(a)
        if (a[2] >= NEAR) != (b[2] >= NEAR): o.append(a + (b - a) * (NEAR - a[2]) / (b[2] - a[2]))
    return np.array(o)


# ---- 16 colours
SC = np.array([.55, .77, .4])
BAYER = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) + .5) / 16 - .5
md = lambda c: np.round(np.clip(c, 0, 255) / 255 * 7) * 255 / 7      # what the console can show


def kmeans(X, k, fixed=(), power=.6, it=25):
    q = (X // 12).astype(int); key = q[:, 0] * 1024 + q[:, 1] * 32 + q[:, 2]
    _, ix, ct = np.unique(key, return_inverse=True, return_counts=True); ix = ix.ravel()
    P = np.stack([np.bincount(ix, X[:, c]) for c in range(3)], 1) / ct[:, None] * SC; w = ct ** power
    C = [np.asarray(f, float) * SC for f in fixed] or [P[w.argmax()]]; nf = len(fixed)
    while len(C) < k: C.append(P[(((P[:, None] - np.array(C)[None]) ** 2).sum(-1).min(1) * w).argmax()])
    C = np.array(C)
    for _ in range(it):
        a = ((P[:, None] - C[None]) ** 2).sum(-1).argmin(1)
        for j in range(nf, k):
            if (a == j).any(): C[j] = np.average(P[a == j], 0, w[a == j])
    return C / SC


def dither(im, pal, amp):
    h, w = im.shape[:2]; t = np.tile(BAYER, (h // 4 + 1, w // 4 + 1))[:h, :w, None] * amp
    return ((((im + t)[:, :, None] - pal) * SC) ** 2).sum(-1).argmin(-1)
