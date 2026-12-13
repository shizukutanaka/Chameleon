# Chameleon feature map (FEATURE-MAP)

This map exists so an agent can start from a vague bug report ("normalization",
"the MIDI command", "the API upload") and reach the implementation and a
reproduction path without human triage. It reflects the current source tree on
2026-12-14. Values marked **measured** were run in this checkout; values marked
**code-verified** were read from the current implementation; anything that could
not be exercised here is marked **unverified** rather than guessed. Unmarked
reach paths and constants are code-read facts, not silently implied measurements.

The repository's user-facing documentation is primarily English, so this map is
in English. Chameleon is a WAV-focused CLI plus an optional REST API adapter.
There is no shipped web frontend; `gui/` is explicitly described by
`PROJECT_STATUS.md` as an unwired experimental scaffold.

## How to read the identifiers

- The main CLI parser is `main.create_cli()`; dispatch is in `main.main()`;
  the console-script entry point is `main.cli` (`pyproject.toml` maps
  `chameleon = "main:cli"`).
- Most single-file operations pass through `main.AudioProcessor.batch_process()`
  and `main.AudioProcessor._process_single_file()`.
- Dependency-free WAV primitives live in `core.py`: `core.analyze`,
  `core.normalize`, `core.to_mono`, `core.trim_silence`, and
  `core.BatchProcessor`.
- Security pre-flight is mainly `security_validator.SecurityValidator` plus
  `advanced_validation.DeepFileInspector`.
- The REST API is `api_server.app`; endpoint handler names are listed in the
  API table below.

---

## 1. Feature inventory

### 1.1 Main CLI: global entry points

| Feature | How to reach it | Identifiers | Notes / measured behavior |
|---|---|---|---|
| CLI help and command surface | `python main.py --help` or installed `chameleon --help` | `main.create_cli()` | **Measured:** top-level commands are `analyze`, `process`, `stream`, `batch`, `midi`, `plugins`, `server`. |
| Version | `python main.py --version` | `main.VERSION`, `main.cli` | **Measured:** prints `chameleon 1.1.0`, exit 0. |
| Global worker limit | `python main.py --max-workers N <command>` | `main.ProcessingConfig.max_workers`, `AudioProcessor.update_worker_limits()` | Default is `max(1, min(4, os.cpu_count() or 1))`; `N <= 0` is input error. |
| Disable parallelism | `python main.py --no-parallel <command>` | `main.ProcessingConfig.parallel` | Same effective switch as `CHAMELEON_PARALLEL=0/false/off/no`. |
| Minimal core CLI | `python core.py analyze\|normalize\|mono\|trim ...` | `core.analyze`, `core.normalize`, `core.to_mono`, `core.trim_silence` | Separate stdlib-only entry point embedded in `core.py`; **measured** `python core.py analyze probe.wav` exits 0 and prints duration, rate, channels, bit depth, peak, RMS, size. This is not the full CLI. |
| Exit-code contract | shell `$?` after any main CLI command | `main.ExitCode` | 0 success, 1 processing/unexpected error, 2 usage, 3 input validation, 4 security rejection, 130 interrupt. **Measured:** no command exits 2; a missing input file exits 3. |

### 1.2 Analysis commands

| Feature | How to reach it | Identifiers | Notes / measured behavior |
|---|---|---|---|
| Basic audio analysis | `python main.py analyze FILE [FILE ...]` | `main.AudioProcessor.analyze_audio`, `core.analyze`, `main.AudioMetadata` | Prints duration, sample rate, channels, peak level, RMS level. **Measured:** a 1 s 44.1 kHz mono sine printed duration 1.00 s, peak 0.366, RMS 0.259, exit 0. |
| Detailed analysis | `python main.py analyze FILE --detailed` | `main.AudioMetadata.dynamic_range` | Adds measured detail when available. On the stdlib path dynamic range is crest factor derived from peak/RMS. |
| JSON export | `python main.py analyze FILE --export report.json` | `main._json_export_default` | Writes an analysis JSON file. **Measured:** file created and command exited 0. |
| Spectral report | `python main.py analyze FILE --spectrum` | `spectral_utils.analyze_spectrum`, `core.get_samples_for_analysis` | Stdlib-only deterministic spectral analysis: dominant frequencies, bandwidth, RMS. **Measured:** a 440 Hz sine reported dominant frequency 440.0 Hz. |
| Loudness report | `python main.py analyze FILE --loudness` | `bs1770_loudness.measure_integrated_loudness_multichannel`, `measure_true_peak_multichannel`, `measure_max_momentary_loudness`, `measure_max_short_term_loudness`, `measure_loudness_range`, `main.LOUDNESS_MAX_SAMPLES` | Stdlib-only BS.1770-style metering over a bounded prefix. Reports integrated LUFS, 4x-oversampled true-peak estimate, max momentary/short-term when enough audio exists, and loudness range when meaningful. **Measured:** the 1 s probe printed `-12.4 LUFS`, `-8.7 dBTP`, `Max Momentary -12.4 LUFS`; it is honestly labeled as a bounded prefix, not a certified full-track measurement. |

### 1.3 Single-file processing (`process`)

Important behavioral fact: operation flags in one `process` invocation are not
a serial audio chain. Each operation writes its own artifact, except
`--declip`/`--dehum`, which share the single restoration pipeline.

