# Copyright (C) 2026 LetramChi and contributors. AGPL-3.0, with the terms of NOTICE.md
"""Probe: does the C of the two games compile and link for wasm32?  It builds nothing that runs.

    python3 wasm/probe.py          (needs Homebrew's llvm, lld and wasi-libc, and no file of the games)
"""
import collections
import concurrent.futures
import glob
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'wasm', 'build')
CLANG = os.environ.get('CLANG', '/opt/homebrew/opt/llvm/bin/clang')
LD = os.environ.get('WASM_LD', '/opt/homebrew/opt/lld/bin/wasm-ld')
BASE = ['--target=wasm32', '-O1', '-std=gnu89', '-w', '-fno-builtin', '-fno-strict-aliasing', '-fwrapv', '-DKOFXI_PORT',
        # errors for clang, warnings for gcc
        '-Wno-incompatible-function-pointer-types', '-Wno-incompatible-pointer-types', '-Wno-int-conversion', '-Wno-return-mismatch']
OWN = 'abs printf sprintf vsprintf memcpy memset strcmp strcpy strncpy rand sqrtf atanf main'.split()


def compile_all(name, sources, flags, cwd):
    os.makedirs(os.path.join(OUT, name), exist_ok=True)

    def one(src):
        obj = os.path.join(OUT, name, os.path.basename(src)[:-2] + '.o')
        r = subprocess.run([CLANG] + BASE + flags + ['-c', src, '-o', obj], cwd=cwd, capture_output=True, text=True)
        return src, obj, r.returncode, r.stderr

    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        done = list(pool.map(one, sources))
    bad = [d for d in done if d[2]]
    print('== %s: %d of %d files compile' % (name, len(done) - len(bad), len(done)))
    kinds = collections.Counter()
    with open(os.path.join(OUT, name + '-compile.log'), 'w') as log:
        for src, _, _, err in bad:
            log.write(err)
            for m in re.findall(r'error: (.*)', err):
                kinds[re.sub(r"'[^']*'", "'X'", m)] += 1
    for k, n in kinds.most_common(12):
        print('   %4d  %s' % (n, k))
    return [d[1] for d in done if not d[2]]


def link(name, objects):
    r = subprocess.run([LD, '--no-entry', '--export-all', '--unresolved-symbols=ignore-all', '--import-undefined',
                        '--error-limit=0', '-o', os.path.join(OUT, name + '.wasm')] + objects, capture_output=True, text=True)
    open(os.path.join(OUT, name + '-link.log'), 'w').write(r.stderr)
    mismatch = set(re.findall(r'function signature mismatch: (\S+)', r.stderr))
    other = collections.Counter(re.sub(r':.*', '', m) for m in re.findall(r'error: (.*)', r.stderr))
    print('== %s: link %s; %d functions called with a signature that is not theirs' % (name, 'fails' if r.returncode else 'ok', len(mismatch)))
    for k, n in other.most_common(8):
        print('   %4d  %s' % (n, k))


def sources_of(game):
    d = os.path.join(ROOT, game)
    if game == 'ps2':
        return sorted(glob.glob(d + '/build/port/src/*.c'))
    order = open(d + '/config/order.txt').read().split()
    return [d + '/src/game/%s.c' % n for n in order if n not in ('dbgflags', 'dbgbank', 'dbgmem', 'dbgwin')]


def flags_of(game):
    if game == 'ps2':
        return ['-Dlong=long long', '-Iinclude'] + ['-D%s=game_%s' % (f, f) for f in OWN]
    sysroot = os.environ.get('WASI_SYSROOT', '/opt/homebrew/opt/wasi-libc/share/wasi-sysroot')
    return ['--target=wasm32-wasip1', '-isystem', sysroot + '/include/wasm32-wasip1', '-fsingle-precision-constant',
            '-ffp-contract=off', '-Isrc/include', '-Iport/include', '-include', 'port.h', '-Dmain=kof_main']


def main():
    ps2 = os.path.join(ROOT, 'ps2')
    subprocess.run(['python3', 'tools/portprep.py', 'build/port/src'], cwd=ps2, check=True, stdout=subprocess.DEVNULL)
    for f in sources_of('ps2'):       # gcc takes `extern s32 f(arg0);`, clang does not
        old = open(f).read()
        new = re.sub(r'^(extern \w+ \w+)\((?:id|arg\d)\);', r'\1();', old, flags=re.M)
        if new != old:
            open(f, 'w').write(new)
    for game in ('ps2', 'arcade'):
        link(game, compile_all(game, sources_of(game), flags_of(game), os.path.join(ROOT, game)))


if __name__ == '__main__':
    main()
