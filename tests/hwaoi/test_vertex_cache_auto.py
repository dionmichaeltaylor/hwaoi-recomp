"""Vertex cache: off unless set; auto is on only once the VRAM mirror left a pool in host memory for the budget."""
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


@unittest.skipUnless(compiler(), "a C compiler is required")
class VertexCacheAutoTests(unittest.TestCase):
    def run_case(self, setting, expect):
        module = (ROOT / "runtime/vk_vertex_cache.c").read_text(encoding="utf-8")
        active = function(module, "int vk_vertex_cache_active(void) {")
        head = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define VERTEX_MAX_RANGE (UINT64_C(64) << 20)
#define RT_KNOB_ON(mode) ((mode) == 2 ? rt_ab() : (mode))
static int cache_mode = -1, logs, ab_phase;
static uint64_t refused;
static const char *setting;
static const char *cfg_get(const char *k) { assert(!strcmp(k, "TOTK_VERTEX_CACHE")); return setting; }
static int rt_knob(const char *n, const char *d) { assert(!strcmp(n, "VERTEX_CACHE") && !strcmp(d, "0"));
    return !setting ? 0 : !strcmp(setting, "ab") ? 2 : strcmp(setting, "0") != 0; }
static int rt_ab(void) { return ab_phase; }
static uint64_t vk_mem_mirror_budget_refused(void) { return refused; }
static void rt_log(const char *f, ...) { (void)f; logs++; }
enum { CACHE_AUTO = 3 };
'''
        active = active.replace("enum { CACHE_AUTO = 3 };", "")
        main = r'''
int main(int argc, char **argv) {
    setting = argc > 1 && strcmp(argv[1], "unset") ? argv[1] : NULL;
    // Before any refusal, after one, and again (announced once).
    int a = vk_vertex_cache_active(); refused = 4655ull << 20; int b = vk_vertex_cache_active(); int c = vk_vertex_cache_active();
    ab_phase = 1; int d = vk_vertex_cache_active();
    printf("%d%d%d%d logs=%d\n", a, b, c, d, logs);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="hwaoi-vertex-auto-") as tmp:
            src = Path(tmp) / "fixture.c"
            src.write_text(head + active + main, encoding="utf-8")
            exe = Path(tmp) / ("fixture.exe" if os.name == "nt" else "fixture")
            built = subprocess.run([compiler(), "-O2", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(exe)],
                                   capture_output=True, text=True, timeout=60)
            self.assertEqual(built.returncode, 0, built.stderr)
            ran = subprocess.run([str(exe), setting], capture_output=True, text=True, timeout=30)
            self.assertEqual(ran.returncode, 0, ran.stderr)
            self.assertEqual(ran.stdout.strip(), expect)

    def test_default_is_off_and_auto_follows_the_mirror_refusal(self):
        self.run_case("unset", "0000 logs=0")
        self.run_case("auto", "0111 logs=1")

    def test_explicit_settings_ignore_the_refusal(self):
        self.run_case("0", "0000 logs=0")
        self.run_case("1", "1111 logs=0")
        self.run_case("ab", "0001 logs=0")   # A block, then B block


if __name__ == "__main__":
    unittest.main()