| Feature | How to reach it | Identifiers | Notes / measured behavior |
|---|---|---|---|
| Normalize peak | `python main.py process FILE --normalize [--target-peak F] [--output-dir DIR]` | `AudioProcessor.normalize_audio`, `core.normalize`, `_STDLIB_FILE_OPERATIONS` | Default target peak 0.95; accepted range `(0, 1.0]`. Output suffix `_normalized.wav`. Runs without third-party packages; with numpy installed the numpy loader/writer path is used. Dependency-dependent normalization detail: `ProcessingConfig.quality` defaults to `high`; with scipy the numpy path soft-clips samples above 0.95, while scipy-free numpy only hard-clips and the stdlib path does neither. `process` exposes no quality flag. **Measured:** default invocation exit 0 and `probe_normalized.wav` written; at `--target-peak 1.0`, probe output peak was 1.0 stdlib and about 0.973 with scipy. |
| Mono downmix | `python main.py process FILE --mono` | `core.to_mono`, `_STDLIB_FILE_OPERATIONS` | Always routed through the dependency-free implementation. Output suffix `_mono.wav`. **Measured:** exit 0. |
| Trim silence | `python main.py process FILE --trim [--threshold F]` | `core.trim_silence`, `_STDLIB_FILE_OPERATIONS` | Default threshold 0.01; valid range is strictly `(0, 1)`. Output suffix `_trimmed.wav`. **Measured:** exit 0. |
| Noise reduction | `python main.py process FILE --denoise` | `AudioProcessor.remove_noise` | Requires numpy to enter the operation; the actual spectral-subtraction DSP requires scipy. **Measured numpy-only behavior:** exit 0, no warning, and the output was byte-identical to the input for the probe (`remove_noise` returns the input unchanged without scipy). Output suffix `_denoised.wav`. **Measured:** exit 0 in the lane's numpy+scipy environment. Behavior without numpy: the operation is rejected with an install-extra message. |
| Clipping repair | `python main.py process FILE --declip` | `AudioProcessor.repair_audio`, `audio_restoration.DeclippingProcessor.restore_clipped`, `AudioProcessor.RESTORATION_REPAIRS` | Requires the audio restoration dependencies (numpy/scipy path). Output suffix `_restored.wav`. |
| Mains-hum removal | `python main.py process FILE --dehum` | `AudioProcessor.repair_audio`, `audio_restoration.HumRemover.remove_hum` | Requires the audio restoration dependencies. If both repair flags are present, canonical order is `declip` then `dehum`, regardless of command-line order. **Measured:** `--declip --dehum` exited 0 and wrote one `probe_restored.wav`. |
| Mastering chain | `python main.py process FILE --master {default,streaming,cd,vinyl}` | `mastering_chain.MasteringChain`, `mastering_chain.create_mastering_preset` | Requires numpy; scipy changes the quality/accuracy path. Output suffix `_mastered.wav`. **Measured:** `--master streaming` exited 0 and printed LUFS/peak/true-peak details. |
| JSON effects chain | `python main.py process FILE --effects effects.json` | `main._load_effects`, `AudioProcessor.apply_effects`, `AudioProcessor._EFFECT_REQUIREMENTS` | Requires numpy; `eq` and `reverb` need scipy, `compression` needs the mastering-chain implementation. Output suffix `_processed.wav`. **Measured:** a JSON file containing all three effects exited 0. |
| Format/resolution conversion | `python main.py process FILE --convert [--convert-sample-rate N] [--convert-bit-depth {16,24,32}]` | `AudioProcessor.convert_audio`, `AudioProcessor.save_audio`, `AudioProcessor._resample_audio` | Requires numpy. Target container is WAV only. Resampling backend order is librosa, scipy, then the built-in band-limited numpy fallback. Target sample rate range `(0, 768000]`; bit depth choices 16/24/32. **Measured:** conversion to 22050 Hz exited 0. In the lane's numpy+scipy-but-no-soundfile environment a requested 24-bit output fell back to 16-bit with an explicit warning; with soundfile installed the soundfile path writes 24/32-bit. |
| Dry run | add `--dry-run` to a `process` operation | `AudioProcessor.batch_process`, `_process_single_file` | Reports planned outputs and does not write them. |
| JSON result stream | add `--json` to `process` | `main._serialize_result` | Emits one JSON object per operation result. |
| Output location | `--output-dir DIR` | `AudioProcessor._resolve_output_path` | Output filenames are input stem plus operation suffix. Same-stem inputs in one output directory can overwrite each other; the CLI warns. |

### 1.4 Directory batch processing (`batch`)

| Feature | How to reach it | Identifiers | Notes / measured behavior |
|---|---|---|---|
| Analyze every supported file | `python main.py batch DIR analyze [--recursive]` | `AudioProcessor.batch_process` | Scans `DIR` for supported extensions, validates files, and reports a success denominator that includes pre-flight rejections. **Measured:** a 2-file directory printed `Processed 2/2`, exit 0. |
| Normalize batch | `python main.py batch DIR normalize [--target-peak F] [--quality standard\|high] [--output-dir DIR]` | `AudioProcessor.normalize_audio`, `core.normalize`, `AudioProcessor._soft_clip` | `--quality high` selects soft-clipping headroom and `standard` disables it; `low`/`medium`/`lossless` are accepted as aliases for `standard` with an explicit note. Code-verified caveat: omitting `--quality` leaves `ProcessingConfig.quality` at its `high` default, so batch normalize is high-quality/soft-clipping by default in the numpy path. |
| Mono batch | `python main.py batch DIR mono` | `core.to_mono` | Stdlib implementation. |
| Trim batch | `python main.py batch DIR trim` | `core.trim_silence` | Stdlib implementation; no CLI threshold flag exists on `batch`. |
| Denoise batch | `python main.py batch DIR denoise` | `AudioProcessor.remove_noise` | Requires numpy to enter; scipy for actual noise reduction, with the same numpy-only no-op caveat as `process --denoise`. |
| Restoration batch | `python main.py batch DIR restore` | `AudioProcessor.repair_audio`, `AudioProcessor.RESTORATION_REPAIRS` | Runs the default repair pair (`declip`, `dehum`); there is no batch-level flag to choose only one. |
| Conversion batch | `python main.py batch DIR convert [--sample-rate N] [--bit-depth {16,24,32}] [--format wav]` | `AudioProcessor.convert_audio` | WAV output only; same effective sample-rate/bit-depth rules as `process --convert`. |
| Effects batch | `python main.py batch DIR effects --effects effects.json` | `main._load_effects`, `AudioProcessor.apply_effects` | `--effects` is mandatory for this operation and rejected for other batch operations. |
| Recursive scan | add `--recursive` | batch dispatch in `main.main()` | Uses `**/*` instead of `*`; duplicate stems in one output directory are warned about because later outputs overwrite earlier ones. |
| Batch dry run | add `--dry-run` | `AudioProcessor.batch_process` | **Measured:** printed `Would process 1/1 files successfully`, exit 0. |

