"""Small assembler for the SVP's Samsung SSP1601 chip. Destination first, as in Samsung's own syntax.

  ld a, x      ld x, (r0+)     ld (r4+!), a    ld y, #123     ld r0, #5     ld r1, a    ld a, r1
  ld a, [n]    ld [n], a       n = 0..255 first memory bank, 256..511 second
  ld x, (a)    program memory at A      ld x, ((r0))   program memory at (r0), which then counts up
  sub/cmp/add/and/or/eor a, <register | (rN) | ((rN)) | [n] | #n | rN>
  shr shl neg abs (also with a condition: shl.n)     bra label   bra.z / .nz / .n / .p label   call label   ret
  mld/mpya/mpys (rj), (ri)     .equ name, value    .org word    .dw values    .rept n ... .endr (\\@ = counter)   .align n   .iram / .rom
Registers: - x y a st stack pc p pm0 pm1 pm2 xst pm4 ext5 pmc al. r3 and r7 are written (r3|0) .. (r3|3)."""
import re, sys
from pathlib import Path
REG = {n: i for i, n in enumerate('- x y a st stack pc p pm0 pm1 pm2 xst pm4 ext5 pmc al'.split())}
ALU = dict(sub=1, cmp=3, add=4, eor=7, **{'and': 5, 'or': 6})
COND = {'': 0x000, 'z': 0x150, 'nz': 0x050, 'n': 0x170, 'p': 0x070}


def ptr(t):
    m = re.fullmatch(r'\(r([0-7])(\+!|\+|-|\|[0-3])?\)', t)
    if not m: return None
    r, mod = int(m[1]), m[2] or ''
    if r in (3, 7):
        assert mod.startswith('|'), 'r3/r7 need |0..|3: ' + t
        return r, int(mod[1])
    return r, {'': 0, '+!': 1, '-': 2, '+': 3}[mod]


