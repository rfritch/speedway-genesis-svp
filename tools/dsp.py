"""The program that runs on the SVP chip: unpacked backdrop, the track as flat polygons, then the other cars.

Picture memory: 256 x 176 at 4 bits, in cells of 8 x 16 pixels (two words per row), which the Genesis can use as tiles.
A polygon goes: corners -> left edge of every row in memory bank 0, right edge in bank 1 -> rows of 4-pixel words.
The busiest loops run in the internal program memory: the cartridge ROM is four times slower. Its first OVER words are
loaded three times per picture: backdrop code, line code for the track, car code; the rest stays.
Memory banks: 0..3 fast slots, 4..179 row edges, 180..255 variables. Bank 1 is the colour table while the backdrop is drawn."""
from pathlib import Path
import numpy as np
from sspasm import assemble

W, H, HOR, BGROWS, BGPAIRS = 256, 176, 60, 68, 37
ISIZE, OVER = 0x3F0, 224                    # the last words of the internal memory belong to the boot program
IRAM_BASE = 0x8000                          # PMC writes on Mega EverDrive Pro need bit 15 set
IMAGE = 0x4C00                              # ROM: what stays in internal memory; OVA, OVC, OVB: the three loads for its start
OVA, OVC, OVB = IMAGE - 3 * OVER, IMAGE - 2 * OVER, IMAGE - OVER
JOB, DONE, SPR, PAR, VTX = 0xF000, 0xF001, 0xF010, 0x6000, 0x7000
BUF = (0x0000, 0x3000)                      # word addresses of the two pictures
NEAR = 34                                   # a corner takes eight words: screen x, y, then z, x, y seen from the camera

R0 = dict(VX=180, IDX=188, CAM=197, MAT=200, MN=209, MX=210, XL=211, XR=212, EX0=213, EY0=214, EDX=215, EDY=216, NP=217, NVT=218,
          BUFN=219, NODEL=220, NODEH=221, CBL=222, CBH=223, BGL=224, BGH=225, SHIFT=226, ODD=227, GND=228, VHI=229,     # as the Genesis sends them
          CNT=230, DD=231, PX=232, PY=233, PZ=234, LX=235, LY=236, PTR=237, COLA=238, COLB=239, T=240, C128=241, YSH=242, ROWGO=243, LIST=244,
          # one car, as the Genesis sends it (these share the space of the polygon variables)
          SL=180, SH=181, SW=182, SROWS=183, SPTR=184, SOFF=185, SPRIME=186, SENTRY=187, SROUND=188, SEXIT=189, SLIST=190, SY=191, SMASK=192)
NPAR, NCAR = 11, 13
R1 = dict(VY=180, DV=188, CZ=192, CX=197, CY=202, ZC=208, XC=209, YC=210, LISTR=211, LISTL=223, LISTC=235)


def tables(colours):
    s = []
    def put(name, vals): s.append(f'{name}:'); vals = [int(v) & 0xffff for v in vals]; s.extend(' .dw ' + ','.join(map(str, vals[i:i + 16])) for i in range(0, len(vals), 16))
    put('RC', [0, 32767] + [round(32768 / d) if d < 128 else round(2 ** 21 / d) for d in range(2, 8192)])
    put('RT', [0] * 16 + [min(32767, round(240 * 2048 / z)) if z < 256 else round(240 * 32768 / z) for z in range(16, 4096)])
    for b in (0, 1): put(f'ROWT{b}', [BUF[b] + (y >> 4) * 1024 + (y & 15) * 2 for y in range(H + 1)])
    put('TXO', [(x >> 3) * 32 + (x >> 2 & 1) for x in range(W + 1)])
    put('TW', [x >> 2 for x in range(W + 1)])
    put('TML', [0xffff >> 4 * (x & 3) for x in range(W + 1)])
    put('TMR', [~(0xffff >> 4 * (x & 3)) for x in range(W + 1)])
    put('PATA', [c * 0x101 for c in colours])            # pairs of colours, on even rows and on odd rows
    put('PATB', [((c >> 4 | c << 4) & 255) * 0x101 for c in colours])
    return '\n'.join(s)