### 1.5 MIDI commands

`midi compose` and `midi generate` are dependency-free. `midi extract` and
`midi analyze` first decode audio through `AudioProcessor.load_audio`, which
requires numpy even though the music-analysis code itself is stdlib-oriented.

| Feature | How to reach it | Identifiers | Notes / measured behavior |
|---|---|---|---|
| Extract monophonic notes | `python main.py midi extract --input audio.wav [--output notes.mid] [--tempo BPM]` | `AudioProcessor.extract_midi`, `midi_analysis.MIDIAnalyzer.parse_midi_from_audio` | YIN-style monophonic pitch tracking; polyphonic input can produce spurious notes. The CLI prints at most the first 10 extracted notes and warns when density exceeds 25 notes/s. **Measured:** a 440 Hz sine extracted one A4 note, wrote a `.mid`, exit 0. |
| Musical analysis | `python main.py midi analyze --input audio.wav` | `AudioProcessor.analyze_music`, `MIDIAnalyzer.detect_key`, `detect_chords`, `analyze_rhythm`, `MIDIComposer.suggest_next_chord` | Reports note count, key/mode confidence, chords, tempo when estimable, and next-chord suggestions. **Measured:** the sine probe reported 1 note and `A major` with confidence 0.684; tempo was reported not estimable. |
| Compose a progression/melody | `python main.py midi compose --output out.mid [--key C] [--mode major\|minor] [--tempo BPM] [--length SEC]` | `AudioProcessor.compose_melody`, `midi_analysis.MIDIComposer.generate_melody`, `main._midi_tonic` | Defaults: key C, major, 120 BPM, 8 seconds. **Measured:** `--tempo 120 --length 2 --key C --mode major` generated 4 notes and a MIDI file, exit 0. |
| Generate scale demo | `python main.py midi generate --output out.mid [--key K] [--mode major\|minor] [--tempo BPM]` | `AudioProcessor.generate_midi`, `midi_analysis.MIDIAnalyzer.generate_midi_file` | Writes a one-octave major or natural-minor scale demo. `--output` is mandatory. **Measured:** default invocation wrote a MIDI file, exit 0. |
| MIDI input validation | flags on any `midi` operation | `main._midi_tonic` | Accepted key spellings are the 12 sharp names plus flats `Db`, `Eb`, `Gb`, `Ab`, `Bb` mapped to sharp equivalents. Tempo must be finite, positive, and encodable in the MIDI 24-bit microseconds-per-quarter field (about >= 3.6 BPM); length must be positive finite. Flags are rejected when used with an operation that does not consume them. |

### 1.6 Plugin inspection

| Feature | How to reach it | Identifiers | Notes / measured behavior |
|---|---|---|---|
| List plugins | `python main.py plugins list [--directory ABS_DIR] [--json]` | `plugin_system.PluginManager.list_plugins`, `main._initialize_plugin_manager` | Default directories are `plugins` and `~/.chameleon/plugins`; they are created if missing. **Measured:** JSON output listed `MyCustomEffect` from this checkout's `plugins/` directory and exit 0. |
| Audit plugins | `python main.py plugins audit [--fail-fast] [--directory ABS_DIR] [--json]` | `plugin_system.PluginLoader._check_module_safety`, `PluginLoader.discover_plugins` | Static AST audit, not a runtime sandbox. **Measured:** the bundled plugin passed and exit 0. |
| Plugin authoring interfaces | import from `plugin_system.py` | `AudioEffectPlugin`, `AudioAnalyzerPlugin`, `AudioGeneratorPlugin`, `UtilityPlugin`, `PluginMetadata` | Metadata category must match the interface; version must be strict semver. Imports are deny-by-default through `DEFAULT_ALLOWED_IMPORTS`; trusted deployments can widen it via `PluginConfig.allowed_imports` or disable sandbox mode deliberately. |

### 1.7 Real-time streaming

| Feature | How to reach it | Identifiers | Notes / measured behavior |
|---|---|---|---|
| Real-time effect passthrough | `python main.py stream [--input-device N] [--output-device N] [--effects effects.json]` | `AudioProcessor.process_stream`, `AudioProcessor.apply_effects` | Requires PyAudio and numpy via the `[audio]` extra. Device indexes must be non-negative; omitted indexes use PyAudio defaults. The stream callback uses `ProcessingConfig.sample_rate` (default 44100), `channels` (default 2), optional effects, and normalization when enabled. **Measured in this lane:** without PyAudio it exits 1 with `PyAudio not installed`; hardware/device behavior is **unverified**. |

### 1.8 REST API

The API is an optional FastAPI adapter over the stdlib core. It is not a
separate hosted product. The `[api]` extra pins pydantic v1 (`pydantic>=1.9,<2`)
because the request models use v1 APIs. Authentication requires both
`CHAMELEON_DEV_USERNAME` and `CHAMELEON_DEV_PASSWORD_HASH` (SHA-256 hex of the
password) to be configured; otherwise login returns `success:false`. If
`CHAMELEON_API_KEY` is set, every authenticated request must also carry that
value in the `X-API-Key` header.

