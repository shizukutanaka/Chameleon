"""Atomicity regression tests for mono output writes.

A mono conversion failure must not trade a good pre-existing output file for
a partial new one: readers should see either the old complete file or the new
complete file, never a torn write. Mono has two output-producing paths -- the
streaming downmix and the already-mono copy-through -- so both are pinned.
"""

from pathlib import Path

import pytest

import core
from tests._helpers import write_sine_wave, write_stereo_sine_wave


def test_failed_core_mono_downmix_preserves_existing_output(tmp_path, monkeypatch):
    src = write_stereo_sine_wave(tmp_path / "in.wav", duration=0.05, amplitude=4000)
    dst = write_sine_wave(tmp_path / "out.wav", duration=0.05, amplitude=2000)
    before = dst.read_bytes()

    def fail_mid_processing(self, value, bit_depth):
        raise RuntimeError("simulated mid-processing failure")

    monkeypatch.setattr(
        core.WAVProcessor, "_encode_sample_value", fail_mid_processing
    )

    result = core.to_mono(str(src), str(dst))

    assert not result.success
    assert "simulated mid-processing failure" in result.message
    assert dst.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in.wav", "out.wav"]


def test_failed_already_mono_copy_preserves_existing_output(tmp_path, monkeypatch):
    src = write_sine_wave(tmp_path / "in.wav", duration=0.05, amplitude=4000)
    dst = write_sine_wave(tmp_path / "out.wav", duration=0.05, amplitude=2000)
    before = dst.read_bytes()

    def fail_mid_copy(src_path, dst_path):
        Path(dst_path).write_bytes(b"partial-mono-copy")
        raise OSError("simulated mid-copy failure")

    monkeypatch.setattr(core.shutil, "copyfile", fail_mid_copy)

    result = core.to_mono(str(src), str(dst))

    assert not result.success
    assert "simulated mid-copy failure" in result.message
    assert dst.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in.wav", "out.wav"]


def test_successful_core_mono_downmix_replaces_existing_output(tmp_path):
    src = write_stereo_sine_wave(tmp_path / "in.wav", duration=0.05, amplitude=4000)
    dst = write_sine_wave(tmp_path / "out.wav", duration=0.05, amplitude=2000)
    before = dst.read_bytes()

    result = core.to_mono(str(src), str(dst))

    assert result.success, result.message
    assert dst.read_bytes() != before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in.wav", "out.wav"]


def test_successful_already_mono_copy_replaces_existing_output(tmp_path):
    src = write_sine_wave(tmp_path / "in.wav", duration=0.05, amplitude=4000)
    dst = write_sine_wave(tmp_path / "out.wav", duration=0.05, amplitude=2000)

    result = core.to_mono(str(src), str(dst))

    assert result.success, result.message
    assert dst.read_bytes() == src.read_bytes()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in.wav", "out.wav"]


@pytest.mark.parametrize("input_writer", [write_sine_wave, write_stereo_sine_wave])
def test_core_mono_refuses_symlinked_output(tmp_path, input_writer):
    # The streaming writer opened the destination with O_NOFOLLOW. Atomic
    # publication must keep that refusal rather than silently unlinking and
    # replacing a symlink the user did not mean to replace; the copy-through
    # path is held to the same output-safety contract.
    src = input_writer(tmp_path / "in.wav", duration=0.05, amplitude=4000)
    victim = tmp_path / "victim.wav"
    victim.write_bytes(b"do not touch")
    link = tmp_path / "out.wav"
    try:
        link.symlink_to(victim)
    except OSError:
        pytest.skip("symlinks unavailable on this platform")

    result = core.to_mono(str(src), str(link))

    assert not result.success
    assert victim.read_bytes() == b"do not touch"
    assert link.is_symlink()