def assemble(text, org=0x400, size=0x10000, syms=None):
    syms = dict(syms or {}); src = []

    def expand(lines, out):
        i = 0
        while i < len(lines):
            n, l = lines[i]; m = re.match(r'\s*\.rept\s+(.+)', l)
            if m:
                depth, j = 1, i + 1
                while depth:
                    if re.match(r'\s*\.rept\b', lines[j][1]): depth += 1
                    if re.match(r'\s*\.endr\b', lines[j][1]): depth -= 1
                    j += 1
                for k in range(int(eval(m[1], {}, syms))): expand([(a, b.replace('\\@', str(k))) for a, b in lines[i + 1:j - 1]], out)
                i = j; continue
            m = re.match(r'\s*\.equ\s+(\w+)\s*,\s*(.+)', l)
            if m: syms[m[1]] = int(eval(m[2], {}, syms))
            else: out.append((n, l))
            i += 1
    expand([(i + 1, l.split(';')[0].rstrip()) for i, l in enumerate(text.splitlines())], src)

    def one(l, pc, final):
        def val(e):
            try: return int(eval(e, {'pc': pc}, syms))
            except NameError:
                if final: raise
                return 0x7777
        m = re.match(r'(\w+)(?:\.(\w+))?\s*(.*)', l); op, c, rest = m[1].lower(), (m[2] or '').lower(), m[3].strip()
        a = [x.strip() for x in rest.split(',')] if rest else []; al = [x.lower().replace(' ', '') for x in a]
        rn = lambda t: int(t[1]) if re.fullmatch(r'r[0-7]', t) else None
        J = lambda r: (r & 3) | ((r & 4) << 6)
        if op == 'nop': return [0]
        if op == 'ret': return [0x0065]
        if op in ('call', 'bra'): return [(0x4800 if op == 'call' else 0x4C00) | COND[c], val(a[0]) & 0xffff]
        if op in ('shr', 'shl', 'neg', 'abs'): return [0x9000 | COND[c] | dict(shr=2, shl=3, neg=6, abs=7)[op]]
        if op in ('mld', 'mpya', 'mpys'):
            j, mj = ptr(al[0]); i, mi = ptr(al[1]); assert j >= 4 > i
            return [dict(mld=0xB700, mpya=0x9700, mpys=0x3700)[op] | mj << 6 | (j & 3) << 4 | mi << 2 | i]
        d, s = al
        if op in ALU:
            assert d == 'a'; o = ALU[op] << 13
            if s in REG: return [o | REG[s]]
            if s.startswith('#'):
                if re.fullmatch(r'\d+|0x[0-9a-f]+', s[1:]) and int(s[1:], 0) < 256: return [o | 0x1800 | int(s[1:], 0)]
                return [o | 0x0800, val(a[1][1:]) & 0xffff]
            if s.startswith('['): return [o | 0x0600 | val(a[1][1:-1]) & 0x1ff]
            if s.startswith('(('): r, m_ = ptr(s[1:-1]); return [o | 0x0A00 | J(r) | m_ << 2]
            if ptr(s): r, m_ = ptr(s); return [o | 0x0200 | J(r) | m_ << 2]
            return [o | 0x1200 | J(rn(s))]
        assert op == 'ld', 'unknown operation ' + op
        if s.startswith('#'):
            v = val(a[1][1:])
            if rn(d) is not None: return [0x1800 | rn(d) << 8 | v & 0xff]
            if ptr(d): r, m_ = ptr(d); return [0x0C00 | J(r) | m_ << 2, v & 0xffff]
            return [0x0800 | REG[d] << 4, v & 0xffff]
        if d.startswith('['): assert s == 'a'; return [0x0E00 | val(a[0][1:-1]) & 0x1ff]
        if s.startswith('['): assert d == 'a'; return [0x0600 | val(a[1][1:-1]) & 0x1ff]
        if s == '(a)': return [0x4A00 | REG[d] << 4]
        if s.startswith('(('): r, m_ = ptr(s[1:-1]); return [0x0A00 | J(r) | REG[d] << 4 | m_ << 2]
        if ptr(d): r, m_ = ptr(d); return [0x0400 | J(r) | REG[s] << 4 | m_ << 2]
        if ptr(s): r, m_ = ptr(s); return [0x0200 | J(r) | REG[d] << 4 | m_ << 2]
        if rn(d) is not None: return [0x1400 | J(rn(d)) | REG[s] << 4]
        if rn(s) is not None: return [0x1200 | J(rn(s)) | REG[d] << 4]
        return [REG[d] << 4 | REG[s]]

    for final in (False, True):
        mem = [None] * size; pc = org; other = 0
        for n, l in src:
            try:
                m = re.match(r'\s*(\w+):\s*(.*)', l)
                while m:
                    if final: assert syms[m[1]] == pc, 'label moved ' + m[1]
                    else: assert m[1] not in syms, 'label twice ' + m[1]
                    syms[m[1]] = pc; l = m[2]; m = re.match(r'\s*(\w+):\s*(.*)', l)
                l = l.strip()
                if not l: continue
                if l in ('.iram', '.rom'):          # code that is copied to internal memory (address 0 up) and back
                    assert (l == '.iram') == (pc >= 0x400), 'already there'; pc, other = other, pc; continue
                if l.startswith('.org'): pc = int(eval(l[4:], {}, syms)); continue
                if l.startswith('.align'):
                    k = int(eval(l[6:], {}, syms)); pc += -pc % k; continue
                if l.startswith('.dw'): w = [int(eval(x, {'pc': pc}, syms)) & 0xffff if final else 0 for x in l[3:].split(',')]
                else: w = one(l, pc, final)
                for x in w:
                    assert mem[pc] is None, 'overlap'; mem[pc] = x; pc += 1
            except Exception as e: raise SystemExit(f'line {n}: {l}\n  {type(e).__name__}: {e}')
    return mem, syms