def edge(side):
    """Fill one side's row edges for a line going down from EX0,EY0 by EDX,EDY."""
    r = 'r4' if side == 'R' else 'r0'
    entry = f''' ld [CNT],a            ; rows to store: first the odd ones, then rounds of 16; the way on comes from a list
 shr
 shr
 shr
 shr
 ld [T],a
 ld a,#LIST{side}+B1+11
 sub a,[T]
 ld r5,a
 ld a,[CNT]
 and a,#15
 ld [T],a
 ld a,#STEND{side}
 sub a,[T]
 sub a,[T]
 ld (r7|1),a
'''
    return f'''
edge{side}:
 ld a,[EDY]
 cmp a,#128
 bra.n e{side}_short
 add a,#RC
 ld y,(a)
 ld a,[EDX]
 ld x,a
 ld a,p
 shl
 shl
 shl
 ld x,a
 ld y,#64
 bra e{side}_j
e{side}_short:
 add a,#RC
 ld y,(a)
 ld a,[EDX]
 ld x,a
e{side}_j:                ; P = change of x per row, 16.16
 ld a,[EY0]
 and a,#0xffff
 bra.n e{side}_above
 cmp a,#{H}
 bra.p e{side}_none
 add a,#4
 ld {r},a
 ld a,[EY0]
 add a,[EDY]
 cmp a,#{H}
 bra.n e{side}_1
 ld a,#{H}
e{side}_1:
 sub a,[EY0]
{entry} ld a,[EX0]
 ld al,#0x8000
 ld pc,(r7|1)
e{side}_above:
 ld a,[EY0]
 add a,[EDY]
 and a,#0xffff
 bra.z e{side}_none
 bra.n e{side}_none
 cmp a,#{H}
 bra.n e{side}_2
 ld a,#{H}
e{side}_2:
{entry} ld a,#ADDEND
 add a,[EY0]
 ld (r7|0),a
 ld {r},#4
 ld a,[EX0]
 ld al,#0x8000
 ld stack,#e{side}_3
 ld pc,(r7|0)
e{side}_3:
 ld pc,(r7|1)
e{side}_none:
 ret
'''


def run(side):
    r = 'r4' if side == 'R' else 'r0'
    return f'''
 .iram
RUN{side}:
 .rept 16
 ld ({r}+!),a
 add a,p
 .endr
STEND{side}:
 ld pc,(r5+!)
OUT{side}:
 ret
 .rom
'''


def outline(n, k):
    """Corner list -> row edges -> rows. Going down = right side, going up = left side."""
    s = f'''
 ld a,[VY+B1]
 ld [MN],a
 ld [MX],a
'''
    for i in range(1, n): s += f'''
 ld a,[VY+B1+{i}]
 sub a,[MN]
 bra.p {k}a{i}
 ld a,[VY+B1+{i}]
 ld [MN],a
 bra {k}b{i}
{k}a{i}:
 ld a,[VY+B1+{i}]
 sub a,[MX]
 bra.n {k}b{i}
 ld a,[VY+B1+{i}]
 ld [MX],a
{k}b{i}:
'''
    s += f'''
 ld a,[MX]
 sub a,#1
 bra.n nextpoly
 ld a,[MN]
 cmp a,#{H}
 bra.p nextpoly
 ld a,[MX]
 sub a,[MN]
 sub a,#1
 bra.n nextpoly
'''
    for i in range(n):
        j = (i + 1) % n
        s += f'''
 ld a,[VY+B1+{j}]
 sub a,[VY+B1+{i}]
 and a,#0xffff
 bra.z {k}e{i}
 bra.n {k}u{i}
 ld [EDY],a
 ld a,[VY+B1+{i}]
 ld [EY0],a
 ld a,[VX+{i}]
 ld [EX0],a
 ld a,[VX+{j}]
 sub a,[VX+{i}]
 ld [EDX],a
 call edgeR
 bra {k}e{i}
{k}u{i}:
 neg
 ld [EDY],a
 ld a,[VY+B1+{j}]
 ld [EY0],a
 ld a,[VX+{j}]
 ld [EX0],a
 ld a,[VX+{i}]
 sub a,[VX+{j}]
 ld [EDX],a
 call edgeL
{k}e{i}:
'''
    return s + ' bra spans\n'