**Important measured defect in the documented server command:** in this lane,
with fastapi/uvicorn installed, `python main.py server --host 127.0.0.1 --port
8766` printed the startup banner but exited 1 with
`RuntimeError: asyncio.run() cannot be called from a running event loop` because
async `main.main()` calls `uvicorn.run()`. The direct module entry point
`python api_server.py` is synchronous and was used successfully for the API
measurements below. This is a current-code observation, not a claim about older
uvicorn versions.

| Feature | How to reach it | Identifiers | Notes / measured behavior |
|---|---|---|---|
| CLI server launcher | `python main.py server [--host HOST] [--port PORT] [--workers 1]` | server branch of `main.main()`, `uvicorn.run` | `--workers` must be 1 because sessions, jobs and audit memory are per-process. **Measured defect:** in the lane environment this launcher exited 1 with the nested `asyncio.run()` error described above; use `python api_server.py` for the verified direct path. |
| API root metadata | `GET /` | `api_server.root` | No authentication. Reports service, API version 1.0.0, status, documentation reference, auth requirement. |
| Health check | `GET /health` | `api_server.health_check` | No authentication. **Measured:** direct `python api_server.py` returned status `ok` over HTTP 200. |
| Login | `POST /auth/login` | `api_server.login`, `AuthenticationRequest`, `generate_secure_token` | JSON: `username` 3-50 chars, `password` at least 8 chars, `clearance_level` one of `UNCLASSIFIED`, `CONFIDENTIAL`, `SECRET`, `TOP_SECRET`. Clearance is self-declared but capped by `CHAMELEON_API_MAX_CLEARANCE`. **Measured:** valid env-configured credentials returned a bearer token, HTTP 200. |
| Logout | `POST /auth/logout` | `api_server.logout` | Requires bearer token; removes the in-memory session. |
| Upload audio | `POST /audio/upload` multipart field `file` | `api_server.upload_audio_file`, `_persist_upload`, `_validate_upload_extension` | Requires authentication. Actual code allows `.wav` and `.wave` only; filenames are sanitized and UUID-prefixed. **Measured:** 88,244-byte WAV uploaded, HTTP 200, returned `stored_name`. |
| Analyze uploaded audio | `POST /audio/analyze` | `api_server.process_audio`, `AudioAnalysisRequest`, `analyze_audio_fast`, `core.analyze_async` | JSON `file_name` must name a previously uploaded file; remote URLs are rejected. **Measured:** returned duration 1.0, sample rate 44100, channels 1, bit depth 16, peak/RMS, HTTP 200. |
| Normalize uploaded audio | `POST /audio/normalize` | `api_server.normalize_audio`, `AudioNormalizationRequest`, `normalize_audio_fast`, `core.normalize_async` | `target_peak` default 0.95, model range 0.1-1.0; `output_format` accepts only `wav`. **Measured:** target 0.8 produced a registered normalized file, HTTP 200. |
| Download generated/uploaded file | `GET /audio/download/{file_name}` | `api_server.download_file`, `_get_authorized_file_path` | Requires authentication. File ownership is checked; users with `SECRET` or `TOP_SECRET` clearance may access other users' files. |
| Submit batch job | `POST /batch/submit` | `api_server.submit_batch_job`, `BatchJobRequest`, `process_batch_job` | Requires authentication. `operation` is only `analyze` or `normalize`; only normalize accepts option `target_peak`. **Measured:** a one-file analyze job accepted, completed, and exposed per-file results; on the direct real server a one-file normalize job with `target_peak: 0.8` also completed and returned an `output_file`. The returned `estimated_duration` is a fixed estimate of 5 seconds/file, not a measured prediction. |
| Batch job status | `GET /batch/status/{job_id}` | `api_server.get_batch_status`, `BatchJobStatus` | Requires authentication. Visible to the job owner or `SECRET`/`TOP_SECRET` sessions. **Measured:** job reached `completed`, progress 1.0. |
| System status | `GET /system/status` | `api_server.get_system_status`, `SystemStatusResponse` | Requires authentication. Reports uptime, job counts, sessions, latency, circuit-breaker state; memory/CPU are real only when psutil is installed. **Measured:** HTTP 200. |
| Audit log read | `GET /audit/log?limit=N` | `api_server.get_audit_log`, `AuditLogEntry`, `log_audit_event` | Requires authentication and `limit >= 1`. **Measured:** HTTP 200. Important honesty note: `require_permission("audit")` only names the permission; `require_permission` explicitly does not enforce per-permission authorization, so any valid session can call it. |

### 1.9 Cross-cutting implementation surfaces

| Feature | How to reach it | Identifiers | Notes |
|---|---|---|---|
| CLI progress and color | batch operations on a TTY | `ux_improvements.ProgressBar`, `ux_improvements.ColorText`, `main.HAS_UX_IMPROVEMENTS` | Only the progress bar and success/error coloring are wired into the main CLI. Other helpers in `ux_improvements.py` are library/demo surfaces. |
| Input path/file validation | automatic pre-flight for file operations | `security_validator.SecurityValidator`, `validate_path`, `validate_file_size`, `validate_file_path` | Rejects unsafe path shapes, over-limit files, disallowed extensions when configured, and paths outside trusted roots. |
| Deep content inspection | automatic pre-flight in the main/core batch paths | `advanced_validation.DeepFileInspector`, `validate_for_processing` | Magic/type and bounded suspicious-content scan. |
| Restrictive output opens | stdlib WAV writers and the main fallback WAV writer | `core.open_secure` | Opens with mode `0o600`; uses `O_NOFOLLOW` where available. This is not a claim that every optional-backend writer uses the same flags. |
| Core batch retry/recovery | `core.BatchProcessor` operations | `core.RecoveryManager`, `ErrorAnalyzer`, `ServiceDegradationManager` | Default 3 attempts, 0.5 s base delay; retries MemoryError/OSError only, with delay capped at 5 s. |
| Batch state snapshots | core batch completion | `core.StateRecoveryManager` | Default state directory `~/.chameleon_state`, 10 backups; override with `CHAMELEON_STATE_DIR`. |
| CLI logging | constructing `AudioProcessor` | `AudioProcessor.setup_logging` | Rotating file log: 5 MiB per file, 3 backups, default directory `~/.chameleon/logs`. |

