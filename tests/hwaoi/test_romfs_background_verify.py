"""RomFS first-open verification off the opening thread: opens return at once, every entry is hashed exactly once by the
worker, TOTK_ROMFS_VERIFY=sync keeps hashing on the opener, and an entry the worker already verified is not queued."""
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


@unittest.skipUnless(compiler() and os.name != "nt", "a C compiler and POSIX threads are required")
class BackgroundVerifyTests(unittest.TestCase):
    def build(self, folder):
        romfs = (ROOT / "runtime/romfs.c").read_text(encoding="utf-8")
        start = romfs.index("static PlatMutex vq_lock")
        globals_ = romfs[start:romfs.index("static void verify_worker(", start)]
        parts = [function(romfs, name) for name in (
            "static void verify_worker(", "static int verify_in_background(", "static int verify_queue(",
            "static void verify_on_open(")]
        head = r'''
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
typedef struct { pthread_mutex_t m; } PlatMutex;
typedef struct { pthread_cond_t c; } PlatCond;
#define PLAT_MUTEX_INIT {PTHREAD_MUTEX_INITIALIZER}
#define PLAT_COND_INIT {PTHREAD_COND_INITIALIZER}
#define PLAT_PRIO_BELOW_NORMAL -1
static void plat_mutex_lock(PlatMutex *m) { pthread_mutex_lock(&m->m); }
static void plat_mutex_unlock(PlatMutex *m) { pthread_mutex_unlock(&m->m); }
static void plat_cond_wait(PlatCond *c, PlatMutex *m) { pthread_cond_wait(&c->c, &m->m); }
static void plat_cond_signal(PlatCond *c) { pthread_cond_signal(&c->c); }
static void plat_thread_priority(int p) { (void)p; }
typedef void (*Fn)(void *);
static Fn spawned_fn;
static void *tramp(void *a) { spawned_fn(a); return NULL; }
static int spawns;
static int plat_thread_spawn(Fn fn, void *arg, const char *name, size_t stack) {
    (void)name, (void)stack; spawned_fn = fn; spawns++;
    pthread_t t; if (pthread_create(&t, NULL, tramp, arg)) return 0; pthread_detach(t); return 1; }
static const char *mode;
static const char *cfg_get(const char *k) { assert(!strcmp(k, "TOTK_ROMFS_VERIFY")); return mode; }
static void rt_log(const char *f, ...) { (void)f; }
static void need(int ok, const char *what) { if (!ok) { fprintf(stderr, "need %s\n", what); abort(); } }
#define N 40
static uint64_t file_count = N;
static uint8_t entry_verified[N];
static volatile int hashed[N];
static pthread_t opener;
static volatile int on_opener;   // hashes that ran on the opening thread
static void verify_entry(uint64_t i) {
    if (__atomic_load_n(&entry_verified[i], __ATOMIC_ACQUIRE)) return;
    usleep(2000);   // a slow hash
    __atomic_add_fetch(&hashed[i], 1, __ATOMIC_RELAXED);
    if (pthread_equal(pthread_self(), opener)) __atomic_add_fetch(&on_opener, 1, __ATOMIC_RELAXED);
    __atomic_store_n(&entry_verified[i], 1, __ATOMIC_RELEASE);
}
'''
        main = r'''
int main(int argc, char **argv) {
    mode = argc > 1 && argv[1][0] ? argv[1] : NULL;
    opener = pthread_self();
    entry_verified[7] = 1;   // remembered from an earlier run
    for (int round = 0; round < 3; round++)
        for (uint64_t i = 0; i < N; i++) verify_on_open(i);   // opens again while the first are still queued
    if (mode && !strcmp(mode, "sync")) {
        assert(on_opener == N - 1 && spawns == 0);
    } else {
        assert(on_opener == 0 && spawns == 1);
        for (int t = 0; t < 2000; t++) {   // the worker finishes within a few seconds
            int done = 1;
            for (int i = 0; i < N; i++) done &= __atomic_load_n(&entry_verified[i], __ATOMIC_ACQUIRE);
            if (done) break;
            usleep(5000);
        }
    }
    for (int i = 0; i < N; i++) assert(entry_verified[i] && hashed[i] == (i != 7));
    puts("romfs background verify passed");
    return 0;
}
'''
        src = folder / "fixture.c"
        src.write_text(head + globals_ + "\n".join(parts) + main, encoding="utf-8")
        exe = folder / "fixture"
        built = subprocess.run([compiler(), "-O2", "-Wall", "-Wextra", "-Werror", "-pthread", str(src), "-o", str(exe)],
                               capture_output=True, text=True, timeout=60)
        self.assertEqual(built.returncode, 0, built.stderr)
        return exe

    def test_background_and_sync_modes(self):
        with tempfile.TemporaryDirectory(prefix="hwaoi-romfs-verify-") as tmp:
            exe = self.build(Path(tmp))
            for setting in ("", "full", "sync"):
                ran = subprocess.run([str(exe), setting], capture_output=True, text=True, timeout=60)
                self.assertEqual(ran.returncode, 0, f"{setting!r}: {ran.stdout}{ran.stderr}")
                self.assertIn("romfs background verify passed", ran.stdout)


if __name__ == "__main__":
    unittest.main()