def span(p):
    q = 1 - p
    return f'''
row{p}:
 ld a,(r0+!)
 or a,a
 bra.p r{p}a
 ld a,#0
r{p}a:
 ld [XL],a
 cmp a,#256
 bra.p r{p}out
 ld a,(r4+!)
 cmp a,#256
 bra.n r{p}b
 ld a,#256
r{p}b:
 ld [XR],a
 sub a,[XL]
 sub a,#1
 bra.n r{p}skip
 ld a,[XL]
 add a,#TXO
 ld x,(a)
 ld a,x
 add a,((r7|2))
 ld pmc,a
 ld pmc,#0x4418
 ld pm4,-
 ld a,[XL]
 add a,#TW
 ld y,(a)
 ld a,[XR]
 add a,#TW
 ld x,(a)
 ld a,#FILLEND+1
 sub a,x
 add a,y
 ld (r7|0),a
 cmp a,#FILLEND+1
 bra.p r{p}one
 ld a,[XL]
 add a,#TML
 ld a,(a)
 ld x,(r3|{p})
 and a,x
 ld pm4,a
 ld stack,#r{p}c
 ld pc,(r7|0)
r{p}c:
 ld a,[XR]
 add a,#TMR
 ld a,(a)
 and a,(r3|{p})
 ld pm4,a
 bra row{q}
r{p}one:
 ld a,[XL]
 add a,#TML
 ld y,(a)
 ld a,[XR]
 add a,#TMR
 ld a,(a)
 and a,y
 and a,(r3|{p})
 ld pm4,a
 bra row{q}
r{p}out:
 cmp a,#0x7000
 bra.p nextpoly
 ld -,(r4+!)
r{p}skip:
 ld -,((r7|2))
 bra row{q}
'''


def cut(i, o):
    """Corner i in front of the camera, o behind it: hand over the point between them. Always from the front one, so that
    neighbouring pieces get exactly the same point."""
    return f''' ld a,[CZ+B1+{i}]
 sub a,[CZ+B1+{o}]
 ld [DD],a
 ld a,[CZ+B1+{i}]
 sub a,#{NEAR}
 and a,#0xffff
 ld x,a
 call part
 ld a,[CX+B1+{o}]
 sub a,[CX+B1+{i}]
 ld x,a
 ld a,p
 add a,[CX+B1+{i}]
 ld [PX],a
 ld a,[CY+B1+{o}]
 sub a,[CY+B1+{i}]
 ld x,a
 ld a,p
 add a,[CY+B1+{i}]
 ld [PY],a
 ld a,#{NEAR}
 ld [PZ],a
 call emit
'''


def project(tag, x, y, z, fin):
    """x, y, z addresses -> screen x in A, y in (r7|1), then fin."""
    big = ' shl\n shl\n shl\n shl\n'
    return f'''
 ld a,[{z}]
 cmp a,#4096
 bra.n {tag}0
 ld a,#4095
{tag}0:
 ld x,a
 add a,#RT
 ld y,(a)
 ld a,x
 cmp a,#256
 bra.n {tag}n
 ld a,[{x}]
 ld x,a
 ld a,p
 ld (r7|0),a
 ld a,[{y}]
 ld x,a
 ld a,p
 bra {tag}m
{tag}n:
 ld a,[{x}]
 ld x,a
 ld a,p
{big} ld (r7|0),a
 ld a,[{y}]
 ld x,a
 ld a,p
{big}{tag}m:
 neg
 add a,#{HOR}
 cmp a,#1000
 bra.n {tag}1
 ld a,#1000
{tag}1:
 cmp a,#-1000
 bra.p {tag}2
 ld a,#-1000
{tag}2:
 ld (r7|1),a
 ld a,(r7|0)
 add a,#{W // 2}
 cmp a,#4000
 bra.n {tag}3
 ld a,#4000
{tag}3:
 cmp a,#-4000
 bra.p {tag}4
 ld a,#-4000
{tag}4:
''' + fin


