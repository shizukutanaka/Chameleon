"""Covers DeepFileInspector wiring into core.py's BatchProcessor — the parity
gap CHARTER §9 tracked ("main.py's _filter_safe_files has it; core.py's
BatchProcessor did not").

Same contract as tests/test_advanced_validation_integration.py (which covers
main.py's side): a real WAV passes, a disguised executable is rejected, and a
real WAV whose PCM payload coincidentally contains a suspicious byte pattern
still passes (the scan warns, never rejects — the false-positive guard).
"""

import asyncio
import json
import os
import wave
from pathlib import Path

import core
from tests._helpers import write_sine_wave


def _write_wav_with_payload(path: Path, payload: bytes) -> Path:
    path = Path(path)
    if len(payload) % 2:
        payload += b"\x00"
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(44100)
        handle.writeframes(b"\x00\x00" * 100 + payload + b"\x00\x00" * 100)
    return path


def test_deep_inspector_is_wired_into_core():
    assert core.HAS_DEEP_INSPECTOR is True


# --------------------------------------------------- sync process_directory --
#
# process_directory's per-file execution path previously called a
# nonexistent self._execute_operation(...), so every file was silently
# reported as failed (the AttributeError was swallowed by the per-file
# except). The sync _execute_operation now exists (mirrors the async twin),
# so these tests assert per-file *success*, not just gathering counts.


def test_real_wav_survives_process_directory_gathering(tmp_path):
    write_sine_wave(tmp_path / "tone.wav")
    processor = core.BatchProcessor()

    # One per-file result plus a trailing batch-summary result.
    results = processor.process_directory(str(tmp_path), "analyze")

    assert len(results) == 2
    per_file = [
        r
        for r in results
        if isinstance(r.data, dict) and r.data.get("operation") == "analyze"
    ]
    assert len(per_file) == 1 and per_file[0].success


def test_disguised_executable_is_filtered_from_process_directory(tmp_path):
    write_sine_wave(tmp_path / "good.wav")
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"MZ\x90\x00" + b"\x00" * 128)
    processor = core.BatchProcessor()

    results = processor.process_directory(str(tmp_path), "analyze")

    # If the disguised executable had NOT been filtered, there would be 2
    # per-file results + 1 summary = 3. It's dropped at the gathering stage,
    # so the count matches the good-file-only case: 1 per-file + 1 summary.
    assert len(results) == 2


def test_suspicious_payload_wav_survives_process_directory_gathering(tmp_path):
    _write_wav_with_payload(tmp_path / "noisy.wav", b"MZ import os eval(")
    processor = core.BatchProcessor()

    results = processor.process_directory(str(tmp_path), "analyze")

    assert len(results) == 2


# ------------------------------------------- async batch_process_async API --


def test_disguised_executable_is_filtered_from_batch_process_async(tmp_path):
    write_sine_wave(tmp_path / "good.wav")
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"\x7fELF" + b"\x00" * 128)

    results = asyncio.run(core.batch_process_async(str(tmp_path), "analyze"))

    # Each entry is a ProcessingResult (the internal (result, attempts) tuple
    # is no longer leaked -- see core.BatchProcessor._execute_operation_async).
    # The async path now appends the same batch-summary row as the sync
    # process_directory, so a filtered-out executable yields 1 per-file + 1
    # summary = 2 results.
    assert len(results) == 2
    assert results[0].success


def test_state_record_keeps_a_bounded_previous_reference(tmp_path):
    # summary used to embed the whole previous state payload, so each
    # batch_state_*.json nested every earlier file and grew without bound.
    wav_dir = tmp_path / "wavs"
    wav_dir.mkdir()
    write_sine_wave(wav_dir / "tone.wav")
    state_dir = tmp_path / "state"

    processor = core.BatchProcessor()
    processor.state_manager = core.StateRecoveryManager(state_dir=state_dir)

    processor.process_directory(str(wav_dir), "analyze")
    results = processor.process_directory(str(wav_dir), "analyze")

    summary = results[-1].data["summary"]
    previous = summary["previous_state"]
    assert previous is not None
    # A bounded reference: timestamp + counters, not the whole payload.
    assert set(previous) == {"timestamp", "processed", "successful", "failed"}
    assert previous["processed"] == 1

    # State files must not compound: the second record carries no nested
    # copy of the first.
    files = sorted(
        state_dir.glob("batch_state_*.json"), key=lambda p: p.stat().st_mtime
    )
    assert len(files) == 2
    second = json.loads(files[1].read_text())
    assert "summary" not in second["summary"]["previous_state"]


def test_previous_reference_compacts_the_payload():
    # The state reference keeps only timestamp + counters from the stored
    # payload; a missing or shapeless payload yields None.
    ref = core.StateRecoveryManager._previous_reference(
        {
            "timestamp": "t1",
            "summary": {
                "processed": 3,
                "successful": 2,
                "failed": 1,
                "previous_state": {"x": 1},
            },
        }
    )
    assert ref == {"timestamp": "t1", "processed": 3, "successful": 2, "failed": 1}
    assert core.StateRecoveryManager._previous_reference(None) is None
    assert core.StateRecoveryManager._previous_reference({"timestamp": "t"}) is None


