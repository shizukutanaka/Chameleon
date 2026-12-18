"""Atomicity regression tests for effects output writes.

An effects failure must not trade a good pre-existing output file for a
partial new one: readers should see either the old complete file or the new
complete file, never a torn write.
"""

from pathlib import Path

import pytest

import main
from tests._helpers import write_sine_wave


EFFECTS = {"compression": {"threshold": -20.0, "ratio": 2.0}}


def _broken_save(audio, path, sr, **kwargs):
    Path(path).write_bytes(b"partial-effects")
    raise OSError("simulated mid-write failure")


def _make_batch_input(tmp_path, amplitude=4000):
    src_dir = tmp_path / "src"
    out_dir = tmp_path / "out"
    src_dir.mkdir()
    out_dir.mkdir()
    src = write_sine_wave(src_dir / "in.wav", duration=0.05, amplitude=amplitude)
    dst = write_sine_wave(out_dir / "in_processed.wav", duration=0.05, amplitude=2000)
    return src, dst, out_dir


@pytest.mark.skipif(not main.HAS_NUMPY, reason="the effects operation needs numpy")
def test_failed_effects_write_preserves_existing_output(tmp_path, monkeypatch):
    src, dst, out_dir = _make_batch_input(tmp_path)
    before = dst.read_bytes()

    processor = main.AudioProcessor()
    monkeypatch.setattr(processor, "save_audio", _broken_save)

    with pytest.raises(OSError, match="simulated mid-write failure"):
        processor._process_single_file(
            str(src), "effects", output_dir=str(out_dir), effects=EFFECTS
        )

    assert dst.read_bytes() == before
    assert sorted(p.name for p in out_dir.iterdir()) == ["in_processed.wav"]


@pytest.mark.skipif(not main.HAS_NUMPY, reason="the effects operation needs numpy")
def test_failed_batch_effects_write_preserves_existing_output(tmp_path, monkeypatch):
    src, dst, out_dir = _make_batch_input(tmp_path)
    before = dst.read_bytes()

    processor = main.AudioProcessor()
    processor.config.parallel = False
    monkeypatch.setattr(processor, "save_audio", _broken_save)

    results = processor.batch_process(
        [str(src)], "effects", output_dir=str(out_dir), effects=EFFECTS
    )

    assert len(results) == 1
    assert "simulated mid-write failure" in results[0]["error"]
    assert dst.read_bytes() == before
    assert sorted(p.name for p in out_dir.iterdir()) == ["in_processed.wav"]


@pytest.mark.skipif(not main.HAS_NUMPY, reason="the effects operation needs numpy")
def test_successful_effects_write_replaces_existing_output(tmp_path):
    src, dst, out_dir = _make_batch_input(tmp_path)
    before = dst.read_bytes()

    result = main.AudioProcessor()._process_single_file(
        str(src), "effects", output_dir=str(out_dir), effects=EFFECTS
    )

    assert result["output"] == str(dst)
    assert dst.read_bytes() != before
    assert sorted(p.name for p in out_dir.iterdir()) == ["in_processed.wav"]


@pytest.mark.skipif(not main.HAS_NUMPY, reason="the effects operation needs numpy")
def test_effects_write_refuses_symlinked_output(tmp_path):
    src, dst, out_dir = _make_batch_input(tmp_path)
    victim = tmp_path / "victim.wav"
    victim.write_bytes(b"do not touch")
    dst.unlink()
    try:
        dst.symlink_to(victim)
    except OSError:
        pytest.skip("symlinks unavailable on this platform")

    with pytest.raises(OSError):
        main.AudioProcessor()._process_single_file(
            str(src), "effects", output_dir=str(out_dir), effects=EFFECTS
        )

    assert victim.read_bytes() == b"do not touch"
    assert dst.is_symlink()
