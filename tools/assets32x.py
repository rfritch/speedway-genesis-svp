"""Reads the asset pack the 32X build makes on this machine (nothing of it is stored in this project)."""
import re, struct
from pathlib import Path
import numpy as np
X32 = Path(__file__).resolve().parent.parent.parent / 'speedway-32x'
class Pack: pass
def load():
    p = Pack(); h = (X32 / 'sh_src/assets_1to1.h').read_text(); d = (X32 / 'build/assets_1to1.bin').read_bytes()
    off = {m[1]: int(m[2], 16) for m in re.finditer(r'#define (\w+)\s+\(\(const [\w ]+\*\)\(ASSET_ROM_BASE \+ 0x([0-9A-F]+)UL', h)}
    num = {m[1]: int(m[2]) for m in re.finditer(r'#define (\w+)\s+(\d+)\b', h)}
    p.off, p.num, p.raw = off, num, d
    u2 = lambda o, n: np.frombuffer(d, '>u2', n, o).astype(int)
    c = u2(off['PALETTE_PTR'], 256); p.pal = np.stack([(c & 31), (c >> 5) & 31, (c >> 10) & 31], 1) * 255.0 / 31
    nv, npo = num['WORLD_NUM_VERTS'], num['WORLD_NUM_POLYS']
    p.verts = np.frombuffer(d, '>i2', nv * 3, off['WORLD_VERTS_PTR']).reshape(-1, 3).astype(int)
    p.polys = [dict(zip(('v', 'type', 'mat', 'layer', 'n', 'u', 'tv', 'nrm', 'flat'), (q[0:4], *q[4:8], q[8:12], q[12:16], q[16:19], q[19]))) for q in struct.iter_unpack('>4H4B8B3bB', d[off['WORLD_POLYS_PTR']:off['WORLD_POLYS_PTR'] + npo * 24])]
    o = np.frombuffer(d, '>u4', 129, off['PVS_OFFS_PTR']).astype(int); ids = u2(off['PVS_IDS_PTR'], o[-1]); p.pvs = [ids[o[i]:o[i + 1]] for i in range(128)]
    p.tex = np.frombuffer(d, np.uint8, num['NUM_TEX8'] * 4096, off['TEX8_BASE_PTR']).reshape(-1, 64, 64)
    p.wide = np.frombuffer(d, np.uint8, num['NUM_WIDE8'] * 16384, off['WIDE8_BASE_PTR']).reshape(-1, 64, 256)
    body = h[h.index('track_nodes[TRACK_NODES] = {'):]; body = body[:body.index('};')]
    p.nodes = np.array([[int(v) for v in re.findall(r'-?\d+', r)] for r in re.findall(r'\{([^{}]*)\}', body)][-128:])
    nfr = (off['CAR_SPANS_PTR'] - off['CAR_FRAMES_PTR']) // 20
    p.cars = [struct.unpack_from('>IHHhhhHI', d, off['CAR_FRAMES_PTR'] + 20 * i) for i in range(nfr)]
    p.carpix = lambda i: np.frombuffer(d, np.uint8, p.cars[i][1] * p.cars[i][2], off['CAR_PIXELS_PTR'] + p.cars[i][0]).reshape(p.cars[i][2], p.cars[i][1])
    p.back = np.load(next((X32 / 'build').glob('backdrops_*.npy')), mmap_mode='r')
    return p