def test_load_last_state_skips_an_undecodable_newest_snapshot(tmp_path):
    payload = {
        "timestamp": "older",
        "summary": {"processed": 1, "successful": 1, "failed": 0},
    }
    older = tmp_path / "batch_state_20260101T000000000000Z.json"
    newest = tmp_path / "batch_state_20260102T000000000000Z.json"
    older.write_text(json.dumps(payload), encoding="utf-8")
    newest.write_bytes(b'{"timestamp": "broken", "summary": "\xc3')
    os.utime(older, (1_000_000_000, 1_000_000_000))
    os.utime(newest, (1_000_000_100, 1_000_000_100))

    assert core.StateRecoveryManager(tmp_path).load_last_state() == payload


def test_load_last_state_skips_a_too_deep_newest_snapshot(tmp_path):
    payload = {
        "timestamp": "older",
        "summary": {"processed": 1, "successful": 1, "failed": 0},
    }
    older = tmp_path / "batch_state_20260101T000000000000Z.json"
    newest = tmp_path / "batch_state_20260102T000000000000Z.json"
    older.write_text(json.dumps(payload), encoding="utf-8")
    newest.write_text("[" * 10000 + "0" + "]" * 10000, encoding="utf-8")
    os.utime(older, (1_000_000_000, 1_000_000_000))
    os.utime(newest, (1_000_000_100, 1_000_000_100))

    assert core.StateRecoveryManager(tmp_path).load_last_state() == payload


def test_corrupt_state_snapshot_does_not_stop_batch_processing(tmp_path):
    wav_dir = tmp_path / "wavs"
    state_dir = tmp_path / "state"
    wav_dir.mkdir()
    state_dir.mkdir()
    write_sine_wave(wav_dir / "tone.wav")
    (state_dir / "batch_state_20260102T000000000000Z.json").write_bytes(b"\xff")

    processor = core.BatchProcessor()
    processor.state_manager = core.StateRecoveryManager(state_dir=state_dir)
    results = processor.process_directory(str(wav_dir), "analyze")

    assert len(results) == 2
    assert results[0].success


def test_load_last_state_skips_a_shapeless_newest_snapshot(tmp_path):
    payload = {
        "timestamp": "older",
        "summary": {"processed": 1, "successful": 1, "failed": 0},
    }
    older = tmp_path / "batch_state_20260101T000000000000Z.json"
    newest = tmp_path / "batch_state_20260102T000000000000Z.json"
    older.write_text(json.dumps(payload), encoding="utf-8")
    newest.write_text('["not", "a", "state object"]', encoding="utf-8")
    os.utime(older, (1_000_000_000, 1_000_000_000))
    os.utime(newest, (1_000_000_100, 1_000_000_100))

    assert core.StateRecoveryManager(tmp_path).load_last_state() == payload


def test_load_last_state_skips_a_state_object_without_a_summary(tmp_path):
    payload = {
        "timestamp": "older",
        "summary": {"processed": 1, "successful": 1, "failed": 0},
    }
    older = tmp_path / "batch_state_20260101T000000000000Z.json"
    newest = tmp_path / "batch_state_20260102T000000000000Z.json"
    older.write_text(json.dumps(payload), encoding="utf-8")
    newest.write_text('{"timestamp": "newer", "summary": []}', encoding="utf-8")
    os.utime(older, (1_000_000_000, 1_000_000_000))
    os.utime(newest, (1_000_000_100, 1_000_000_100))

    assert core.StateRecoveryManager(tmp_path).load_last_state() == payload


def test_record_state_failure_leaves_no_partial_snapshot(tmp_path, monkeypatch):
    def broken_dump(payload, handle, **kwargs):
        handle.write('{"timestamp"')
        raise OSError("simulated write failure")

    monkeypatch.setattr(core.json, "dump", broken_dump)
    manager = core.StateRecoveryManager(state_dir=tmp_path)

    assert manager.record_state({"processed": 1}) is None
    assert not list(tmp_path.glob("batch_state_*.json"))
    assert not list(tmp_path.glob(".chameleon-normalize-*"))


def test_process_directory_gather_matches_supported_extensions_case_insensitively(
    tmp_path,
):
    write_sine_wave(tmp_path / "upper.WAV")
    write_sine_wave(tmp_path / "lower.wave")

    results = core.BatchProcessor().process_directory(str(tmp_path), "analyze")

    # Two per-file results plus the trailing batch summary.
    assert len(results) == 3
    assert sum(bool(result.success) for result in results[:2]) == 2


def test_batch_process_async_gather_matches_extensions_case_insensitively(tmp_path):
    write_sine_wave(tmp_path / "upper.WAV")

    results = asyncio.run(core.batch_process_async(str(tmp_path), "analyze"))

    assert len(results) == 2
    assert results[0].success
