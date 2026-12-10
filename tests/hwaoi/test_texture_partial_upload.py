"""Partial texture re-uploads: the written pages' rows cover every written byte and band copies equal the full copy."""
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
class PartialUploadTests(unittest.TestCase):
    def test_bands_cover_written_bytes_and_match_full_copy(self):
        texture = (ROOT / "runtime/vk_texture.c").read_text(encoding="utf-8")
        bands = function(texture, "static int changed_bands(")
        deswizzle = (ROOT / "runtime/tex_deswizzle.c").read_text(encoding="utf-8")
        gob = function(deswizzle, "static uint32_t gob_off(")
        offset = function(deswizzle, "uint64_t nvn_bl_offset(")
        copy = function(deswizzle, "void tex_bl_copy(")
        source = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
''' + gob + "\n" + offset + "\n" + copy + "\n" + bands + r'''
static uint64_t rng = 0x9e3779b97f4a7c15ull;
static uint32_t next(void) { rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17; return (uint32_t)rng; }

// One block-linear level at addr (lvl bytes into the texture): marked pages -> bands -> band copies.
static void bl_case(uint64_t addr, uint32_t row_bytes, uint32_t rows, unsigned th, int density) {
    uint32_t band_rows = 8u << th;
    uint64_t band_bytes = (uint64_t)(row_bytes + 63) / 64 * (512ull << th);
    uint64_t level = (rows + band_rows - 1) / band_rows * band_bytes;
    uint64_t npages = ((addr + level + 0xfff) >> 12) - (addr >> 12);
    uint8_t *bits = calloc(npages, 1), *bl = malloc(level), *full = malloc((size_t)row_bytes * rows),
            *part = malloc((size_t)row_bytes * rows), *need = calloc(rows, 1);
    for (uint64_t i = 0; i < level; i++) bl[i] = (uint8_t)next();
    for (uint64_t i = 0; i < npages; i++) bits[i] = next() % 100 < (uint32_t)density;
    // Every row that holds a byte of a marked page, by the forward layout.
    for (uint32_t y = 0; y < rows; y++)
        for (uint32_t x = 0; x < row_bytes; x++) {
            uint64_t a = addr + nvn_bl_offset(x, y, 0, row_bytes, rows, th, 0);
            if (bits[(a >> 12) - (addr >> 12)]) need[y] = 1;
        }
    uint32_t y0[64], y1[64];
    int n = changed_bands(addr, 0, band_bytes, band_rows, rows, bits, npages, y0, y1, 64);
    if (n < 0) { free(bits), free(bl), free(full), free(part), free(need); return; }   // too many: the caller uploads all
    for (int i = 0; i < n; i++) {
        assert(y0[i] < y1[i] && y1[i] <= rows && y0[i] % band_rows == 0);
        if (i) assert(y0[i] > y1[i - 1]);   // ascending and merged
    }
    for (uint32_t y = 0; y < rows; y++) {
        int in = 0;
        for (int i = 0; i < n; i++) in |= y >= y0[i] && y < y1[i];
        if (need[y]) assert(in);
    }
    tex_bl_copy(bl, full, row_bytes, row_bytes, rows, 1, th, 0, 1);
    memset(part, 0xa5, (size_t)row_bytes * rows);
    for (int i = 0; i < n; i++)
        tex_bl_copy(bl + (uint64_t)(y0[i] / band_rows) * band_bytes, part + (size_t)y0[i] * row_bytes, row_bytes,
                    row_bytes, y1[i] - y0[i], 1, th, 0, 1);
    for (int i = 0; i < n; i++)
        assert(!memcmp(part + (size_t)y0[i] * row_bytes, full + (size_t)y0[i] * row_bytes, (size_t)(y1[i] - y0[i]) * row_bytes));
    free(bits), free(bl), free(full), free(part), free(need);
}

int main(void) {
    // Shapes: RGBA8 1280x1280 (the field's 6.25 MiB texture), a narrow one, a partial last GOB, odd row counts.
    const uint32_t shapes[][2] = {{5120, 1280}, {256, 64}, {5120, 720}, {1000, 333}, {64, 8}, {4100, 97}};
    for (unsigned s = 0; s < sizeof shapes / sizeof *shapes; s++)
        for (unsigned th = 0; th <= 5; th++)
            for (int density = 0; density <= 30; density += 3)
                for (int k = 0; k < 3; k++)
                    bl_case(0x2000000ull + (uint64_t)k * 0x1000 + (k == 2 ? 0x200 : 0), shapes[s][0], shapes[s][1], th, density);
    // Linear: one row per band of stride bytes; pages past the level or before addr mark nothing.
    uint8_t bits[8] = {0, 1, 0, 0, 0, 0, 0, 1};
    uint32_t y0[8], y1[8];
    int n = changed_bands(0x10800, 0, 1024, 1, 20, bits, 8, y0, y1, 8);
    assert(n == 1 && y0[0] == 2 && y1[0] == 6);   // page 0x11000..0x12000 -> bytes 0x800..0x1800 -> rows 2..5
    uint8_t all[4] = {1, 1, 1, 1};
    assert(changed_bands(0, 0, 1024, 1, 16, all, 4, y0, y1, 8) == 1 && y0[0] == 0 && y1[0] == 16);
    uint8_t sparse[16] = {1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0};
    assert(changed_bands(0, 0, 4096, 1, 16, sparse, 16, y0, y1, 4) == -1);   // more ranges than allowed
    assert(changed_bands(0, 0, 0, 1, 16, sparse, 16, y0, y1, 4) == -1);
    puts("partial upload bands passed");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix="hwaoi-partial-upload-") as tmp:
            folder = Path(tmp)
            src = folder / "fixture.c"
            src.write_text(source, encoding="utf-8")
            for opt in ("-O0", "-O2"):
                exe = folder / ("fixture.exe" if os.name == "nt" else "fixture")
                built = subprocess.run([compiler(), opt, "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                                        str(src), "-o", str(exe)], capture_output=True, text=True, timeout=60)
                self.assertEqual(built.returncode, 0, built.stderr)
                ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=120)
                self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
                self.assertIn("partial upload bands passed", ran.stdout)


if __name__ == "__main__":
    unittest.main()
