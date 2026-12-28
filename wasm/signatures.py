# Copyright (C) 2026 LetramChi and contributors. AGPL-3.0, with the terms of NOTICE.md
"""Where the C of a game disagrees with itself: wasm traps on a call with another signature than the function's.

    python3 wasm/probe.py && python3 wasm/signatures.py
It reads LLVM's IR of each file, made with the same flags. Calls through pointers are only counted: what they reach is
known when the game runs.
"""
import collections
import glob
import os
import re
import subprocess

from probe import BASE, CLANG, OUT, ROOT, flags_of, sources_of

TYPE = {'ptr': 'i32', 'i1': 'i32', 'i8': 'i32', 'i16': 'i32', 'i32': 'i32', 'i64': 'i64', 'float': 'f32', 'double': 'f64', 'void': '-'}
NAME = r'@"?([\w.$]+)"?'
SKIP = {'private', 'internal', 'dso_local', 'hidden', 'weak', 'linkonce_odr', 'noundef', 'signext', 'zeroext', 'inreg', 'noalias', 'nonnull', 'tail', 'musttail', 'notail'}


def inside(s, at):
    """What is between the parenthesis at `at` and its match, split at the commas of that level."""
    depth, part, parts = 0, '', []
    for c in s[at:]:
        if c in '([{<':
            depth += 1
            if depth == 1:
                continue
        elif c in ')]}>':
            depth -= 1
            if not depth:
                break
        if c == ',' and depth == 1:
            parts.append(part)
            part = ''
        else:
            part += c
    return [p.split()[0] for p in parts + [part] if p.strip()]


def result(words):
    w = [x for x in words.split() if x not in SKIP and '(' not in x]
    return TYPE.get(w[-1], w[-1]) if w else '?'


def signature(ret, args):
    return '(%s) -> %s' % (', '.join(TYPE.get(a, a) for a in args), ret)


def main():
    for game in ('ps2', 'arcade'):
        cwd = os.path.join(ROOT, game)
        defined, calls, declared, indirect = {}, collections.defaultdict(set), collections.defaultdict(set), 0
        used, pending = set(), []
        for src in sources_of(game):
            ir = subprocess.run([CLANG] + BASE + flags_of(game) + ['-S', '-emit-llvm', src, '-o', '-'], cwd=cwd, capture_output=True,
                                text=True, check=True).stdout
            file = os.path.basename(src)
            body = []                                       # the lines of the function being read
            for l in ir.split('\n'):
                if l == '}':
                    body = []
                body.append(l)
                if l.startswith('define '):
                    body = [l]
                    m = re.search(NAME + r'\(', l)
                    if not re.match(r'define (internal|private)', l):
                        defined[m[1]] = (signature(result(l[7:m.start()]), inside(l, m.end() - 1)), file)
                elif l.startswith('@'):
                    m = re.match(NAME + r' = (.*)', l)
                    if m[2].startswith('external'):
                        declared[m[1]].add(file)
                elif re.search(r'\bcall\b', l) and l.startswith('  '):
                    m = re.search(r'\bcall (.*?)' + NAME + r'\(', l)
                    if not m:
                        indirect += bool(re.search(r'\bcall\b[^@]*%[\w.]+\(', l))
                    elif not m[2].startswith('llvm.'):
                        r = re.match(r'\s+(%[\w.]+) =', l)          # is what it gives used?  Looked for further down
                        calls[m[2]].add((signature(result(m[1]), inside(l, m.end() - 1)), file))
                        if r:
                            pending.append((m[2], file, r[1], body, len(body)))
        for name, file, reg, body, at in pending:          # by now each body is whole
            if re.search(re.escape(reg) + r'(?![\w.])', '\n'.join(body[at:])):
                used.add((name, file))
        how = collections.Counter()
        wrong = {n: sorted(s for s in calls[n] if s[0] != defined[n][0]) for n in calls if n in defined}
        wrong = {n: s for n, s in wrong.items() if s}
        for n, s in wrong.items():
            args, ret = defined[n][0].rsplit(' -> ', 1)
            if any(x.rsplit(' -> ', 1)[0] != args for x, _ in s):
                how['other arguments'] += 1
            elif any(x.rsplit(' -> ', 1)[1] not in ('-', ret) and (n, f) in used for x, f in s):
                how['a result that is used and is not there, or of another type'] += 1
            else:
                how['only a result that nobody uses'] += 1
        kinds = sorted(n for n in declared if n in defined)
        print('== %s: %d functions; %d of them are called otherwise than they are, from %d files; %d names are data here and a '
              'function there; %d calls through pointers' % (game, len(defined), len(wrong), len({f for s in wrong.values() for _, f in s}),
                                                             len(kinds), indirect))
        for k, v in how.most_common():
            print('   %4d  %s' % (v, k))
        with open(os.path.join(OUT, game + '-signatures.txt'), 'w') as out:
            for n, s in sorted(wrong.items()):
                out.write('%s  %s  %s\n' % (n, defined[n][1], defined[n][0]))
                out.writelines('    %s  %s\n' % x for x in s)
            out.writelines('data and function: %s  %s\n' % (n, ' '.join(sorted(declared[n]))) for n in kinds)


main()