def names(): return '\n'.join(f'.equ {k}, {v}' for k, v in R0.items()) + f'\n.equ VTX, {VTX}\n.equ B1, 256\n' + '\n'.join(f'.equ {k}, {v}' for k, v in R1.items())


def program(colours):
    s = names() + f'''
 bra init
 .org 0x408
 .dw 0x4F48,0x4D50        ; "OHMP": how emulators recognise an SVP cartridge
 .org 0x430
init:
 ld st,#0x60
 ld pmc,#{IMAGE + OVER}
 ld pmc,#0x800
 ld -,pm0
 ld pmc,#{IRAM_BASE + OVER}
 ld pmc,#0x81c
 ld pm4,-
 ld a,#{(ISIZE - OVER + 15) // 16}
 call copy16
main:
 ld pmc,#{JOB}
 ld pmc,#0x18
 ld -,pm4
wait:
 ld a,pm4
 and a,#0xffff
 bra.z wait
 ld pmc,#{JOB}
 ld pmc,#0x18
 ld pm4,-
 ld a,#0
 ld pm4,a
 ld pmc,#{PAR}
 ld pmc,#0x818
 ld -,pm4
 ld r0,#CAM
 .rept 12
 ld x,pm4
 ld (r0+!),x
 .endr
 ld r0,#BUFN
 .rept {NPAR}
 ld x,pm4
 ld (r0+!),x
 .endr
 ld a,#ROWT0
 ld [PTR],a
 ld a,[BUFN]
 and a,#0xffff
 bra.z buf0
 ld a,#ROWT1
 ld [PTR],a
buf0:
 ld x,#{OVA}
 call overlay
; ---- ground colour from row 64 down
 ld a,[PTR]
 add a,#64
 ld x,(a)
 ld pmc,x
 ld pmc,#0x818
 ld pm4,-
 ld a,[GND]
 add a,#PATA
 ld x,(a)
 ld a,[GND]
 add a,#PATB
 ld y,(a)
 ld a,#{7 * 1024 // 16}
 call ovfill
; ---- backdrop: 256 words of colour table, then one byte per word of picture
 ld a,[PTR]
 ld (r3|3),a
 ld a,[CBL]
 ld pmc,a
 ld a,[CBH]
 ld pmc,a
 ld -,pm0
 ld r4,#0
 ld a,#32
 call ovtable
 ld a,[BGL]
 ld pmc,a
 ld a,[BGH]
 ld pmc,a
 ld -,pm0
 ld a,#{BGROWS}
 ld [CNT],a
 ld a,#128
 ld [C128],a
 ld [YSH],a
 ld r1,#C128
 ld r2,#YSH
 ld r0,#LIST
 ld a,[SHIFT]
 and a,#0xffff
 bra.z bgstraight
 ld y,#8
 ld x,#0x000f
 sub a,#1
 and a,#0xffff
 bra.z bgm
 ld y,#128
 ld x,#0x00ff
 sub a,#1
 and a,#0xffff
 bra.z bgm
 ld y,#2048
 ld x,#0x0fff
bgm:
 ld (r3|0),x
 ld a,y
 ld [YSH],a
 .rept 7
 ld (r0+!),#SHH
 .endr
 ld x,#SHEVEN
 ld y,#NEXT4
 ld a,[ODD]
 and a,#0xffff
 bra.z bgr
 ld x,#SHODD
 ld y,#SHTAIL
 bra bgr
bgstraight:
 .rept 7
 ld (r0+!),#STL
 .endr
 ld x,#STEVEN
 ld y,#NEXT5
 ld a,[ODD]
 and a,#0xffff
 bra.z bgr
 ld x,#STODD
 ld y,#STTAIL
bgr:                      ; x = how a row starts, y = what follows its eighth round
 ld (r0+!),y
 ld a,x
 ld [ROWGO],a
 ld pc,a
; ---- corners: turn into camera space, project
verts:
 ld r4,#LISTR
 .rept 11
 ld (r4+!),#RUNR
 .endr
 ld (r4+!),#OUTR
 .rept 11
 ld (r4+!),#RUNL
 .endr
 ld (r4+!),#OUTL
 ld x,#{OVC}
 call overlay
 ld a,[NODEL]
 ld pmc,a
 ld a,[NODEH]
 ld pmc,a
 ld -,pm0
 ld a,pm0
 ld [NVT],a
 ld a,pm0
 ld [NP],a
 ld pmc,#{VTX}
 ld pmc,#0x818
 ld pm1,-
 bra vloop
 .iram
vloop:
 ld x,pm0                 ; where this corner is in the table of all corners
 ld pmc,x
 ld a,[VHI]
 ld pmc,a
 ld -,pm2
 ld r4,#DV
 ld a,pm2
 sub a,[CAM]
 ld (r4+!),a
 ld a,pm2
 sub a,[CAM+1]
 ld (r4+!),a
 ld a,pm2
 sub a,[CAM+2]
 ld (r4+!),a
 ld r0,#MAT
'''
    for v in ('ZC', 'XC', 'YC'): s += f''' ld r4,#DV
 mld (r4+!),(r0+!)
 mpya (r4+!),(r0+!)
 mpya (r4+!),(r0+!)
 add a,p
 ld [{v}+B1],a
'''
    s += f'''
 ld a,[ZC+B1]
 cmp a,#{NEAR}
 bra.p vfar
 ld pm1,a
 ld pm1,a
 bra vput
vfar:
''' + project('v', 'XC+B1', 'YC+B1', 'ZC+B1', ' ld pm1,a\n ld x,(r7|1)\n ld pm1,x\n') + f'''
vput:
 ld a,[ZC+B1]
 ld pm1,a
 ld a,[XC+B1]
 ld pm1,a
 ld a,[YC+B1]
 ld pm1,a
 ld pm1,a
 ld pm1,a
 ld pm1,a
 ld a,[NVT]
 sub a,#1
 ld [NVT],a
 and a,#0xffff
 bra.nz vloop
 bra vdone
 .rom
vdone:
; ---- polygons, far ones first
 ld a,[NP]
 add a,#1
 ld [NP],a
 bra nextpoly
 .iram
nextpoly:
 ld a,[NP]
 sub a,#1
 ld [NP],a
 and a,#0xffff
 bra.z finish
; 48 bits: corner 1 (10 bits), corner 4 (upper 6), corner 2 (10), corner 4 (lower 4), 0 0, corner 3 (10), colour (6)
 ld r1,#IDX
 ld y,#4096
'''
    for k in '012': s += f''' ld x,pm0
 ld (r7|{k}),x
 ld a,p
 and a,#0x1ff8
 add a,#VTX
 ld (r1+!),a
'''
    s += ''' ld a,(r7|0)
 and a,#63
 ld x,a
 ld y,#64
 ld a,p
 ld (r3|0),al
 ld a,(r7|1)
 and a,#60
 shl
 or a,(r3|0)
 add a,#VTX
 ld (r1+!),a
 ld a,(r7|2)
 and a,#63
 ld y,a
 add a,#PATA
 ld x,(a)
 ld a,x
 ld [COLA],a
 ld a,y
 add a,#PATB
 ld x,(a)
 ld a,x
 ld [COLB],a
 ld r0,#VX
 ld r1,#IDX
 ld r4,#VY
'''
    for k in range(4): s += f''' ld x,(r1+!)
 ld pmc,x
 ld pmc,#0x818
 ld -,pm1
 ld x,pm1
 ld (r0+!),x
 ld x,pm1
 ld (r4+!),x
 ld a,pm1
 sub a,#{NEAR}
 bra.n clip
'''
    s += outline(4, 'q') + ' .rom\n'
