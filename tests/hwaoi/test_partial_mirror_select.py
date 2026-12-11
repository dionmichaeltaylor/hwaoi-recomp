"""Partial VRAM mirror: region spans, the usable check and the hottest-first pick (vk_memory.c), on the CPU."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
from nvn2_compute_c0_test import function


def compiler():
    tools = Path(os.environ.get("HWAOI_TOOLS", "F:") + "/llvm-mingw/bin/clang.exe")
    if os.name == "nt" and tools.is_file():
        return str(tools)
    return os.environ.get("CC") or shutil.which("clang") or shutil.which("gcc")


HEAD = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define PART_SHIFT 21
#define PART_BYTES (1ull << PART_SHIFT)
#define PART_MIN_HEAT 16
#define PART_QUIET 8
typedef struct { void **preg; uint32_t *pstale; uint32_t pn; } PoolRec;
'''

MAIN = r'''
static uint32_t heat[64], stale[64];
static uint8_t res[64];
static int ref_pick(uint32_t n, uint32_t sub, uint32_t *out, int max) {   // sort all candidates, take the first max
    uint32_t c[64]; int k = 0;
    for (uint32_t j = 0; j < n; j++)
        if (!res[j] && heat[j] >= PART_MIN_HEAT && !(stale[j] && sub - stale[j] < PART_QUIET)) c[k++] = j;
    for (int i = 1; i < k; i++)
        for (int m = i; m > 0 && heat[c[m - 1]] < heat[c[m]]; m--) { uint32_t t = c[m]; c[m] = c[m - 1]; c[m - 1] = t; }
    if (k > max) k = max;
    memcpy(out, c, sizeof *out * (size_t)k);
    return k;
}
int main(void) {
    uint32_t a, b;
    part_span(0, 1, &a, &b); assert(a == 0 && b == 0);
    part_span(PART_BYTES - 1, 2, &a, &b); assert(a == 0 && b == 1);
    part_span(3 * PART_BYTES, PART_BYTES, &a, &b); assert(a == 3 && b == 3);
    part_span(5 * PART_BYTES + 7, 64ull << 20, &a, &b); assert(a == 5 && b == 37);

    static int mem;
    void *preg[8] = {0};
    uint32_t pst[8] = {0};
    PoolRec r = {preg, pst, 8};
    assert(!part_usable(&r, 0, 16));
    preg[1] = preg[2] = &mem;
    assert(part_usable(&r, PART_BYTES, PART_BYTES));
    assert(part_usable(&r, PART_BYTES + 100, PART_BYTES));        // regions 1 and 2
    assert(!part_usable(&r, PART_BYTES - 1, 2));                    // touches region 0
    assert(!part_usable(&r, 2 * PART_BYTES, PART_BYTES + 1));       // touches region 3
    assert(!part_usable(&r, 7 * PART_BYTES, 2 * PART_BYTES));       // runs past the last region
    pst[2] = 5;
    assert(part_usable(&r, PART_BYTES, PART_BYTES) && !part_usable(&r, PART_BYTES, PART_BYTES + 1));

    srand(7);
    for (int t = 0; t < 20000; t++) {
        uint32_t n = 1 + (uint32_t)rand() % 64, sub = 100 + (uint32_t)rand() % 50;
        for (uint32_t j = 0; j < n; j++) {
            heat[j] = (uint32_t)rand() % 40; res[j] = rand() % 4 == 0;
            stale[j] = rand() % 5 == 0 ? sub - (uint32_t)rand() % 16 : 0;
        }
        int max = (int)(rand() % 9);
        uint32_t got[16], want[16];
        int k = part_pick(heat, stale, res, n, sub, got, max), w = ref_pick(n, sub, want, max);
        assert(k == w);
        for (int i = 0; i < k; i++) {
            assert(heat[got[i]] == heat[want[i]]);                  // same heats in the same order (ties may differ)
            assert(!res[got[i]] && heat[got[i]] >= PART_MIN_HEAT);
            assert(!(stale[got[i]] && sub - stale[got[i]] < PART_QUIET));
            for (int m = 0; m < i; m++) assert(got[m] != got[i]);
        }
    }
    puts("ok");
    return 0;
}
'''


@unittest.skipUnless(compiler(), "a C compiler is required")
class PartialMirrorSelectTests(unittest.TestCase):
    def test_spans_usable_and_pick(self):
        module = (ROOT / "runtime/vk_memory.c").read_text(encoding="utf-8")
        parts = [function(module, "static void part_span("), function(module, "static int part_usable("),
                 function(module, "static int part_pick(")]
        with tempfile.TemporaryDirectory(prefix="hwaoi-partial-") as tmp:
            src = Path(tmp) / "fixture.c"
            src.write_text(HEAD + "\n".join(parts) + MAIN, encoding="utf-8")
            exe = Path(tmp) / ("fixture.exe" if os.name == "nt" else "fixture")
            for opt in ("-O0", "-O2"):
                built = subprocess.run([compiler(), opt, "-Wall", "-Wextra", "-Werror", str(src), "-o", str(exe)],
                                       capture_output=True, text=True, timeout=60)
                self.assertEqual(built.returncode, 0, built.stderr)
                ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
                self.assertEqual(ran.returncode, 0, ran.stderr)
                self.assertEqual(ran.stdout.strip(), "ok")


if __name__ == "__main__":
    unittest.main()
