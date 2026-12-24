"""python build.py [--assets]   Builds output/speedway_svp.md. Needs a finished build of ../speedway-32x next to this folder."""
import os, re, shutil, struct, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent; sys.path.insert(0, str(ROOT / 'tools')); B = ROOT / 'build'; B.mkdir(exist_ok=True)
X32 = ROOT.parent / 'speedway-32x'
if not (X32 / 'build/assets_1to1.bin').exists(): sys.exit('Build speedway-32x from your own daytona.zip first, in a folder next to this one (see README).')
def tool(n):
    t = shutil.which('m68k-elf-' + n, path=os.environ.get('GCC_BIN', '') + os.pathsep + os.environ.get('PATH', ''))
    return t or sys.exit(f'Cannot find m68k-elf-{n}. Put it on the PATH or its folder in GCC_BIN.')
CODE, DATA = 0xA000, 0x14000


def run(*c):
    r = subprocess.run([str(x) for x in c], cwd=ROOT, capture_output=True, text=True); out = (r.stdout + r.stderr).strip()
    if out: print(out)
    if r.returncode: sys.exit('failed: ' + ' '.join(map(str, c[:3])))


import dsp
TEST = '--measure' in sys.argv or '--profile' in sys.argv or bool(os.environ.get('SVP_CFLAGS'))
if '--assets' in sys.argv or not (B / 'assets.h').exists():
    run(sys.executable, 'tools/convert.py')
if '--assets' in sys.argv or not (B / 'sound.h').exists():
    run(sys.executable, 'tools/sound.py')
svp, syms = dsp.build()
OUTF = B / 'measure.md' if TEST else ROOT / 'output/speedway_svp.md'
rom = bytearray(b'\xff' * 0x200000); rom[0x800:0x800 + len(svp)] = svp; assert 0x800 + len(svp) <= CODE, hex(len(svp))
# Two things must start at a 128 KB border: the table of corners and the shelf of car pictures. The backdrops fill what is left between.
at, lay = DATA, []
read = lambda f: (B / (f + '.bin')).read_bytes()
def put(name, f, k=16):
    global at
    d = read(f); at = -(-at // k) * k
    assert at + len(d) <= len(rom), f'cartridge full: {(at + len(d) - len(rom)) // 1024} KB too much'
    rom[at:at + len(d)] = d; lay.append(f'#define {name} 0x{at:06X}UL'); at += len(d)
for t in (('TRACK_ADDR', 'track'), ('FONT_ADDR', 'font'), ('EXTRA_ADDR', 'extra'), ('Z80_ADDR', 'z80'), ('CARS_ADDR', 'cars')): put(*t)
assert at <= 0x20000, 'your car would cross a 128 KB border'      # DMA cannot
put('CORNERS_ADDR', 'corners', 0x20000)
bg = read('backdrops'); size = len(bg) // 128; bgs = [bg[i * size:(i + 1) * size] for i in range(128)]; bg_at = []
def backdrops(end):
    global at
    while len(bg_at) < 128 and at + size <= end: rom[at:at + size] = bgs[len(bg_at)]; bg_at.append(at); at += size
backdrops(0x40000); put('SHELF_ADDR', 'shelf', 0x20000); put('NODES_ADDR', 'nodes'); put('SOUND_ADDR', 'sound', 32); backdrops(len(rom))
assert len(bg_at) == 128, f'cartridge full: no room for {128 - len(bg_at)} backdrops'
lay.append('static const unsigned long BG_AT[128] = {' + ','.join(map(str, bg_at)) + '};')
src = X32 / 'sh_src/hud.c'
m = re.search(r'char_idx\(char c\)\s*\{(.*?)\n\}', src.read_text(), re.S)
idx = [0] * 128
exe = B / 'charidx.py'
def char_idx(c):                                    # same order as the 32X font
    for r in re.finditer(r"if \(c >= '(.)' && c <= '(.)'\)\s*return (\d*)\s*\+?\s*\(?c - '.'\)?\s*(?:\+ (\d+))?", m[1]):
        if r[1] <= c <= r[2]: return int(r[3] or r[4] or 0) + ord(c) - ord(r[1])
    r = re.search(r"c == '" + re.escape(c) + r"'\)\s*return (\d+)", m[1]) or re.search(r"case '" + re.escape(c) + r"':\s*return (\d+)", m[1])
    return int(r[1]) if r else 0
lay.append('static const unsigned char FONT_INDEX[128] = {' + ','.join(str(char_idx(chr(i))) for i in range(128)) + '};')
lay += [f'#define SVP_{k} 0x{syms[k]:X}' for k in ('CARSH', 'CARST', 'CARSHEND', 'CARSTEND', 'CARFLUSH', 'CARNEXT', 'LISTC', 'ROWT0', 'ROWT1')]
(B / 'layout.h').write_text('\n'.join(lay) + '\n')
(B / 'md.ld').write_text(f'''SECTIONS {{
  .boot 0 : {{ *(.text.boot) }}
  .text {CODE} : {{ *(.text .text.*) *(.rodata .rodata.*) . = ALIGN(2); }}
  __data_rom = LOADADDR(.data);
  .data 0xFF0000 : AT(ADDR(.text) + SIZEOF(.text)) {{ __data_start = .; *(.data.0) *(.data .data.*) . = ALIGN(2); }}
  __data_words = SIZEOF(.data) / 2;
  .bss : {{ *(.bss .bss.*) *(COMMON) }}
}}''')
cc = tool('gcc')
run(cc, '-m68000', '-O2', '-fomit-frame-pointer', '-ffreestanding', '-std=gnu99', '-Wall', '-Ibuild', *os.environ.get('SVP_CFLAGS', '').split(), *(['-DMEASURE'] if '--measure' in sys.argv else []), *(['-DPROFILE'] if '--profile' in sys.argv else []), '-c', 'md/main.c', '-o', 'build/main.o')
run(cc, '-m68000', '-c', 'md/start.s', '-o', 'build/start.o')
run(cc, '-m68000', '-T', 'build/md.ld', '-nostdlib', '-Wl,-Map,build/md.map', 'build/start.o', 'build/main.o', '-o', 'build/md.elf', '-lgcc')
run(tool('objcopy'), '-O', 'binary', '-j', '.boot', 'build/md.elf', 'build/boot.bin')
run(tool('objcopy'), '-O', 'binary', '-j', '.text', '-j', '.data', 'build/md.elf', 'build/code.bin')
boot, code = (B / 'boot.bin').read_bytes(), (B / 'code.bin').read_bytes()
assert len(boot) == 0x200, hex(len(boot)); assert CODE + len(code) <= DATA, len(code)
rom[:0x200] = boot; rom[CODE:CODE + len(code)] = code
struct.pack_into('>H', rom, 0x18E, int(np.frombuffer(bytes(rom[0x200:]), '>u2').astype(np.uint64).sum()) & 0xffff) if (np := __import__('numpy')) else None
(ROOT / 'output').mkdir(exist_ok=True); OUTF.write_bytes(rom)
print(f'{OUTF.name}: SVP {len(svp)} bytes, Genesis {len(code)} bytes, cartridge used {at // 1024} of 2048 KB')
