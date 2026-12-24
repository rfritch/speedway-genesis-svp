"""Plays the game in PicoDrive without a window and checks what happens.   playtest.py [scenario ...]   (all of them at once by default)
Pictures of what happened go to build/play_<scenario>.png."""
import subprocess, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent)); from emu import Emu
R = Path(__file__).resolve().parent.parent; NAMES = 'magic pictures svp wait s v lat lap state pos late crash'.split()
START = 540                                             # refreshes until the green light


class Game:
    def __init__(self): self.e = Emu(R / 'output/speedway_svp.md'); self.t = 0; self.pics = []
    def run(self, n, pad=''): self.e.run(n, pad); self.t += n; return self
    def st(self): return dict(zip(NAMES, np.frombuffer(self.e.ram()[:24].tobytes(), '>i2').tolist()))
    def shot(self, note): p = self.e.pic(); self.pics.append(p); d = self.st(); print(f'  {self.t:6d} {note:24s}', {k: d[k] for k in ('s', 'v', 'lat', 'lap', 'state', 'pos', 'late', 'crash')}, flush=True)
    def save(self, name):
        from PIL import Image
        h = max(p.shape[0] for p in self.pics); w = max(p.shape[1] for p in self.pics); ims = [np.pad(p, ((0, h - p.shape[0]), (0, w - p.shape[1]), (0, 0))) for p in self.pics]; ims += [ims[0] * 0] * (-len(ims) % 3)
        Image.fromarray(np.vstack([np.hstack(ims[k:k + 3]) for k in range(0, len(ims), 3)])).save(R / f'build/play_{name}.png')


def crash(g):
    """Full speed, then hold the wheel into the wall: the car must roll and drive on."""
    g.run(START + 40, 'B').run(260, 'B'); g.shot('driving'); seen = False
    for _ in range(4):
        for k in range(40):
            g.run(4, 'B RIGHT')
            if g.st()['crash'] and not seen: seen = True; [(g.shot('rolling'), g.run(18)) for _ in range(6)]
        if seen: break
        g.run(200, 'B')
    g.run(120, 'B'); g.shot('after'); assert seen, 'never rolled over'; assert g.st()['v'] > 30, 'does not drive on'


def view(g):
    """Driver's view, back again, music off and on."""
    g.run(START + 60, 'B').run(4, 'B C').run(60, 'B'); g.shot('driver view'); g.run(200, 'B'); g.shot('driver view'); g.run(60, 'B LEFT'); g.shot('steering'); g.run(4, 'B C').run(40, 'B'); g.shot('chase view')
    g.run(4, 'B UP').run(30, 'B').run(4, 'B UP').run(30, 'B'); g.run(120, 'A'); g.shot('braking'); g.run(30, 'A LEFT'); g.shot('braking'); assert g.st()['v'] < 12


def over(g):
    """Standing still: time runs out; START begins a new race, which can be driven."""
    g.run(START + 20).run(8, 'A'); g.run(200, 'A'); assert g.st()['v'] == 0, 'does not stop'
    g.run(2700, 'A'); g.shot('time is up'); assert g.st()['state'] == 3 or g.st()['state'] == 2, g.st()
    g.run(120); g.shot('still over'); g.run(6, 'START').run(30); g.shot('new race'); assert g.st()['state'] == 0; g.run(START); g.shot('green again'); assert g.st()['state'] == 1 and g.st()['v'] > 30


def cones(g):
    """Through the cones on the left of the track."""
    g.run(START, 'B'); hit = 0
    for k in range(2600):
        d = g.st(); node = d['s'] % 65536 // 256; want = -178 if 100 < node < 126 else 0; e = want - d['lat']; g.run(2, 'B' + (' RIGHT' if e > 8 else ' LEFT' if e < -8 else '') if d['v'] < 60 or not 95 < node < 126 else ('RIGHT' if e > 8 else 'LEFT' if e < -8 else ''))
        if 113 <= node <= 124 and k % 6 == 0 and len(g.pics) < 12: g.shot('cones')
        if node > 126 and g.pics: break
    assert g.pics, 'did not get there'


def race(g):
    """The demo driver finishes all eight laps."""
    lap = 0
    for k in range(1500):
        g.run(20); d = g.st()
        if d['lap'] != lap: lap = d['lap']; g.run(30); g.shot(f'lap {lap}')
        if d['state'] > 1: break
    g.run(60); g.shot('finish'); g.run(200); g.shot('finish'); d = g.st(); print('  pictures per second', round(d['pictures'] % 65536 / g.t * 60, 1)); assert d['state'] == 2 and lap == 8, d


if __name__ == '__main__':
    A = sys.argv[1:]
    if len(A) == 1:
        g = Game()
        try: globals()[A[0]](g); print(A[0], 'OK')
        finally: g.save(A[0])
    else:
        ps = [(n, subprocess.Popen([sys.executable, __file__, n], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)) for n in (A or 'crash view over cones race'.split())]
        for n, p in ps: print(f'--- {n}\n' + '\n'.join(l for l in p.communicate()[0].splitlines() if 'polyphase' not in l))
