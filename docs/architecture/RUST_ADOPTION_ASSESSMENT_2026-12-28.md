# Rust Adoption Assessment — FARASOO, SIA, DANIK and KHERADVAR

**Assessment date:** 2026-12-28  
**Scope:** Read-only source review of the four current product repositories and the first isolated Rust pilot proposals.  
**Status:** Architecture assessment recorded; no central runtime migration or deployment is included.

## Executive decision

Adopt Rust selectively, not as the default implementation language for the ecosystem.

The code reviewed does not support a blanket rewrite. Most current work in FARASOO, SIA and KHERADVAR is database I/O, network I/O, orchestration, operating-system calls, or calls to already-native libraries. Reimplementing those wrappers in Rust would add another runtime/build surface without establishing a meaningful performance gain.

DANIK has one credible, bounded experimental candidate: the CPU-side cue-based spatial-audio renderer in `src/el_ai/media/spatial_audio.py`. A separate optional PyO3 extension has been proposed in [DANIK PR #355](https://github.com/MRSIAVASSHIRBOT/DANIK/pull/355). It is isolated, opt-in and not merged. No speed-up is claimed until Windows/Linux build, parity tests and benchmark artifacts complete.

## Product-by-product decisions

### FARASOO — no Rust migration identified

**Current stack observed:** React 19, React Router 8, TypeScript, Vite 8, Cloudflare Workers and D1. The repository's quality check builds the Worker, measures client asset budgets, type-checks and runs Vitest/D1 tests.

The inspected public search repository normalizes and bounds search text, binds all SQL values, restricts results to published content and caps the result count. This is query/database work, not a Python CPU hotspot. The performance-budget script evaluates gzip sizes for CSS, initial runtime JavaScript and Vazirmatn font assets.

**Decision:** Keep the existing web stack. Do not introduce Rust/WASM or a Rust Worker service without a measured browser/Worker CPU hotspot. First investigate Worker CPU time, D1 query plans, request volume, cache hit rate and client bundle budgets. For public search, use query-plan and D1/FTS/index evidence before changing the search implementation.

**Relevant source:** `package.json`, `scripts/check-performance-budget.mjs`, `app/lib/search-repository.ts`, `workers/app.ts`.

### SIA — no production Rust migration justified by the current baseline

**Current stack observed:** Windows Python/FastAPI local runtime with `psutil`, bounded filesystem operations and async worker supervision; Android Kotlin plus JNI/C++ calling pinned `llama.cpp` and `whisper.cpp` native engines.

The reviewed Windows paths are mainly calls into Windows APIs, `psutil`, filesystem operations, provider HTTP requests and orchestration. Android inference is already implemented in native C++ libraries, so replacing thin JNI bindings with Rust has no evidence-based advantage.

A bounded benchmark helper was added in [SIA PR #70](https://github.com/MRSIAVASSHIRBOT/SIA/pull/70). Its CI workflow completed successfully on hosted Windows and Linux runners. Results:

| Workload | Windows p50 | Windows p95 | Linux p50 | Linux p95 |
|---|---:|---:|---:|---:|
| System status | 103.541 ms | 104.329 ms | 100.647 ms | 101.076 ms |
| Current-user process inventory | 11.426 ms | 12.348 ms | 20.728 ms | 22.624 ms |
| Workspace list | 0.230 ms | 0.264 ms | 0.034 ms | 0.047 ms |
| Read temporary 4 KiB file | 0.667 ms | 0.742 ms | 0.109 ms | 0.126 ms |
| Write temporary 4 KiB file | 5.395 ms | 6.864 ms | 0.708 ms | 1.242 ms |

These are GitHub-hosted-runner measurements, not owner-device results. The approximately 100 ms system-status call includes the deliberate 0.1-second CPU sampling interval in `psutil.cpu_percent(interval=0.1)`; it is not evidence that the SIA implementation needs a faster language. Process inventory and small workspace operations also do not show a compelling CPU-bound hotspot.

**Decision:** Keep Python/psutil on Windows and Kotlin/JNI/C++ on Android. Run the same helper on the actual owner Windows device and profile offline inference on a representative Android device before revisiting this decision.

**Relevant source:** `src/el_agent/operations.py`, `src/el_agent/diagnostics.py`, `src/el_agent/runtime.py`, `src/el_agent/providers.py`, `android/src/main/cpp/CMakeLists.txt`, `native_llama.cpp`, `native_whisper.cpp`.

### DANIK — one optional Rust experiment is justified

**Current stack observed:** Python owns Telegram updates, policy, conversations and local media workflows. The Cloudflare Worker provides webhook/edge transport, D1-backed state, Mini App and queue/delivery contracts. Image processing uses Pillow/Tesseract/zxing-cpp; PDF operations use pypdf; audio processing uses NumPy/SciPy/PyAV; Worker transcription calls Workers AI.

The cue-based spatial-audio renderer is the strongest candidate found. It creates multiple full-length intermediate NumPy arrays for fractional delays, panning and reflections. A fused Rust loop can test whether lower temporary allocation and bounded delay buffers reduce CPU time and peak memory.

A draft implementation is isolated in [DANIK PR #355](https://github.com/MRSIAVASSHIRBOT/DANIK):
- Separate PyO3 extension under `native/rust_audio/`.
- NumPy remains the default implementation.
- Rust is selected only by explicit `EL_AI_SPATIAL_AUDIO_BACKEND=rust`.
- HRTF/SOFA/SciPy code is untouched.
- Synthetic-only benchmark and parity tests are included.
- A PR workflow targets Linux and Windows.

The CI investigation exposed and corrected several issues in sequence: (1) the initial run stopped at rustfmt differences; (2) after formatting passed, `maturin develop` required an active virtualenv, so the workflow switched to `maturin build` plus pip wheel installation; (3) the first native compile found a missing `PyArray2` type import, which was restored. The final Windows and Linux workflow run then **successfully built and installed the extension on both platforms and passed the NumPy/Rust parity tests**.

The final hosted-runner run used 10 warm-ups and 30 measured iterations per backend, with a 10-second synthetic stereo signal at 48 kHz. A separate fresh child process per backend performed one warm-up render, then measured peak RSS during a steady-state render (parent polling at approximately 1 ms):

| Runner | NumPy p50 / p95 | Rust p50 / p95 | p50 speed-up | p95 reduction |
|---|---:|---:|---:|---:|
| Windows | 62.163 / 66.046 ms | 17.977 / 18.196 ms | 3.458x | 72.4% |
| Linux | 36.672 / 37.601 ms | 20.301 / 20.947 ms | 1.806x | 44.3% |

| Runner | NumPy peak RSS delta | Rust peak RSS delta | Rust reduction |
|---|---:|---:|---:|
| Windows | 50.00 MiB | 3.71 MiB | 92.6% |
| Linux | 61.21 MiB | 1.75 MiB | 97.1% |

Process CPU p50 was 62.5 to 15.625 ms on Windows and 36.666 to 20.296 ms on Linux. Parity passed on both platforms with `rtol=2e-5` and `atol=2e-6`; peak output values matched. The suite passed 28 additional parity tests: 24 numeric edge cases across mono/stereo and 8, 16, 44.1 and 48 kHz with silence, impulses and high-peak inputs, plus four end-to-end WAV decode → render → PCM-16 encode comparisons. Windows and Linux wheel artifacts were generated. The `Cargo.lock` contents are identical; only line endings differ between platform archives (CRLF on Windows, LF on Linux). The LF lockfile is committed to the Rust sub-crate.

These are synthetic hosted-runner measurements, not user-device or real-file benchmarks. RSS is sampled at approximately 1 ms in isolated child processes and represents one steady-state render after warm-up; it is not a full application memory profile. Audio perceptual quality and owner-device behavior remain unverified. The Rust component remains opt-in and is not approved as the default or for production.

**Decision:** Continue the isolated pilot only. Do not merge or enable it by default until the extension builds on supported targets, parity tests pass, benchmark results show repeatable improvement and the memory/resource profile is acceptable.

**Relevant source:** `src/el_ai/media/spatial_audio.py`, `tests/test_spatial_audio.py`, `docs/media/spatial-audio-engine.md`, `cloudflare/telegram-edge/src/speech_transcription.js`.

### KHERADVAR — retain Python orchestration and native media tools

**Current stack observed:** Python 3.11+, FastAPI, Pydantic, SQLite-first repositories, pull-driven job workers, provider adapters and policy-controlled agents/workflows.

The inspected `ModelRouter` performs provider selection, health checks and explicit network-backed model calls. Agent orchestration applies bounded time, input, output, tool-call and delegation budgets. The workflow runner uses SQLite job state, leases, checkpoints and audit metadata. These are control-plane responsibilities, not strong reasons to use Rust.

Video rendering and frame extraction already delegate the expensive media work to FFmpeg subprocesses. Python validates the timeline, constructs bounded argv arrays, limits clips/duration/dimensions, avoids shell execution, enforces timeouts and verifies output metadata. Rewriting the orchestration in Rust would not accelerate FFmpeg's codec/render engine.

**Decision:** Keep the Python core, task/job lifecycle, policy and SQLite boundaries. Keep FFmpeg as the rendering engine. If a later profile identifies a Python-side hot loop in media preprocessing, evaluate that specific pure function separately; do not replace the coordinator or approval/policy layer.

**Relevant source:** `backend/mrhub/agents/orchestrator.py`, `backend/mrhub/agents/workflow_runner.py`, `backend/mrhub/providers/router.py`, `backend/mrhub/video_intelligence/render.py`, `backend/mrhub/video_intelligence/frames.py`.

## Ecosystem-wide Rust policy

1. **Profile first.** Distinguish Python CPU, C/C++/FFmpeg/model execution, database time, filesystem latency and network/provider wait.
2. **Use a narrow boundary.** Rust is an optional kernel/library behind an existing typed API, not a new cross-product control plane.
3. **Preserve authority.** Authentication, task ownership, confirmation, approval policy, idempotency, audit, privacy and unknown-outcome behavior remain in the existing product's trusted control plane.
4. **No silent fallback.** An explicitly requested Rust backend that is unavailable must fail clearly; it must not claim to have used Rust when Python handled the work.
5. **Keep a reference implementation.** Maintain the existing implementation for parity tests and safe rollback.
6. **No cross-project direct database coupling.** Products continue to use their versioned integration contracts and existing data ownership.

## Proposed acceptance gate for any future Rust component

These are proposed criteria, not measured outcomes:

- A representative profile attributes a material portion of CPU time to the exact candidate (screening threshold: at least 15%).
- Rust matches observable output and edge-case/error behavior within a documented tolerance.
- Repeatable p95 latency or throughput improves by at least 20%, or CPU consumption falls by at least 25%, without a material memory regression.
- Benchmarks use equivalent hardware, inputs, warm-up, concurrency and build settings; cold start and steady state are reported separately.
- Unit, integration, malformed-input, boundary, failure, security and packaging tests pass on all supported targets.
- Build artifacts are reproducible; an explicit configuration switch and rollback path remain available.
- The component does not weaken product security boundaries or increase privilege.

## Current execution state

- **SIA PR #70:** draft; benchmark helper, audit and hosted-runner workflow are in the branch. The dedicated baseline workflow completed successfully and emitted Windows/Linux artifacts. The wider SIA CI encountered an existing dependency-audit finding for Pillow 13.0.0 (CVE-2026-137940) in the main-line dependency set; a separate pre-existing PR #69 addresses that dependency issue. This audit PR did not change production dependencies.
- **DANIK PR #355:** draft; isolated Rust extension, opt-in adapter, 24 additional edge-case parity tests, synthetic timing/CPU/RSS benchmark, Windows/Linux wheels and committed Cargo.lock are in the branch. Current-head Rust build, wheel installation, 28 parity tests (including the end-to-end WAV path), 30-iteration benchmark and isolated RSS measurements passed on both Windows and Linux. Repository CI and Workflow Security Audit passed on the preceding current PR revision; the final memory warm-up adjustment was validated by the Rust pilot workflow. No production default switch, merge or deployment has occurred.nsion, opt-in adapter, expanded parity suite, synthetic timing/CPU/RSS benchmark, Windows/Linux wheels and committed Cargo.lock are in the branch. Current-head Rust build, parity, 30-iteration benchmark and isolated RSS measurements passed on both Windows and Linux. Repository CI and Workflow Security Audit also passed. No production default switch, merge or deployment has occurred.
- **FARASOO:** source review only; no code or deployment changes.
- **KHERADVAR:** this assessment document only; no runtime, dependency, database or deployment changes.

No product has been migrated to Rust in production, no PR has been merged, and no deployment has been performed as part of this assessment.