### 1.10 Programmatic Python API

| Feature | How to reach it | Identifiers | Notes |
|---|---|---|---|
| High-level processor | `from main import AudioProcessor, ProcessingConfig` | `AudioProcessor.load_audio`, `analyze_audio`, `normalize_audio`, `save_audio`, `batch_process` | Array-based loading/saving needs numpy; environment-derived config comes from `ProcessingConfig.from_environment()`. |
| Stdlib file API | `import core` | `core.analyze`, `core.normalize`, `core.to_mono`, `core.trim_silence` | Dependency-free WAV API returning `core.ProcessingResult`. |
| Stdlib batch API | `import core` | `core.BatchProcessor.process_directory`, `core.batch_process_async` | Supported core batch operations are `analyze`, `normalize`, `mono`, `trim`. `process_directory` returns per-file `ProcessingResult` rows plus a batch-summary row; success rows' `.data` type depends on the operation, while error rows use dicts. |
| Async file API | `import core` | `core.analyze_async`, `core.normalize_async`, `core.to_mono_async`, `core.trim_silence_async` | Used by the REST API adapter. |
| Loudness library | `import bs1770_loudness` | `measure_integrated_loudness_multichannel`, `measure_true_peak_multichannel`, `measure_loudness_range` | Pure stdlib implementation with optional Rust acceleration through `accel.py`. In this lane the ignored local `_chameleon_accel.so` artifact was present, `accel.available()` was true, and `tests/test_accel.py` passed 8/8, including exact accelerated-vs-Python numerical comparisons on Python 3.12. |
| MIDI library | `import midi_analysis` | `MIDIAnalyzer`, `MIDIComposer`, `MIDIConfig`, `MIDINote` | Parser/generator used by the CLI. |

### 1.11 Personal onboarding helper (standalone)

| Feature | How to reach it | Identifiers | Notes / measured behavior |
|---|---|---|---|
| Personal setup wizard | `python personal_config.py setup` | `PersonalSetup.quick_setup`, `PersonalConfig`, `PersonalSetup.create_quick_commands` | Documented by `quick_install.sh` / `quick_install.ps1`; standalone, not a `main.py` subcommand. Interactive prompts: library path, performance mode, auto-backup. Writes `~/.chameleon/personal_config.json`, `aliases.sh`, `aliases.ps1`. **Measured:** in an isolated HOME, three empty answers exited 0 and created all three files. |
| Personal shell aliases | `source ~/.chameleon/aliases.sh` | generated aliases `audio-analyze`, `audio-normalize`, `audio-denoise`, `audio-batch`, `audio-server` | Aliases call the exact interpreter and checkout path captured at setup time. They are conveniences over `main.py`, not additional audio operations. |
| Personal library scan | `python personal_config.py` with no `setup` argument | `PersonalLibraryManager.scan_library` | Scans the configured library and prints total/new/updated counts. |

### 1.12 Packaged but deliberately unwired or non-entry-point code

These are part of the repository but are not reachable through the main CLI.
A bug report naming them should first establish whether the reporter is using a
private integration, because the shipping product does not expose them.

| Area | Status | Identifiers | Notes |
|---|---|---|---|
| Workflow/DAG automation | Packaged, explicitly allowed orphan | `batch_automation.BatchAutomation` | No main CLI command imports it. Kept by an explicit project decision recorded in `tests/test_no_orphan_modules.py` / `CHARTER.md`. |
| Interactive spectral editing | Packaged, explicitly allowed orphan | `spectral_editor.SpectralEditor` | No main CLI command imports it. |
| Web/desktop GUI | Not shipped | `gui/` | Experimental scaffold; not wired into Python entry points or the Docker image. |
| Optional Rust accelerator | Optional local build artifact | `accel.available`, `_chameleon_accel`, `CHAMELEON_ACCEL` | Accelerates BS.1770 kernels when built. `CHAMELEON_ACCEL=0/false/no/off` disables it; absence or native failure falls back to Python. **Measured here:** the ignored `.so` existed, `accel.available()` was true, and the accelerator tests passed. |

---

## 2. Core flows to first success

"Operation" below means one user-visible command or HTTP request. Input-file
creation is preparation, not a Chameleon operation; clone/cd are counted only in
the fresh-clone design row.

### 2.1 CLI first successful analysis

| Step | Operation | Identifier / command | Count basis |
|---|---|---|---|
| 1 | Provide a PCM WAV file | any existing `.wav` / `.wave` | preparation, not counted |
| 2 | Run analysis | `python main.py analyze /path/to/file.wav` | **measured:** 1 CLI invocation, exit 0 in this checkout |

**Measured total after checkout: 1 Chameleon operation.**

Fresh-clone design count for the README path is 3 shell commands (`git clone`,
`cd Chameleon`, `python main.py batch wavs normalize --output-dir normalized`)
assuming the user already has a `wavs/` directory. That fresh-clone count is a
design value; it was not re-measured because this lane starts from an existing
checkout.

### 2.2 README quick-start batch normalization

| Step | Operation | Identifier / command | Count basis |
|---|---|---|---|
| 1 | Put one or more PCM WAV files in a directory | user preparation | preparation, not counted |
| 2 | Run batch normalization | `python main.py batch DIR normalize --output-dir OUT` | **measured:** 1 CLI invocation; 2/2 files processed, outputs written, exit 0 |

**Measured total after checkout: 1 Chameleon operation.**

### 2.3 Personal onboarding first success