# ---- a polygon that reaches behind the camera: cut it at the near plane
    s += 'clip:\n'
    for k in range(4): s += f''' ld a,[IDX+{k}]
 add a,#2
 ld pmc,a
 ld pmc,#0x818
 ld -,pm1
 ld a,pm1
 ld [CZ+B1+{k}],a
 ld a,pm1
 ld [CX+B1+{k}],a
 ld a,pm1
 ld [CY+B1+{k}],a
'''
    s += ' ld r0,#VX\n ld r4,#VY\n'
    for k in range(4):
        j = (k + 1) % 4
        s += f'''
 ld a,[CZ+B1+{k}]
 sub a,#{NEAR}
 bra.n c{k}out
 ld a,[CX+B1+{k}]
 ld [PX],a
 ld a,[CY+B1+{k}]
 ld [PY],a
 ld a,[CZ+B1+{k}]
 ld [PZ],a
 call emit
 ld a,[CZ+B1+{j}]
 sub a,#{NEAR}
 bra.p c{k}end
{cut(k, j)} bra c{k}end
c{k}out:
 ld a,[CZ+B1+{j}]
 sub a,#{NEAR}
 bra.n c{k}end
{cut(j, k)}c{k}end:
'''
    s += f''' ld a,r0
 sub a,#VX+3
 bra.n nextpoly
pad:
 ld a,r0
 sub a,#VX+5
 bra.p padded
 ld a,[LX]
 ld (r0+!),a
 ld a,[LY]
 ld (r4+!),a
 bra pad
padded:
''' + outline(5, 'w') + f'''
; x = part, DD = whole -> y = x / DD, 1.0 = 32767
part:
 ld a,[DD]
 cmp a,#8191
 bra.n part0
 ld a,#8191
part0:
 cmp a,#128
 bra.n part1
 add a,#RC
 ld y,(a)
 ld a,p
 .rept 7
 shr
 .endr
 bra part2
part1:
 add a,#RC
 ld y,(a)
 ld a,p
 shr
part2:
 ld y,al
 ld a,y
 and a,#0xffff
 bra.p part3
 ld a,#0x7fff
part3:
 ld y,a
 ret
emit:
''' + project('m', 'PX', 'PY', 'PZ', ' ld (r0+!),a\n ld [LX],a\n ld a,(r7|1)\n ld (r4+!),a\n ld [LY],a\n ret\n') + f'''
; ---- rows
 .iram
spans:
 ld a,[COLA]
 ld (r3|0),a
 ld a,[COLB]
 ld (r3|1),a
 ld a,[MX]
 cmp a,#{H}
 bra.n sp0
 ld a,#{H}
sp0:
 add a,#4
 ld r0,a
 ld (r0),#0x7000          ; end mark
 ld a,[MN]
 and a,#0xffff
 bra.p sp1
 ld a,#0
sp1:
 ld x,a
 add a,#4
 ld r0,a
 ld r4,a
 ld a,x
 add a,[PTR]
 ld (r7|2),a
 ld a,x
 and a,#1
 and a,#0xffff
 bra.nz row1
''' + span(0) + span(1) + f'''
 .rept 64
 ld pm4,x
 .endr
FILLEND:
 ret
 .rom
; ---- the other cars, then tell the Genesis
finish:
 ld pmc,#{SPR}
 ld pmc,#0x818
 ld -,pm2
 ld a,pm2
 ld [NP],a
 and a,#0xffff
 bra.z alldone
 ld x,#{OVB}
 call overlay
 call cars
alldone:
 ld pmc,#{DONE}
 ld pmc,#0x18
 ld pm4,-
 ld a,#1
 ld pm4,a
 bra main
overlay:                  ; load the start of the internal memory from ROM word x
 ld pmc,x
 ld pmc,#0x800
 ld -,pm0
 ld pmc,#{IRAM_BASE}
 ld pmc,#0x81c
 ld pm4,-
 ld a,#{OVER // 16}
copy16:
 .rept 16
 ld x,pm0
 ld pm4,x
 .endr
 sub a,#1
 ld [CNT],a
 and a,#0xffff
 bra.nz copy16
 ret
 .rept 1024
 add a,p
 .endr
ADDEND:
 ret
''' + run('R') + run('L') + tables(colours)
    return s


