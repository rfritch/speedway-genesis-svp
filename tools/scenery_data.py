"""Reads the arcade's scenery (every polygon of the course with its texture's average colour) out of your own daytona.zip -> build/faces.pkl"""
import importlib.util, os, pickle, sys
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parent.parent; X32 = ROOT.parent / 'speedway-32x'


def load_faces():
    f = ROOT / 'build/faces.pkl'
    if f.exists(): return pickle.loads(f.read_bytes())
    sys.path.insert(0, str(X32 / 'tools')); os.chdir(X32); import build_assets as A
    if os.environ.get('DAYTONA_ZIP'): A.ROM_ZIP = Path(os.environ['DAYTONA_ZIP'])
    if not Path(A.ROM_ZIP).exists(): sys.exit('Set DAYTONA_ZIP to your own daytona.zip, or put the file in the speedway-32x folder (see README).')
    main_data, poly_rom, tex_rom, _, pal, _, sheets = A.load_model2_roms(); u32, f32, t16, md = np.frombuffer(poly_rom, '<u4'), np.frombuffer(poly_rom, '<f4'), np.frombuffer(tex_rom, '<u2'), np.frombuffer(main_data, '<u4')
    dec = lambda a, b, c, n: A.decode_m2_object(u32, f32, t16, a, b, c, n); cells, seen = [], set()
    for cell in range(256):
        ptr = int(md[(0x4FCCC + 0x02800000 - 0x02000000 + cell * 4) // 4])
        if not 0x02000000 <= ptr < 0x02900000: continue
        at, c = (ptr - 0x02000000) // 4, []
        while md[at]:
            k = tuple(int(x) for x in md[at:at + 3]); n = int(md[at + 3]); at += 4
            if k not in seen: seen.add(k); c += dec(*k, n)
        if c: cells.append((cell, c))
    pts, tan, right, up, *_ = A.extract_real_course0_centerline(cells); extra = A.load_extra_scenery(md, dec, pts, tan, right); mips = A.TileMips(sheets, pal); out = []
    for src, fs in ((0, [x for _, c in cells for x in c]), (1, extra)):
        for v, nrm, uv, h, attr in fs:
            tex = bool(h[0] & 0x4000); trn = bool(h[0] & 0x2000); tile = tuple(A.hdr_tile(h)) if tex else None; cb = h[3] >> 6 & 0x3FF; col = pal[cb].astype(float); lv = None; tw = th = 0
            if tex: tw, th = 32 << (h[0] & 7), 32 << (h[0] >> 3 & 7); lv = mips.get(tile, tw, th, pal[cb], h[1] & 0xFF, trn, shaded=(cb == 633))
            out.append(dict(v=np.array(v, float), n=np.array(nrm, float), uv=np.array(uv, float), tex=tex, trn=trn, tile=tile, cb=cb, col=col, lv=lv, tw=tw, th=th, mx=h[0] >> 8 & 1, my=h[0] >> 9 & 1, extra=src))
    d = dict(faces=out, pts=pts, tan=tan, right=right, up=up, sky=A.build_sunlit_skybox(), focal=A.FOCAL_PX); f.write_bytes(pickle.dumps(d)); return d


if __name__ == '__main__':
    from collections import Counter
    d = load_faces(); F = d['faces']; print(len(F), 'faces', d['pts'].shape, d['sky'].shape, d['focal']); c = Counter(); a = Counter()
    for x in F:
        k = (x['tile'], x['trn'], x['extra']) if x['tex'] else ('flat', x['cb'], x['extra']); v = x['v']; c[k] += 1; a[k] += sum(np.linalg.norm(np.cross(v[i] - v[0], v[i + 1] - v[0])) / 2 for i in range(1, len(v) - 1))
    for k, n in a.most_common(45): print(k, 'faces', c[k], 'area %.0f' % n)
    print(type(next(x['lv'] for x in F if x['tex'])), [np.shape(q) for q in next(x['lv'] for x in F if x['tex'])][:4])
