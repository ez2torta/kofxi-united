# Copyright (C) 2026 LetramChi and contributors. AGPL-3.0, with the terms of NOTICE.md
"""Runs the game's own task system, from the linked module, as native code of this computer. It needs no file of the game.

    python3 wasm/link.py && python3 wasm/test.py        (needs wabt)
wasm2c turns the module into C; what the module asks from outside are stubs that stop the program with their name.
"""
import os
import re
import subprocess
import sys

from link import address
from probe import CLANG, OUT, ROOT

WABT = os.environ.get('WASM2C_RUNTIME', '/opt/homebrew/opt/wabt/share/wabt/wasm2c')
INCLUDE = os.environ.get('WABT_INCLUDE', '/opt/homebrew/opt/wabt/include')

HOST = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "ps2.h"

static w2c_ps2 game;

static unsigned word(unsigned at)
{
    unsigned v;
    memcpy(&v, w2c_ps2_memory(&game)->data + at, 4);
    return v;
}

#define SAY(what) printf("%%-32s tasks %%u, run in the last frame %%u, first heap block %%d\n", what, word(%(taken)#x), word(%(run)#x), (int)word(word(%(heap)#x) + 4))

int main(void)
{
    int i;

    wasm_rt_init();
    wasm2c_ps2_instantiate(&game, 0);
    w2c_ps2_tasks_clear(&game);
    SAY("tasks_clear()");
    memcpy(w2c_ps2_memory(&game)->data + 0x1000000, "test", 5);
    /* each task runs the game's task_end, by its address in the console: it ends itself */
    for (i = 0; i < 3; i++) w2c_ps2_task_start(&game, %(end)#x, 0x1000000, i, 64, 0);
    SAY("3 x task_start(task_end)");
    w2c_ps2_objects_run(&game);
    SAY("objects_run()");
    return word(%(taken)#x) != 0 || word(%(run)#x) != 3;
}
'''


def main():
    d = os.path.join(OUT, 'test')
    os.makedirs(d, exist_ok=True)
    subprocess.run(['wasm2c', os.path.join(OUT, 'ps2-linked.wasm'), '-n', 'ps2', '-o', os.path.join(d, 'ps2.c')], check=True)
    h = open(os.path.join(d, 'ps2.h')).read()
    stubs = ['#include <stdio.h>\n#include <stdlib.h>\n#include "ps2.h"\n']
    for ret, name, args in re.findall(r'^(\w+) (w2c_env_\w+)\(([^)]*)\);', h, re.M):
        params = ', '.join('%s a%d' % (t.strip(), i) for i, t in enumerate(args.split(',')))
        stubs.append('%s %s(%s) { fputs("not written here: %s\\n", stderr); exit(2); }\n' % (ret, name, params, name))
    open(os.path.join(d, 'stubs.c'), 'w').write(''.join(stubs))
    open(os.path.join(d, 'host.c'), 'w').write(HOST % {'taken': address('D_009B07D0'), 'run': address('D_0092F770'),
                                                      'heap': address('g_heap'), 'end': address('task_end')})
    exe = os.path.join(d, 'test')
    subprocess.run([CLANG, '-O1', '-w', '-I', d, '-I', WABT, '-I', INCLUDE, os.path.join(d, 'ps2.c'), os.path.join(d, 'host.c'),
                    os.path.join(d, 'stubs.c'), WABT + '/wasm-rt-impl.c', WABT + '/wasm-rt-mem-impl.c', '-o', exe], check=True)
    print('%d functions asked from outside, all stubs' % (len(stubs) - 1))
    subprocess.run(['file', '-b', exe])
    sys.exit(subprocess.run([exe]).returncode)


main()