def backdrop_code():
    """Every byte of the packed backdrop names one of 256 four-pixel words. Of each pair, L = low byte comes first, then H.
    Shifted rows combine two neighbours by multiplying; slots 1 and 2 hold the pixels still to come, slot 3 walks through the row table."""
    out = lambda t, u: f' ld a,p\n ld (r3|{t}),al\n and a,(r3|0)\n or a,(r3|{u})\n ld pm4,a\n'
    fetch = ' ld x,pm0\n ld r4,x\n ld y,(r1)\n ld r5,p\n ld y,(r2)\n'
    L, Hi = fetch + ' ld x,(r4)\n' + out(1, 2), ' ld x,(r5)\n' + out(2, 1)
    head = ' ld a,((r3|3))\n ld pmc,a\n ld pmc,#0x4018\n ld pm4,-\n ld r0,#LIST\n'
    sf = ' ld x,pm0\n ld r4,x\n ld r5,p\n'; sL, sH = sf + ' ld x,(r4)\n ld pm4,x\n', ' ld x,(r5)\n ld pm4,x\n'
    loop = lambda n: f' sub a,#1\n ld [CNT],a\n and a,#0xffff\n bra.nz {n}\n'
    return ('ovfill:\n' + ' ld pm4,x\n ld pm4,x\n ld pm4,y\n ld pm4,y\n' * 4 + loop('ovfill') + ' ret\novtable:\n' + ' ld x,pm0\n ld (r4+!),x\n' * 8 + loop('ovtable') + ' ret\n'
            + 'SHEVEN:\n' + head + fetch + ' ld x,(r4)\n ld a,p\n ld (r3|1),al\n'
            + 'SHH:\n' + Hi + 'SHL:\n' + L + (Hi + L) * 3 + ' ld pc,(r0+!)\n'
            + 'SHODD:\n' + head + fetch + ' ld x,(r5)\n ld a,p\n ld (r3|2),al\n bra SHL\n'
            + 'STEVEN:\n' + head + ' ld y,(r1)\nSTL:\n' + sL + 'STH:\n' + sH + (sL + sH) * 3 + ' ld pc,(r0+!)\n'
            + 'STODD:\n' + head + ' ld y,(r1)\n' + sf + ' bra STH\n'
            + 'STTAIL:\n' + sL + ' bra NEXT4\nSHTAIL:\n' + Hi + ' bra NEXT4\nNEXT5:\n ld -,pm0\nNEXT4:\n' + ' ld -,pm0\n' * 4
            + ' ld a,[CNT]\n' + loop('again') + ' bra verts\nagain:\n ld a,[ROWGO]\n ld pc,a\n')


