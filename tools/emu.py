"""Runs a game in an emulator core (PicoDrive by default) without a window: pictures, buttons, memory."""
import ctypes as C, os, sys
from pathlib import Path
import numpy as np
CORE = os.environ.get('PICODRIVE') or sys.exit('Set PICODRIVE to the path of picodrive_libretro (.dll, .so)')
B = dict(B=0, A=1, MODE=2, START=3, UP=4, DOWN=5, LEFT=6, RIGHT=7, C=8)     # console button -> libretro number (PicoDrive: Y = A, A = C)
class GameInfo(C.Structure): _fields_ = [('path', C.c_char_p), ('data', C.c_void_p), ('size', C.c_size_t), ('meta', C.c_char_p)]
class Var(C.Structure): _fields_ = [('key', C.c_char_p), ('value', C.c_char_p)]


class Emu:
    def __init__(self, rom, core=CORE, opts=None):
        self.opts = {k.encode(): v.encode() for k, v in (opts or {}).items()}; self.pad = set(); self.img = None; self.fmt = 0; self.log = []; self.audio = []
        self.d = d = C.CDLL(str(core)); self.dir = C.create_string_buffer(str(Path(rom).parent).encode())
        ENV = C.CFUNCTYPE(C.c_bool, C.c_uint, C.c_void_p); VID = C.CFUNCTYPE(None, C.c_void_p, C.c_uint, C.c_uint, C.c_size_t)
        AUD = C.CFUNCTYPE(None, C.c_int16, C.c_int16); AUB = C.CFUNCTYPE(C.c_size_t, C.c_void_p, C.c_size_t)
        POLL = C.CFUNCTYPE(None); INP = C.CFUNCTYPE(C.c_int16, C.c_uint, C.c_uint, C.c_uint, C.c_uint)

        def env(cmd, data):
            cmd &= 0xffff
            if cmd == 10: self.fmt = C.cast(data, C.POINTER(C.c_int))[0]; return True
            if cmd in (9, 31): C.cast(data, C.POINTER(C.c_void_p))[0] = C.addressof(self.dir); return True
            if cmd == 15:
                v = C.cast(data, C.POINTER(Var))[0]
                if v.key in self.opts: C.cast(data, C.POINTER(Var))[0].value = self.opts[v.key]; return True
                return False
            if cmd == 17: C.cast(data, C.POINTER(C.c_bool))[0] = False; return True
            return False

        def vid(p, w, h, pitch):
            if p: self.img = (C.string_at(p, pitch * h), w, h, pitch)

        def inp(port, dev, idx, i):
            if port: return 0
            if i == 256: return sum(1 << B[k] for k in self.pad)
            return int(any(B[k] == i for k in self.pad))

        def aub(p, n): self.audio.append(C.string_at(p, n * 4)); return n
        self.cb = [ENV(env), VID(vid), AUD(lambda l, r: None), AUB(aub), POLL(lambda: None), INP(inp)]
        d.retro_set_environment(self.cb[0]); d.retro_set_video_refresh(self.cb[1]); d.retro_set_audio_sample(self.cb[2])
        d.retro_set_audio_sample_batch(self.cb[3]); d.retro_set_input_poll(self.cb[4]); d.retro_set_input_state(self.cb[5])
        d.retro_init(); self.rom = Path(rom).read_bytes(); self.buf = C.create_string_buffer(self.rom, len(self.rom))
        gi = GameInfo(str(rom).encode(), C.addressof(self.buf), len(self.rom), None); d.retro_load_game.restype = C.c_bool
        assert d.retro_load_game(C.byref(gi)), 'game not accepted'
        d.retro_get_memory_data.restype = C.c_void_p; d.retro_get_memory_size.restype = C.c_size_t

    def run(self, n=1, pad=''):
        self.pad = set(pad.split())
        for _ in range(n): self.d.retro_run()

    def pic(self):
        raw, w, h, pitch = self.img
        if self.fmt == 1: a = np.frombuffer(raw, np.uint8).reshape(h, pitch)[:, :w * 4].reshape(h, w, 4)[:, :, 2::-1]; return a.copy()
        a = np.frombuffer(raw, np.uint16).reshape(h, pitch // 2)[:, :w].astype(int)
        return np.stack([(a >> 11) * 255 // 31, (a >> 5 & 63) * 255 // 63, (a & 31) * 255 // 31], 2).astype(np.uint8)

    def ram(self):
        """Console work RAM, bytes in the console's order."""
        n = self.d.retro_get_memory_size(2); a = np.frombuffer(C.string_at(self.d.retro_get_memory_data(2), n), np.uint8)
        return a.reshape(-1, 2)[:, ::-1].ravel()

    def state(self):
        self.d.retro_serialize_size.restype = C.c_size_t; self.d.retro_serialize.restype = C.c_bool
        n = self.d.retro_serialize_size(); b = C.create_string_buffer(n); assert self.d.retro_serialize(b, C.c_size_t(n)); return b.raw
