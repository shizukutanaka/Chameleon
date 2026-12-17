"""Atomicity regression tests for trim output writes.

A trim failure must not trade a good pre-existing output file for a partial
new one: readers should see either the old complete file or the new complete
file, never a torn write.
"""

from pathlib import Path

import pytest

import core
from tests._helpers import sine_frames, write_sine_wave, write_wav_raw


def _write_padded_wav(path):
    silence = [0] * 1000
    tone = sine_frames(count=1000)
    return write_wav_raw(path, frames=silence + tone + silence)[0]


def _fail_after_partial_second_write(monkeypatch):
    real_open_secure = core.open_secure
    writes = {"count": 0}

    class PartialWriter:
        def __init__(self, wrapped):
            self.wrapped = wrapped

        def write(self, data):
            writes["count"] += 1
            if writes["count"] == 1:
                return self.wrapped.write(data)
            self.wrapped.write(bytes(data[:17]))
            raise OSError("simulated mid-write failure")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return self.wrapped.__exit__(*args)

        def __getattr__(self, name):
            return getattr(self.wrapped, name)

    def broken_open_secure(path, mode, encoding=None):
        return PartialWriter(real_open_secure(path, mode, encoding=encoding))

    monkeypatch.setattr(core, "open_secure", broken_open_secure)


def test_failed_core_trim_preserves_existing_output(tmp_path, monkeypatch):
    src = _write_padded_wav(tmp_path / "in.wav")
    dst = write_sine_wave(tmp_path / "out.wav", duration=0.05, amplitude=2000)
    before = dst.read_bytes()
    _fail_after_partial_second_write(monkeypatch)

    result = core.trim_silence(str(src), str(dst), 0.05)

    assert not result.success
    assert "simulated mid-write failure" in result.message
    assert dst.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in.wav", "out.wav"]


def test_failed_batch_trim_preserves_existing_output(tmp_path, monkeypatch):
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    output_dir.mkdir()
    src = _write_padded_wav(input_dir / "in.wav")
    dst = write_sine_wave(output_dir / "trimmed_in.wav", duration=0.05, amplitude=2000)
    before = dst.read_bytes()
    _fail_after_partial_second_write(monkeypatch)

    results = core.BatchProcessor().process_directory(
        str(input_dir), "trim", output_dir=str(output_dir), threshold=0.05
    )

    assert results
    assert not results[0].success
    assert "simulated mid-write failure" in results[0].message
    assert dst.read_bytes() == before
    assert src.exists()
    assert sorted(p.name for p in output_dir.iterdir()) == ["trimmed_in.wav"]


def test_successful_core_trim_replaces_existing_output(tmp_path):
    src = _write_padded_wav(tmp_path / "in.wav")
    dst = write_sine_wave(tmp_path / "out.wav", duration=0.05, amplitude=2000)
    before = dst.read_bytes()

    result = core.trim_silence(str(src), str(dst), 0.05)

    assert result.success, result.message
    assert dst.read_bytes() != before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in.wav", "out.wav"]
    trimmed = core.analyze(str(dst))
    assert trimmed.success, trimmed.message
    assert 0 < trimmed.data.duration < (3000 / 44100) * 0.9


def test_core_trim_refuses_symlinked_output(tmp_path):
    # The pre-atomic writer opened the destination with O_NOFOLLOW. Atomic
    # publication must keep that refusal rather than silently unlinking and
    # replacing a symlink the user did not mean to replace.
    src = _write_padded_wav(tmp_path / "in.wav")
    victim = tmp_path / "victim.wav"
    victim.write_bytes(b"do not touch")
    link = tmp_path / "out.wav"
    try:
        link.symlink_to(victim)
    except OSError:
        pytest.skip("symlinks unavailable on this platform")

    result = core.trim_silence(str(src), str(link), 0.05)

    assert not result.success
    assert victim.read_bytes() == b"do not touch"
    assert link.is_symlink()
