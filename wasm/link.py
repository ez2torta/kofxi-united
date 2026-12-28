# Copyright (C) 2026 LetramChi and contributors. AGPL-3.0, with the terms of NOTICE.md
"""The C of the PlayStation 2 version as one wasm module, with the console's variables and functions at its addresses.

    python3 wasm/link.py          (after wasm/probe.py)
The memory of the module is the console's: 0 to 0x2020000 as port/src/image.c has it, and after it what the compiler adds.
wasm-ld cannot give a name an address, so it is done in LLVM's IR, file by file:
- a name of the console, wherever it is read, written or taken, is its address;
- a call by name stays a call by name;
- a call through a pointer asks port_lookup first, that turns a console address into the function.
"""
import concurrent.futures
import glob
import os
import re
import subprocess
import sys

from probe import BASE, CLANG, LD, OUT, ROOT, flags_of, sources_of

sys.path.insert(0, os.path.join(ROOT, 'ps2', 'tools'))
import names  # noqa: E402

DIR = os.path.join(OUT, 'linked')
END = 0x2020000
REF = re.compile(r'@"?([\w.$]+)"?')


def address(n):
    """as tools/portsyms.py has it"""
    b = n[5:] if n.startswith('game_') and not names.address(n) else n
    if re.search(r'__\d+$', b):
        return None
    a = names.address(b)
    if a and a >> 28 == 7:      # the scratchpad: port.h
        a = a & 0xFFFF | 0x2000000
    return a


def constant(m):
    a = address(m[1])
    return 'inttoptr (i32 %d to ptr)' % a if a else m[0]


def defines(ir):
    return {REF.search(l)[1] for l in ir.split('\n') if l.startswith('define ') and not re.match(r'define (internal|private)', l)}


def rewrite(ir, written):
    out, functions, missing, indirect = [], set(), set(), 0
    for l in ir.split('\n'):
        if l.startswith('define '):
            m = REF.search(l)
            if not re.match(r'define (internal|private)', l) and address(m[1]):
                functions.add(m[1])
        elif l.startswith('declare '):
            pass
        elif l.startswith('@'):
            m = re.match(r'@"?([\w.$]+)"? = (.*)', l)
            if address(m[1]) and not re.match(r'(internal|private)', m[2]):
                continue                                            # it is in the console's memory, from the player's file
            l = l[:l.index('=')] + REF.sub(constant, l[l.index('='):])
        elif l.startswith('  '):
            call = re.search(r'\bcall\b[^@]*?(%[\w.]+)\(', l)
            by_name = re.search(r'\bcall\b.*?(@"?[\w.$]+"?)\(', l)
            if call and (not by_name or call.start(1) < by_name.start(1)):
                new = '%%lookup.%d' % indirect
                out.append('  %s = call ptr @port_lookup(ptr %s)' % (new, call[1]))
                l = l[:call.start(1)] + new + l[call.end(1):]
                indirect += 1
                l = REF.sub(constant, l)
            elif by_name and address(by_name[1].strip('@"')) and by_name[1].strip('@"') not in written:
                # not in the game's C: the port puts it at its address
                n = by_name[1].strip('@"')
                missing.add(n)
                new = '%%lookup.%d' % indirect
                out.append('  %s = call ptr @port_lookup(ptr inttoptr (i32 %d to ptr))' % (new, address(n)))
                l = l[:by_name.start(1)] + new + REF.sub(constant, l[by_name.end(1):])
                indirect += 1
            elif by_name:
                l = l[:by_name.end()] + REF.sub(constant, l[by_name.end():])
            else:
                l = REF.sub(constant, l)
        out.append(l)
    if indirect:
        out.append('declare ptr @port_lookup(ptr)')
    return '\n'.join(out), functions, indirect, missing


def front(src):
    ps2 = os.path.join(ROOT, 'ps2')       # what is not the game's (wasm/shim.c) is found from there too
    return subprocess.run([CLANG] + BASE + flags_of('ps2') + ['-S', '-emit-llvm', src, '-o', '-'], cwd=ps2, capture_output=True,
                          text=True, check=True).stdout


def back(src, ir, written):
    ir, functions, indirect, missing = rewrite(ir, written)
    ll = os.path.join(DIR, os.path.basename(src)[:-2] + '.ll')
    open(ll, 'w').write(ir)
    obj = ll[:-3] + '.o'
    subprocess.run([CLANG, '--target=wasm32', '-O1', '-Wno-override-module', '-c', ll, '-o', obj], check=True)
    return obj, functions, indirect, missing


def lookup(functions):
    """the table of port_lookup, in the order of the addresses"""
    c = os.path.join(DIR, 'lookup.c')
    at = sorted((address(n), n) for n in functions)
    with open(c, 'w') as f:
        f.writelines('extern void %s(void);\n' % n for _, n in at)
        f.write('static const struct { unsigned at; void (*code)(void); } T[] = {\n')
        f.writelines('    { 0x%X, %s },\n' % x for x in at)
        f.write('};\n')
        f.write('''/* below 0x100000 it is a pointer of the module's own, not one of the console */
void *port_lookup(void *p)
{
    unsigned at = (unsigned)p;
    int a = 0, b = sizeof T / sizeof *T - 1;

    if (at < 0x100000) return p;
    while (a <= b) {
        int m = (a + b) / 2;
        if (T[m].at == at) return (void *)T[m].code;
        if (T[m].at < at) a = m + 1; else b = m - 1;
    }
    __builtin_trap();
}
''')
    subprocess.run([CLANG, '--target=wasm32', '-O1', '-w', '-fno-builtin', '-c', c, '-o', c[:-2] + '.o'], check=True)
    return c[:-2] + '.o'


def main():
    os.makedirs(DIR, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        sources = sources_of('ps2') + [os.path.join(ROOT, 'wasm', 'shim.c')]
        irs = list(pool.map(front, sources))
        written = set().union(*map(defines, irs))
        done = list(pool.map(back, sources, irs, [written] * len(irs)))
    functions = set().union(*(d[1] for d in done))
    objects = [d[0] for d in done] + [lookup(functions)]
    wasm = os.path.join(OUT, 'ps2-linked.wasm')
    r = subprocess.run([LD, '--no-entry', '--export-all', '--allow-undefined', '--error-limit=0', '--global-base=%d' % END,
                        '--no-stack-first', '-z', 'stack-size=8388608', '-o', wasm] + objects, capture_output=True, text=True)
    open(os.path.join(OUT, 'ps2-linked.log'), 'w').write(r.stderr)
    missing = set().union(*(d[3] for d in done))
    print('%d functions of the C with an address; %d of the console that the C calls and the port has to give; %d calls through port_lookup'
          % (len(functions), len(missing), sum(d[2] for d in done)))
    print('%d signature warnings (those calls trap), %d errors' % (r.stderr.count('warning: function signature'), r.stderr.count('error:')))
    print(''.join(l + '\n' for l in r.stderr.split('\n') if 'error' in l)[:2000], end='')
    print('link', 'fails' if r.returncode else 'ok: %s, %d KB' % (os.path.relpath(wasm, ROOT), os.path.getsize(wasm) // 1024))
    sys.exit(r.returncode)


if __name__ == '__main__':
    main()
