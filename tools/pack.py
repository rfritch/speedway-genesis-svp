"""Backdrop packing: each picture gets a table of 256 four-pixel words; every word of the picture becomes one byte."""
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent))
from scene import SC, dither

WORD = 1 << np.array([12, 8, 4, 0])


def pack_picture(a):
    """(full-colour picture, palette) -> (256 words, index per word)"""
    im, pal, amp = a
    d = dither(im, pal, amp); h, w = d.shape
    W = (d.reshape(h, w // 4, 4) * WORD).sum(2).ravel(); want = (im * SC).reshape(h, w // 4, 4, 3).reshape(-1, 4, 3)
    dith = (pal[d] * SC).reshape(h, w // 4, 4, 3).reshape(-1, 4, 3)
    feat = lambda x: np.concatenate([x.reshape(len(x), 12) * .55, x.mean(1) * 2.2], 1)       # single pixels, and the colour seen from afar
    T = feat(want * .35 + dith * .65)
    uw, first, inv, cnt = np.unique(W, return_index=True, return_inverse=True, return_counts=True); inv = inv.ravel()
    px = np.stack([uw >> 12, uw >> 8 & 15, uw >> 4 & 15, uw & 15], 1); F = feat(pal[px] * SC)
    if len(uw) <= 256:
        cb = np.zeros(256, int); cb[:len(uw)] = uw; return cb, inv.reshape(h, w // 4).astype(np.uint8)
    pick = list(np.argsort(-cnt)[:96])                      # the most used ones, then whatever is worst served
    X = np.stack([np.bincount(inv, T[:, c]) for c in range(T.shape[1])], 1) / cnt[:, None]
    best = ((X[:, None] - F[pick][None]) ** 2).sum(2).min(1)
    while len(pick) < 256:
        k = int((best * cnt ** .8).argmax()); pick.append(k); best = np.minimum(best, ((X - F[k]) ** 2).sum(1)); best[k] = 0
    pick = np.array(pick)
    for _ in range(8):
        C = F[pick]; e = ((T ** 2).sum(1)[:, None] - 2 * T @ C.T + (C ** 2).sum(1)[None]); a_ = e.argmin(1); n = np.bincount(a_, minlength=256)
        for j in range(256):
            if n[j]:
                m = T[a_ == j].mean(0); pick[j] = ((F - m) ** 2).sum(1).argmin()
            else: worst = int(e.min(1).argmax()); pick[j] = inv[worst]; e[worst] = 0
    C = F[pick]; idx = ((T ** 2).sum(1)[:, None] - 2 * T @ C.T + (C ** 2).sum(1)[None]).argmin(1)
    return uw[pick].astype(int), idx.reshape(h, w // 4).astype(np.uint8)


def unpack(cb, idx):
    w = cb[idx]; return np.stack([w >> 12, w >> 8 & 15, w >> 4 & 15, w & 15], 2).reshape(idx.shape[0], -1)


if __name__ == '__main__':
    from PIL import Image
    from assets32x import load
    from convert import backdrop
    p = load(); pal = np.load(Path(__file__).parent.parent / 'build/pal.npy'); rows = []
    for n in (8, 30, 60, 85, 110):
        b = backdrop(np.asarray(p.back[n])); cb, ix = pack_picture((b, pal, 34))
        rows.append(np.hstack([pal[dither(b, pal, 34)], pal[unpack(cb, ix)]]))
    im = Image.fromarray(np.vstack(rows).astype(np.uint8)); im.resize((im.width * 5 // 2, im.height * 5 // 2), 0).save(Path(__file__).parent.parent / 'build/pack.png')
