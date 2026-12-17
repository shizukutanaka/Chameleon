"""Atomicity regression tests for normalize output writes.

A normalize failure must not trade a good pre-existing output file for a
partial new one: readers should see either the old complete file or the new
complete file, never a torn write.
"""

from pathlib import Path

import pytest

import core
import main
from tests._helpers import write_sine_wave


def test_failed_core_normalize_preserves_existing_output(tmp_path, monkeypatch):
    src = write_sine_wave(tmp_path / "in.wav", duration=0.05, amplitude=4000)
    dst = write_sine_wave(tmp_path / "out.wav", duration=0.05, amplitude=2000)
    before = dst.read_bytes()

    def fail_mid_processing(self, value, bit_depth):
        raise RuntimeError("simulated mid-processing failure")

    monkeypatch.setattr(
        core.WAVProcessor, "_encode_sample_value", fail_mid_processing
    )

    result = core.normalize(str(src), str(dst), 0.95)

    assert not result.success
    assert "simulated mid-processing failure" in result.message
    assert dst.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in.wav", "out.wav"]


def test_successful_core_normalize_replaces_existing_output(tmp_path):
    src = write_sine_wave(tmp_path / "in.wav", duration=0.05, amplitude=4000)
    dst = write_sine_wave(tmp_path / "out.wav", duration=0.05, amplitude=2000)
    before = dst.read_bytes()

    result = core.normalize(str(src), str(dst), 0.95)

    assert result.success, result.message
    assert dst.read_bytes() != before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in.wav", "out.wav"]


def test_core_normalize_refuses_symlinked_output(tmp_path):
    # The pre-atomic writer opened the destination with O_NOFOLLOW. Atomic
    # publication must keep that refusal rather than silently unlinking and
    # replacing a symlink the user did not mean to replace.
    src = write_sine_wave(tmp_path / "in.wav", duration=0.05, amplitude=4000)
    victim = tmp_path / "victim.wav"
    victim.write_bytes(b"do not touch")
    link = tmp_path / "out.wav"
    try:
        link.symlink_to(victim)
    except OSError:
        pytest.skip("symlinks unavailable on this platform")

    result = core.normalize(str(src), str(link), 0.95)

    assert not result.success
    assert victim.read_bytes() == b"do not touch"
    assert link.is_symlink()


@pytest.mark.skipif(not main.HAS_NUMPY, reason="numpy normalize path needs numpy")
def test_failed_numpy_normalize_preserves_existing_output(tmp_path, monkeypatch):
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    src_dir.mkdir()
    out_dir.mkdir()
    src = write_sine_wave(src_dir / "in.wav", duration=0.05, amplitude=4000)
    dst = write_sine_wave(out_dir / "in_normalized.wav", duration=0.05, amplitude=2000)
    before = dst.read_bytes()

    processor = main.AudioProcessor()

    def broken_save(audio, path, sr, **kwargs):
        Path(path).write_bytes(b"partial-normalized")
        raise OSError("simulated mid-write failure")

    monkeypatch.setattr(processor, "save_audio", broken_save)

    with pytest.raises(OSError, match="simulated mid-write failure"):
        processor._process_single_file(
            str(src), "normalize", output_dir=str(out_dir)
        )

    assert dst.read_bytes() == before
    assert sorted(p.name for p in out_dir.iterdir()) == ["in_normalized.wav"]
