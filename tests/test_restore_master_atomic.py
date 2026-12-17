"""Atomicity regression tests for restore and master output writes.

A restore/master failure must not trade a good pre-existing output file for
a partial new one: readers should see either the old complete file or the
new complete file, never a torn write. CLI process and, where exposed,
batch entry points share `AudioProcessor._process_single_file`, so these
tests pin the direct writer and the parallel batch adapter for both operations.
"""

from pathlib import Path

import pytest

import main
from tests._helpers import write_sine_wave

pytestmark = pytest.mark.skipif(
    not main.HAS_NUMPY, reason="restore/master require the numpy audio pipeline"
)
requires_scipy = pytest.mark.skipif(
    not main.HAS_SCIPY, reason="restore requires scipy as well as numpy"
)


def _break_save_audio(processor, monkeypatch):
    def broken_save(audio, path, sr, **kwargs):
        Path(path).write_bytes(b"partial-restoremaster")
        raise OSError("simulated mid-write failure")

    monkeypatch.setattr(processor, "save_audio", broken_save)


def _files(tmp_path, operation):
    source_dir = tmp_path / "source"
    output_dir = tmp_path / "output"
    source_dir.mkdir()
    output_dir.mkdir()
    src = write_sine_wave(source_dir / "in.wav", duration=0.2, amplitude=4000)
    suffix = "_restored.wav" if operation == "restore" else "_mastered.wav"
    dst = write_sine_wave(output_dir / f"in{suffix}", duration=0.05, amplitude=2000)
    kwargs = {} if operation == "restore" else {"master_preset": "default"}
    return src, dst, output_dir, kwargs


def _assert_failed_write_preserves_output(tmp_path, operation, monkeypatch):
    src, dst, output_dir, kwargs = _files(tmp_path, operation)
    before = dst.read_bytes()
    processor = main.AudioProcessor()
    _break_save_audio(processor, monkeypatch)

    with pytest.raises(OSError, match="simulated mid-write failure"):
        processor._process_single_file(
            str(src), operation, output_dir=str(output_dir), **kwargs
        )

    assert dst.read_bytes() == before
    assert sorted(p.name for p in output_dir.iterdir()) == [dst.name]


def _assert_failed_parallel_batch_preserves_outputs(tmp_path, operation, monkeypatch):
    source_dir = tmp_path / "source"
    output_dir = tmp_path / "output"
    source_dir.mkdir()
    output_dir.mkdir()
    suffix = "_restored.wav" if operation == "restore" else "_mastered.wav"
    inputs = [
        write_sine_wave(source_dir / f"{name}.wav", duration=0.2, amplitude=4000)
        for name in "ab"
    ]
    outputs = [
        write_sine_wave(output_dir / f"{name}{suffix}", duration=0.05, amplitude=2000)
        for name in "ab"
    ]
    before = [path.read_bytes() for path in outputs]
    kwargs = {} if operation == "restore" else {"master_preset": "default"}
    processor = main.AudioProcessor()
    processor.config.parallel = True
    _break_save_audio(processor, monkeypatch)

    results = processor.batch_process(
        [str(path) for path in inputs], operation, output_dir=str(output_dir), **kwargs
    )

    assert len(results) == 2
    assert all(
        "simulated mid-write failure" in result.get("error", "") for result in results
    )
    assert [path.read_bytes() for path in outputs] == before
    assert sorted(p.name for p in output_dir.iterdir()) == [path.name for path in outputs]


def _assert_success_replaces_output(tmp_path, operation):
    src, dst, output_dir, kwargs = _files(tmp_path, operation)
    before = dst.read_bytes()

    result = main.AudioProcessor()._process_single_file(
        str(src), operation, output_dir=str(output_dir), **kwargs
    )

    assert result["output"] == str(dst)
    assert dst.read_bytes() != before
    assert sorted(p.name for p in output_dir.iterdir()) == [dst.name]


def _assert_symlinked_output_refused(tmp_path, operation):
    src = write_sine_wave(tmp_path / "in.wav", duration=0.2, amplitude=4000)
    victim = tmp_path / "victim.wav"
    victim.write_bytes(b"do not touch")
    link = tmp_path / "out.wav"
    try:
        link.symlink_to(victim)
    except OSError:
        pytest.skip("symlinks unavailable on this platform")
    kwargs = {} if operation == "restore" else {"master_preset": "default"}

    with pytest.raises(OSError):
        main.AudioProcessor()._process_single_file(
            str(src), operation, output_path=str(link), **kwargs
        )

    assert victim.read_bytes() == b"do not touch"
    assert link.is_symlink()


@requires_scipy
def test_failed_restore_preserves_existing_output(tmp_path, monkeypatch):
    _assert_failed_write_preserves_output(tmp_path, "restore", monkeypatch)


def test_failed_master_preserves_existing_output(tmp_path, monkeypatch):
    _assert_failed_write_preserves_output(tmp_path, "master", monkeypatch)


@requires_scipy
def test_failed_parallel_batch_restore_preserves_existing_outputs(tmp_path, monkeypatch):
    _assert_failed_parallel_batch_preserves_outputs(tmp_path, "restore", monkeypatch)


def test_failed_parallel_batch_master_preserves_existing_outputs(tmp_path, monkeypatch):
    _assert_failed_parallel_batch_preserves_outputs(tmp_path, "master", monkeypatch)


@requires_scipy
def test_successful_restore_replaces_existing_output(tmp_path):
    _assert_success_replaces_output(tmp_path, "restore")


def test_successful_master_replaces_existing_output(tmp_path):
    _assert_success_replaces_output(tmp_path, "master")


@requires_scipy
def test_restore_refuses_symlinked_output(tmp_path):
    _assert_symlinked_output_refused(tmp_path, "restore")


def test_master_refuses_symlinked_output(tmp_path):
    _assert_symlinked_output_refused(tmp_path, "master")