| Step | Operation | Identifier / command | Count basis |
|---|---|---|---|
| 1 | Run the wizard | `python personal_config.py setup` | **measured:** exit 0 with three default answers |
| 2 | Load aliases | `source ~/.chameleon/aliases.sh` | design value in this lane; not re-executed interactively |
| 3 | Analyze a file | `audio-analyze file.wav` | design value; expands to `main.py analyze` |

**Measured wizard portion: 1 operation. Full alias flow: 3 operations, design value.**

### 2.4 API first successful audio analysis

The direct module entry point was used because the measured `main.py server`
path currently fails as described in §1.8.

| Step | Operation | Identifier / command | Count basis |
|---|---|---|---|
| 1 | Configure credentials and start API | env `CHAMELEON_DEV_USERNAME`, `CHAMELEON_DEV_PASSWORD_HASH`; `python api_server.py` | setup, not a user API operation |
| 2 | Login | `POST /auth/login` | **measured:** HTTP 200, token returned |
| 3 | Upload WAV | `POST /audio/upload` | **measured:** HTTP 200, `stored_name` returned |
| 4 | Analyze | `POST /audio/analyze` | **measured:** HTTP 200, real metadata returned |

**Measured API-operation total: 3 requests after server setup.**

---

## 3. Limits and constants

### 3.1 CLI/core limits

| Limit / constant | Effective value | Identifier | Notes |
|---|---:|---|---|
| Main CLI version | 1.1.0 | `main.VERSION` | **Measured** through `--version`. |
| Core module version | 1.0.0 | `core.VERSION` | Core module constant; distinct from main CLI version. |
| Maximum input file size | 500 MiB = 524,288,000 bytes | `main.MAX_FILE_SIZE`, `core.MAX_FILE_SIZE`, `security_validator.DEFAULT_MAX_FILE_SIZE` | Validation-layer limit is configurable with positive integer `CHAMELEON_MAX_FILE_SIZE`; some numpy/array paths also enforce the fixed `main.MAX_FILE_SIZE` constant, so raising the env var is not a universal increase. |
| Maximum path length | 4096 chars | `security_validator.MAX_PATH_LENGTH` | Path validation rejects overlong and suspicious paths. |
| Core input extensions | `.wav`, `.wave` | `main.SUPPORTED_FORMATS`, `core.SUPPORTED_FORMATS` | With soundfile or librosa installed, main CLI adds `.flac`, `.ogg`, `.oga`, `.aiff`, `.aif`; with librosa it also adds `.mp3`, `.m4a`. |
| Stdlib WAV encoding | integer PCM (including PCM WAVE_FORMAT_EXTENSIBLE), 8/16/24/32-bit | `core.WAVProcessor._read_wav_header` | Non-PCM WAV is a capability gap, not a corrupt input. The numpy fallback reader additionally handles float32 WAV. |
| Nominal documented sample-rate range | 8 kHz to 96 kHz | README / `core.SAMPLE_RATES` | `core.SAMPLE_RATES` is `{8000,16000,22050,44100,48000,96000}` but is not referenced elsewhere. **Measured:** an 11025 Hz WAV analyzed successfully, so the nominal range is not an enforced whitelist. |
| Conversion target sample rate | `(0, 768000]` | `main.MAX_TARGET_SAMPLE_RATE` | Enforced on `process --convert` and `batch convert`. |
| Conversion target bit depth | 16, 24, 32 | argparse choices, `AudioProcessor.convert_audio` | Actual 24/32-bit writing requires the soundfile backend; otherwise `save_audio` warns and writes 16-bit. |
| Normalize target peak | default 0.95, accepted `(0, 1.0]` | `ProcessingConfig.target_peak`, CLI validation | API normalize has a narrower model lower bound of 0.1. |
| Trim threshold | default 0.01, accepted `(0, 1)` exclusive | `core.trim_silence` validation | Same rule in core and main CLI. |
| Loudness bounded prefix | 720,000 frames | `main.LOUDNESS_MAX_SAMPLES` (`15 * 48000`) | About 15 s at 48 kHz and 16.3 s at 44.1 kHz. |
| General spectrum sample bound | 65,536 frames default | `core.get_samples_for_analysis` | Loudness intentionally passes the larger bound above. |
| WAV parser chunk cap | 256 chunks | `core.WAVProcessor._MAX_WAV_CHUNKS` | Protects the canonical chunk-walking parser. |
| Deep-inspection scan cap | 10 MiB | `advanced_validation.DeepFileInspector(max_scan_bytes=10 * 1024 * 1024)` | Magic/type/suspicious-content inspection bound. |
| Core streaming chunk size | default 64 KiB; valid 4 KiB-4 MiB | `core.DEFAULT_CHUNK_SIZE`, `MIN_CHUNK_SIZE`, `MAX_CHUNK_SIZE`, `CHUNK_SIZE` | `CHAMELEON_CHUNK_SIZE` overrides; `CHAMELEON_PERFORMANCE_MODE=fast` doubles default capped at 4 MiB, `safe` halves default floored at 4 KiB. |
| Core operation timeout | default 30 s | `core.DEFAULT_OPERATION_TIMEOUT`, `OPERATION_TIMEOUT` | Positive integer `CHAMELEON_TIMEOUT` overrides. Applies to the sync batch path; the async batch path does not have the same wall-clock timeout semantics. |
| Core memory cache | 64 MiB, 1000 items | `core.MemoryManager.max_cache_size`, `max_cache_items` | Internal LRU cache ceiling. |
| Main CLI default worker count | `max(1, min(4, cpu_count))` | `ProcessingConfig.max_workers` | `CHAMELEON_MAX_WORKERS` or `--max-workers` overrides; internal worker count is also capped by CPU count. |
| Batch operation wall clock | 30 s default | `core.OPERATION_TIMEOUT` | See timeout row. |

### 3.2 API limits

