# Age of Imprisonment native port: plan (v2, after research)

**What changed since v1:** the recompilation for this exact game already exists.
We fork it instead of starting from Longshot, and the plan shrinks from "build a port" to
"add Longshot's feature set to an existing port, plus a Longshot-style launcher."
Estimated time drops from 6–12 months to about **6–10 weeks**.

---

## 1. What already exists

| Project | What it gives us | License |
|---|---|---|
| **[HWAoI Recomp](https://github.com/Alano6678/hwaoi-recomp)** (Alano6678 and contributors) | Static recompilation of **Age of Imprisonment (Switch 2)** into a native Windows x64 program, with an NVN2 → Vulkan runtime and Ampere shaders translated to SPIR-V. Boots, plays the opening movies, and reaches exploration and combat at 1080p60 on an RTX 4060. 183 regression tests. | GPL-3.0-or-later |
| ↳ upstream: DKB Recomp (`Lucas-blip-png/dkb-pc-recomp`, `bananza` branch) | The shared lifter, runtime and renderer that HWAoI was adapted from on 2026-11-05 | GPL-3.0 / MIT |
| totk-pc-recomp → fe3h-pc-recomp → metroid-prime-4-recomp | The same family of tools. `vk_dlaa.c` (DLAA with camera-only motion vectors) is the model HWAoI's `vk_temporal.c` follows | MIT |
| linuxopt/mp4-recomp (Metroid Prime 4 fork) | Working **DLSS and FSR 3.1 frame generation on Windows**, with a button that downloads the vendor runtimes; Auto graphics profile; Linux AppImage packaging | see repo |
| Longshot (Team MagicBean) | The feature list to match. Source not located; only the listing has been read | GPL |

**How fast this family moves:** HWAoI went from import (Nov 5) to the first 3D scene (Nov 6) to
the opening field at 59.9 fps with movement (Nov 12), about 60 commits in that first week. These projects
are largely built with AI pair programming (`AGENTS.md`/`CLAUDE.md` in the repos).

### What HWAoI already has
- Recompiler, loader, OS services, NVN2 → Vulkan, shader cache with background builds
- Resolution presets for 720p / 1080p / 1440p / 4K (1440p and 4K experimental)
- **FSR temporal anti-aliasing** on the lighting target (`runtime/vk_temporal.c`, `vk_ffx.c`), with
  Halton jitter and camera-only motion vectors
- SMAA, HDR10 output mapped from SDR, FSR1 scaling at present
- Frame-rate unlock above 60 fps, **with movement speed still wrong** (being worked on upstream)
- Controller/keyboard/mouse, motion, co-op devices, update and DLC mounting
- A Python installer/compiler GUI and a small native launcher stub (`installer/`, `compiler/`)

### The game's frame, already mapped (`docs/hwaoi/temporal-recon.md`)
This is what usually takes the longest, and it's done:
- Deferred renderer; the lighting target is R11G11B10F linear HDR. Reverse-Z depth.
  View-projection is captured from the lighting draw.
- **No TAA and no jitter** in the game. AA is "none + RCAS".
- **No usable motion vectors.** The rg16f velocity pass is a sky-only motion-blur term.
  Per-instance 3×4 world matrices are present in the object blocks.
- The game upscales with FSR1 EASU after tonemapping. The HUD is drawn after that into the output
  image, which is exactly the split frame generation needs.

---

## 2. Gap: Longshot's feature list vs HWAoI today

| Longshot feature | HWAoI today | Work | Est. |
|---|---|---|---|
| DLAA / DLSS | FSR native AA only | Add an NGX/Streamline Vulkan back end next to `vk_ffx.c`; reuse the jitter, camera capture and MV pass in `vk_temporal.c` | 1–2 wk |
| FSR 3.1 / FSR 4 upscaling | AA at native resolution only; scene sizes limited to 4 presets | Integration plan steps 5–6: arbitrary scene sizes (rebuild pool plan), replace the EASU dispatch with the upscaler | 1–2 wk |
| **Per-object motion vectors** | Camera only, so crowds smear | Write MVs from cached per-instance matrices (current and previous) in G-buffer draws, plus a reactive mask from stencil. **The biggest quality win for a crowd game** | 2–3 wk |
| Frame generation 2x–8x | None | Port mp4-recomp's DLSS-FG / FSR 3.1 FG path; feed the UI-free image from before the HUD passes | 1–2 wk |
| Unlocked FPS 60–240 | Unlock exists, speed wrong | **Coordinate with upstream, don't duplicate.** Until it's fixed, frame gen on top of a 60 fps sim gives smooth 120–240 | upstream |
| Reflex / Anti-Lag 2 | None | Sim/render/present markers in the main loop and the replay thread | 3–5 d |
| Ultrawide 21:9 / 32:9 | None | Patch the projection (P00 and aspect are known), widen scene targets, re-anchor the HUD; letterbox movies | 2–3 wk |
| FOV slider | None | Scale P00/P11 at camera capture | 2–3 d |
| HDR (true) | SDR → HDR10 inverse map | Tonemap override to PQ/scRGB from the HDR lighting target | 1–2 wk |
| Dynamic resolution | Blocked (scale pinned to 1.0) | After arbitrary scene sizes: a viewport-scaled render area inside a max-size allocation | 1–2 wk |
| Graphics presets plus **Auto** | Some settings, no Auto | Detect GPU/VRAM/CPU/refresh rate and map to presets (mp4-recomp has a model) | 3–5 d |
| **Longshot-style launcher** | Python compiler GUI, launcher stub | One app: pick your dump, verify, build, settings and presets, signed-checksum updates, mods, play | 1–2 wk |

None of these block each other except **upscaling → dynamic resolution** and **per-object MVs →
good frame gen and DLSS quality on crowds**. That gives three parallel tracks.

---

## 3. Schedule (about 6–10 weeks)

**Week 0 (2–3 days): fork and baseline**
- Fork HWAoI Recomp. Keep the GPL, `THIRD_PARTY_NOTICES.md` and `config/upstream.json`, and pin
  the HWAoI commit we branch from.
- Build it on your PC with your own matching dump (update 196608). Run their regression suite and
  the opening replay. Record fps and frame times at 1080p/1440p/4K as the baseline.
- Open an issue upstream saying what we plan, so the FPS timing and MV work isn't duplicated.

**Track A: image quality and performance (weeks 1–6)**
1. Arbitrary scene sizes + FSR 3.1/4 upscaling (replace EASU)
2. DLSS/DLAA back end
3. Per-object motion vectors + reactive mask
4. Dynamic resolution

**Track B: frame pacing and latency (weeks 1–5)**
1. Reflex / Anti-Lag 2 markers
2. Frame generation (DLSS-FG, FSR 3.1 FG), pre-HUD feed
3. Help upstream with the FPS timing fix; when it lands, uncapped mode plus frame-rate caps

**Track C: display and launcher (weeks 1–6)**
1. Launcher plus settings schema plus Auto preset (can start now, no GPU needed)
2. FOV slider, then ultrawide, then HDR tonemap override

**Weeks 7–10: hardening.** Play through every mission on at least one NVIDIA and one AMD GPU, test with
16 GB RAM, and check co-op/split screen with each upscaler. Send generally useful fixes upstream as PRs.

---

## 4. What actually sets the pace

1. **The test loop needs your PC.** Running the game needs your dump, a Windows/Vulkan GPU and a
   display. This cloud container has none of those. Biggest single speed-up: **connect your PC to
   this session with Remote Control**, so builds and replay tests run directly instead of passing
   through you by hand.
2. **Two GPUs.** DLSS needs NVIDIA; FSR 4 and Anti-Lag 2 need AMD. Without both, one half stays
   untested.
3. **Upstream churn.** HWAoI moves fast. Rebase weekly and keep our changes in separate files where
   possible (new `vk_dlss.c`, `vk_fg.c`, `reflex.c`, `launcher/`) so merges stay cheap.
4. **FPS timing** is upstream's open problem. Frame generation sidesteps it for smoothness.

## 5. Rules carried over from upstream (non-negotiable)
- No ROMs, keys, extracted files, generated C, shader payloads or game-derived binaries in the
  repo, CI or releases. The user builds locally from their own dump.
- Pinned input profile with hash checks. An unsupported version fails visibly.
- No key extraction or decryption tooling added by this fork.
- Keep every upstream license and attribution. Our fork stays GPL-3.0-or-later.

## 5b. Owner's test PC and what it changes

Core i7-4770 (Haswell, 4C/8T, has AVX2), GTX 1660 Super 6 GB (Turing, no tensor cores), 16 GB DDR3,
512 GB SSD, 500 W PSU. Longshot's Ocarina of Time build already runs on it.

- **DLSS / DLAA / DLSS frame gen cannot run on this GPU.** Move FSR 3.1 frame generation ahead of
  DLSS, and test DLSS on someone else's RTX card.
- **The CPU is the likely limit in crowded battles** (upstream measures on an i5-14600KF). CPU-side work
  (recorder, replay, batching) pays off more here than GPU upscaling does.
- **16 GB RAM** is below the 32 GB upstream recommends and not yet tested upstream. The Auto preset turns on
  the demand-commit heap. Watch memory in long battles.
- Auto preset for this PC: Medium, 1080p, FSR Quality, 60 FPS.

## 6. Needed from you
- [ ] OK to fork HWAoI Recomp as the base (instead of Longshot)
- [ ] Your PC connected to this session through Remote Control, or a way for you to run test builds
- [ ] Which GPUs you can test on (NVIDIA / AMD)
- [ ] A matching dump of update 196608 on your machine (never uploaded)