def car_code():
    """Pictures of any width at any pixel position; colour 0 is see-through. The Genesis has already worked out all counts."""
    return f'''
cars:
 ld r0,#SL
 .rept {NCAR}
 ld x,pm2
 ld (r0+!),x
 .endr
 ld a,[SMASK]
 ld (r3|0),a
 ld a,[SPTR]
 ld (r3|1),a
 ld a,[SY]
 ld y,a
 ld r4,#LISTC
 ld a,[SROUND]
 ld (r4+!),a
 ld (r4+!),a
 ld (r4+!),a
 ld a,[SEXIT]
 ld (r4+!),a
carrow:
 ld a,[SL]
 ld pmc,a
 add a,[SW]
 ld [SL],a
 ld a,[SH]
 ld pmc,a
 ld -,pm0
 ld a,((r3|1))
 add a,[SOFF]
 ld pmc,a
 ld pmc,#0x4418
 ld pm4,-
 ld a,[SLIST]
 ld r5,a
 ld a,[SPRIME]
 and a,#0xffff
 bra.z carfresh
 ld x,pm0
 ld a,p
 ld (r3|2),al
 bra cargo
carfresh:
 ld (r3|2),a
cargo:
 ld a,[SENTRY]
 ld pc,a
CARSH:
 .rept 8
 ld x,pm0
 ld a,p
 and a,(r3|0)
 or a,(r3|2)
 ld pm4,a
 ld a,p
 ld (r3|2),al
 .endr
CARSHEND:
 ld pc,(r5+!)
CARST:
 .rept 8
 ld x,pm0
 ld pm4,x
 .endr
CARSTEND:
 ld pc,(r5+!)
CARFLUSH:
 ld a,(r3|2)
 ld pm4,a
CARNEXT:
 ld a,[SROWS]
 sub a,#1
 ld [SROWS],a
 and a,#0xffff
 bra.nz carrow
 ld a,[NP]
 sub a,#1
 ld [NP],a
 and a,#0xffff
 bra.nz cars
 ret
'''


