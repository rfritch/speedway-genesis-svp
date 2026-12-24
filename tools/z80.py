"""Small Z80 assembler that counts cycles. Only the instructions the sound driver needs.

  .pad n      wait until exactly n cycles have passed since .start (or since the count set by .at); .pad! n leaves B alone
  .start      count from 0          .at n   count from n (behind a jump target)
  .org a      .db ...      .equ name, value      jumps cost the same whether taken or not ('jp' only)"""
import re

R = dict(b=0, c=1, d=2, e=3, h=4, l=5, a=7); RP = dict(bc=0, de=1, hl=2, sp=3); CC = dict(nz=0, z=1, nc=2, c=3)
ALU = dict(add=0, adc=1, sub=2, sbc=3, xor=5, cp=7, **{'and': 4, 'or': 6})


def wait(n, loop=True):
    """Bytes that take n cycles. Register A may change, with loop also B of the current set."""
    for k in ([0] + list(range(min(255, (n - 2) // 13), 0, -1)) if n > 40 and loop else [0]):
        if n > 40 and loop and not k: continue
        m = n - (2 + 13 * k if k else 0)            # ld b,k / djnz: 7 + 13 k - 5
        for sevens in range(0, 4):
            if m >= 7 * sevens and (m - 7 * sevens) % 4 == 0: return (bytes([6, k, 0x10, 0xFE]) if k else b'') + b'\x3E\x00' * sevens + bytes((m - 7 * sevens) // 4)
    raise ValueError(f'{n} cycles to fill')


def assemble(text, syms=None, size=0x2000):
    syms = dict(syms or {}); lines = [(i + 1, l.split(';')[0].strip()) for i, l in enumerate(text.splitlines())]

    def one(l, pc, final):
        def val(e, bits=16):
            try: v = int(eval(e, {}, syms))
            except NameError:
                if final: raise
                v = 0
            return v & ((1 << bits) - 1)
        w = lambda v: [v & 255, v >> 8]
        m = re.match(r"(\w+)\s*(.*)", l); op, a = m[1].lower(), [x.strip() for x in m[2].split(',')] if m[2] else []; d = a[0].lower() if a else ''; s = a[1].lower() if len(a) > 1 else ''
        simple = dict(nop=([0], 4), exx=([0xD9], 4), ret=([0xC9], 10), di=([0xF3], 4), ei=([0xFB], 4), ldi=([0xED, 0xA0], 16), rrca=([0x0F], 4), neg=([0xED, 0x44], 8), cpl=([0x2F], 4))
        if op in simple: return simple[op]
        if op == 'jp':
            if d == '(ix)': return [0xDD, 0xE9], 8
            if d in CC and s: return [0xC2 | CC[d] << 3] + w(val(a[1])), 10
            return [0xC3] + w(val(a[0])), 10
        if op == 'im': return [0xED, 0x56], 8
        if op in ('inc', 'dec'):
            k = op == 'dec'
            if d in R: return [4 | R[d] << 3 | k], 4
            if d == '(hl)': return [0x34 | k], 11
            if d in RP: return [(0x0B if k else 0x03) | RP[d] << 4], 6
        if op == 'srl': return [0xCB, 0x38 | R[d]], 8
        if op == 'set': return [0xCB, 0xC0 | int(d) << 3 | R[s]], 8
        if op == 'add' and d == 'hl': return [0x09 | RP[s] << 4], 11
        if op in ALU:
            t = s if s else d
            if s: assert d == 'a'
            if t in R: return [0x80 | ALU[op] << 3 | R[t]], 4
            if t == '(hl)': return [0x86 | ALU[op] << 3], 7
            if t in ('iyh', 'iyl'): return [0xFD, 0x84 | ALU[op] << 3 | (t == 'iyl')], 8
            return [0xC6 | ALU[op] << 3, val(a[-1], 8)], 7
        assert op == 'ld', 'unknown: ' + l
        if d in R and s in R: return [0x40 | R[d] << 3 | R[s]], 4
        if d in ('iyh', 'iyl') and s in 'abcde': return [0xFD, 0x64 | (d == 'iyl') << 3 | R[s]], 8
        if s in ('iyh', 'iyl') and d in 'abcde': return [0xFD, 0x44 | R[d] << 3 | (s == 'iyl')], 8
        if d in R and s == '(hl)': return [0x46 | R[d] << 3], 7
        if d == '(hl)' and s in R: return [0x70 | R[s]], 7
        if d == '(hl)': return [0x36, val(a[1], 8)], 10
        if d == 'a' and s == '(de)': return [0x1A], 7
        if d == 'ix': return [0xDD, 0x21] + w(val(a[1])), 14
        if d.startswith('('):
            if s == 'a': return [0x32] + w(val(a[0][1:-1])), 13
            if s == 'hl': return [0x22] + w(val(a[0][1:-1])), 16
        if s.startswith('('):
            if d == 'a': return [0x3A] + w(val(a[1][1:-1])), 13
            if d == 'hl': return [0x2A] + w(val(a[1][1:-1])), 16
            if d in RP: return [0xED, 0x4B | RP[d] << 4] + w(val(a[1][1:-1])), 20
        if d in R: return [0x06 | R[d] << 3, val(a[1], 8)], 7
        if d in RP: return [0x01 | RP[d] << 4] + w(val(a[1])), 10
        raise ValueError('unknown: ' + l)

    for final in (False, True):
        mem = bytearray(size); pc = t = top = 0
        for n, l in lines:
            try:
                m = re.match(r'(\w+):\s*(.*)', l)
                if m:
                    assert not final or syms[m[1]] == pc; assert final or m[1] not in syms, 'label twice'; syms[m[1]] = pc; l = m[2]
                if not l: continue
                if l.startswith('.equ'): k, v = l[4:].split(',', 1); syms[k.strip()] = int(eval(v, {}, syms)); continue
                if l.startswith('.org'): pc = int(eval(l[4:], {}, syms)); continue
                if l.startswith('.start'): t = 0; continue
                if l.startswith('.at'): t = int(eval(l[3:], {}, syms)); continue
                if l.startswith('.pad'): k = int(eval(l[4:].replace('!', ''), {}, syms)); b = wait(k - t, '!' not in l); t = k
                elif l.startswith('.db'): b = bytes(int(eval(x, {}, syms)) & 255 if final else 0 for x in l[3:].split(','))
                else: b, c = one(l, pc, final); t += c
                for x in b: assert pc < size; mem[pc] = x; pc += 1
                top = max(top, pc)
            except Exception as e: raise SystemExit(f'z80 line {n}: {l}\n  {type(e).__name__}: {e}')
    return bytes(mem), syms, top