| Limit / constant | Effective value | Identifier | Notes |
|---|---:|---|---|
| API version | 1.0.0 | `api_server.API_VERSION` | Distinct from CLI version 1.1.0. |
| Upload file size | 100 MiB = 104,857,600 bytes | `SECURITY_CONFIG['max_file_size']` | This is separate from the CLI's 500 MiB default and is not overridden by `CHAMELEON_MAX_FILE_SIZE`. |
| Upload extensions | `.wav`, `.wave` | `SECURITY_CONFIG['allowed_file_types']` | Code-verified. `docs/api_documentation.md` still mentions `.flac` in one place; current code rejects it at upload because the stdlib core cannot process FLAC. |
| Upload chunk size | default 1 MiB; minimum 64 KiB; maximum upload size | `UPLOAD_CHUNK_SIZE`, `_determine_upload_chunk_size` | `CHAMELEON_UPLOAD_CHUNK_SIZE` overrides within those bounds. |
| Rate limit | 120 requests / 60 s per identifier | `SECURITY_CONFIG['rate_limit_max_requests']`, `rate_limit_window_seconds` | In-memory fixed-window limiter. |
| Session lifetime | 3600 s | `SECURITY_CONFIG['session_timeout']` | Sessions are in-process memory. |
| Session idle timeout | 900 s | `SECURITY_CONFIG['max_session_idle_seconds']` | Cleanup is opportunistic. |
| Active sessions | 100 | `SECURITY_CONFIG['max_active_sessions']` | Enforced at login. |
| Concurrent batch jobs | 10 | `SECURITY_CONFIG['max_concurrent_jobs']`, `JOB_WORKER_SEMAPHORE` | Worker semaphore bounds concurrent execution. |
| Job queue capacity | 200 | `SECURITY_CONFIG['max_job_queue_size']` | Excess submissions receive HTTP 503. |
| Job history | 200 | `SECURITY_CONFIG['max_job_history']` | Bounded deque of recent job IDs; evicted completed/failed jobs are removed from active-job memory. |
| In-memory audit entries | 10,000 | `SECURITY_CONFIG.get('max_audit_log_entries') or 10_000` | Durable events are appended to `api-audit.log`; the memory deque serves `/audit/log`. |
| Circuit breaker | 5 failures / 60 s; reset after 120 s quiet | `CIRCUIT_BREAKER_THRESHOLD_FAILURES`, `CIRCUIT_BREAKER_WINDOW_SECONDS`, `CIRCUIT_BREAKER_RESET_SECONDS` | Applies to background job outcomes. |
| Batch duration estimate | 5 s/file | `submit_batch_job` | Fixed estimate, not a measured performance guarantee. |
| Default host/port for direct module | 127.0.0.1:8000 | `api_server.py` `__main__` | `main.py server` defaults differ slightly: host `localhost`, port 8000. |
| Trusted hosts | `localhost`, `127.0.0.1` | `CHAMELEON_ALLOWED_HOSTS` fallback | Override by comma-separated env var. |
| CORS default | `https://localhost:3000` | `_get_allowed_origins` | Override by comma-separated `CHAMELEON_ALLOWED_ORIGINS`; invalid entries are dropped. |

### 3.3 Plugin limits

| Limit / constant | Effective value | Identifier | Notes |
|---|---:|---|---|
| Plugin execution timeout | 30 s | `PluginConfig.max_execution_time` | Execution wrapper limit. |
| Plugin memory ceiling | 512 MiB | `PluginConfig.max_memory_mb` | Resource limit where supported. |
| Plugin manager executor | 4 workers | `PluginManager.executor` | Fixed thread-pool size. |
| Default plugin directories | `plugins`, `~/.chameleon/plugins` | `PluginConfig.plugin_directories` | `--directory` replaces the default list and is repeatable. |

### 3.4 Environment variables actually read

| Variable | Reader | Effect |
|---|---|---|
| `CHAMELEON_TRUSTED_ROOTS`, `ALLOWED_DIRECTORIES` | `security_validator.SecurityConfig.from_environment` | Restrict validated paths to listed roots. Empty means no trusted-root restriction. |
| `CHAMELEON_MAX_FILE_SIZE` | `security_validator` | Positive byte limit replacing 500 MiB default for CLI/core validation. |
| `CHAMELEON_CHUNK_SIZE` | `core._determine_chunk_size` | 4 KiB-4 MiB chunk size override. |
| `CHAMELEON_PERFORMANCE_MODE` | `core._determine_chunk_size` | `auto`, `fast`, or `safe`; unknown values warn and use auto. |
| `CHAMELEON_TIMEOUT` | `core._determine_timeout` | Positive operation timeout in seconds. |
| `CHAMELEON_STATE_DIR` | `core.StateRecoveryManager` | Batch state directory override. |
| `CHAMELEON_MAX_WORKERS` | `ProcessingConfig.from_environment` | Positive worker-count override. |
| `CHAMELEON_PARALLEL` | `ProcessingConfig.from_environment` | `0/false/off/no` disables parallelism; `1/true/on/yes` enables it. |
| `CHAMELEON_LOG_DIR` | `AudioProcessor.setup_logging` | CLI log directory; default `~/.chameleon/logs`. |
| `CHAMELEON_ACCEL` | `accel.py` | `0/false/no/off` disables optional Rust kernels. |
| `CHAMELEON_DEV_USERNAME`, `CHAMELEON_DEV_PASSWORD_HASH` | `api_server._load_dev_credentials` | Single-user API credential pair. |
| `CHAMELEON_API_KEY` | `api_server.get_current_user` | Optional additional static API-key requirement in `X-API-Key`. |
| `CHAMELEON_API_MAX_CLEARANCE` | `api_server` | Caps self-declared login clearance; default `TOP_SECRET`. |
| `CHAMELEON_UPLOAD_DIR` | `api_server._resolve_upload_directory` | Upload destination override. |
| `CHAMELEON_UPLOAD_CHUNK_SIZE` | `api_server._determine_upload_chunk_size` | Upload read chunk override. |
| `CHAMELEON_ALLOWED_ORIGINS` | `api_server._get_allowed_origins` | Comma-separated CORS origins. |
| `CHAMELEON_ALLOWED_HOSTS` | `api_server` middleware setup | Comma-separated TrustedHost entries. |
| `CHAMELEON_API_DOC` | `api_server` | Overrides the documentation reference returned by `/`. |