def track_code(): return edge('R') + edge('L')


def build():
    colours = [int(x) for x in (Path(__file__).resolve().parent.parent / 'build/colours.txt').read_text().split()]
    # the pieces know each other's addresses: the loads always start at 0, so their labels can be found first
    import re
    labels = lambda t: {m: 0 for m in re.findall(r'^(\w+):', t, re.M)}
    main, A, B, C = program(colours), backdrop_code(), car_code(), track_code(); base = names() + '\n .org 0\n'
    far = dict(verts=0x7000, RC=0x7000, RT=0x7000, ADDEND=0x7000, STENDR=0x300, STENDL=0x300)      # not known yet, but of the same length
    pick = lambda t: {k: v for k, v in assemble(base + t, syms=far)[1].items() if k in re.findall(r'^(\w+):', t, re.M)}
    mem, syms = assemble(f' .iram\n .org {OVER}\n .rom\n' + main, syms=pick(A) | pick(B) | pick(C))
    ma, mb, mc = (assemble(base + t, syms={k: syms[k] for k in far})[0] for t in (A, B, C))
    size = lambda m: max(i for i in range(0x400) if m[i] is not None) + 1
    used = max(i for i, v in enumerate(mem) if v is not None) + 1; top = size(mem)
    assert max(map(size, (ma, mb, mc))) <= OVER and top <= ISIZE and used <= OVA, (size(ma), size(mb), size(mc), OVER, top, ISIZE, hex(used))
    w = lambda m, a, b: [v or 0 for v in m[a:b]]
    rom = w(mem, 0x400, used) + [0] * (OVA - used) + w(ma, 0, OVER) + w(mc, 0, OVER) + w(mb, 0, OVER) + w(mem, 0, ISIZE)
    syms['_sizes'] = (size(ma), size(mc), size(mb), top); syms['_used'] = used
    return np.array(rom, '>u2').tobytes(), syms


if __name__ == '__main__':
    b, s = build(); print('SVP program ends at word', hex(s['_used']), '- internal memory: backdrop %d, track %d, cars %d of %d,' % (*s['_sizes'][:3], OVER), 'all', s['_sizes'][3], 'of', ISIZE)