---

## 4. How to re-verify this map

Run from the repository root. Use the Python interpreter that actually has the
dependencies being tested; in this lane `python` was absent and `python3` was
Python 3.12.

### 4.1 Identifier checks

```bash
# CLI parser, dispatch, and entry point
rg -n "def create_cli|async def main|def cli|class ExitCode" main.py

# Stdlib operations
rg -n "^def analyze|^def normalize|^def trim_silence|^def to_mono|class BatchProcessor" core.py

# Loudness / spectrum / MIDI / plugins
rg -n "measure_integrated_loudness_multichannel|measure_true_peak_multichannel|measure_loudness_range" bs1770_loudness.py
rg -n "def analyze_spectrum" spectral_utils.py
rg -n "class MIDIAnalyzer|class MIDIComposer" midi_analysis.py
rg -n "class PluginManager|DEFAULT_ALLOWED_IMPORTS|_check_module_safety" plugin_system.py

# API endpoints
rg -n '@app\.(get|post)' api_server.py
```

### 4.2 CLI measurements used here

```bash
# Create a small deterministic WAV fixture (or use tests/_helpers.write_sine_wave)
python3 - <<'PY'
import wave, math, struct
with wave.open('/tmp/probe.wav', 'wb') as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100)
    w.writeframes(b''.join(struct.pack('<h', int(12000*math.sin(2*math.pi*440*i/44100))) for i in range(44100)))
PY

python3 main.py analyze /tmp/probe.wav; echo $?
python3 main.py analyze /tmp/probe.wav --detailed --spectrum --loudness --export /tmp/report.json; echo $?
python3 main.py process /tmp/probe.wav --normalize --output-dir /tmp/ch-out; echo $?
# Use a clean fixture directory for batch counts (see the next block)
python3 main.py midi generate --output /tmp/demo.mid; echo $?
python3 main.py plugins list --json; echo $?
python3 core.py analyze /tmp/probe.wav; echo $?
```

For a cleaner batch measurement, create a directory containing only known WAV
files and run:

```bash
python3 main.py batch /path/to/wavs normalize --output-dir /path/to/out
```

### 4.3 API measurements used here

Install the API extra in a disposable environment, then run the direct module
entry point with test credentials:

```bash
python3 -m venv /tmp/ch-api-venv
/tmp/ch-api-venv/bin/pip install -e '.[api]'
HASH=$(python3 - <<'PY'
import hashlib
print(hashlib.sha256(b'password123').hexdigest())
PY
)
CHAMELEON_DEV_USERNAME=operator \
CHAMELEON_DEV_PASSWORD_HASH="$HASH" \
CHAMELEON_UPLOAD_DIR=/tmp/chameleon-api-uploads \
/tmp/ch-api-venv/bin/python api_server.py
```

In another shell:

```bash
curl http://127.0.0.1:8000/health
curl -X POST http://127.0.0.1:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"operator","password":"password123","clearance_level":"SECRET"}'
# Use the returned bearer token for /audio/upload, /audio/analyze,
# /audio/normalize, /batch/submit, /batch/status/{job_id}, /system/status,
# and /audit/log.
```

To reproduce the measured `main.py server` defect, run the same venv's
`python main.py server --host 127.0.0.1 --port 8766` and inspect stderr for the
nested `asyncio.run()` error.

### 4.4 Full project verification gate

The standing gate is in `CLAUDE.md`:

```bash
python -m compileall -q .
python -m pytest -q
python validation_test.py
```

For DSP/numeric changes also run:

```bash
python -m pytest -q -W error::RuntimeWarning
```

The suite is expected to be run in three dependency configurations: stdlib-only,
numpy-only, and numpy+scipy/fuller optional dependencies. Do not copy the
expected test counts here; the single canonical location is the dated header of
`PRODUCT_ANALYSIS.md`, and it must be re-run rather than trusted.

`tests/test_stdlib_operations.py` shows the `sitecustomize` pattern for blocking
optional packages. API route tests require the `[api]`/dev test dependencies;
they skip when those are absent rather than proving the API path.

---

## 5. Explicitly unverified or uncertain in this lane

- Real-time audio streaming against hardware devices: **unverified** because
  PyAudio/hardware were unavailable.
- `main.py server` successfully serving: **measured as failing** in the lane's
  fastapi/uvicorn environment with the nested `asyncio.run()` runtime error.
  Direct `python api_server.py` serving was verified instead.
- Fresh-clone command count including `git clone`/`cd`: **design value**, not
  re-measured in this existing checkout.
- Alias execution after `personal_config.py setup`: **unverified interactively**;
  the wizard and file generation were verified, but aliases were not sourced in
  a fresh interactive shell during this pass.
- Behavior with librosa/soundfile installed: **unverified in this lane**.
  The dependency-dependent format and bit-depth notes are code-verified;
  numpy+scipy behavior was measured.
- Very large files near the 500 MiB CLI or 100 MiB API caps: **unverified**;
  limits are code-verified constants, not load-tested values.
- Interactive behavior of the `gui/` scaffold: **unverified**; only its
  documentation/status and unwired packaging state were inspected.
- Docker/k8s deployment behavior: **unverified** in this lane; no image build
  or cluster deployment was run.
- Optional Rust accelerator performance: **unverified**; numerical equality
  on the deterministic Python-3.12 test fixtures was verified, but no timing
  benchmark was run.
- Numerical differences in `--master` with and without scipy: **unverified**.
  The lane measured the numpy+scipy path; the scipy-free mastering path was not
  compared sample-by-sample.
