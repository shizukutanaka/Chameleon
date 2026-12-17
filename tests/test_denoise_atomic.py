"""Atomicity regression tests for denoise output writes.

A denoise failure must not trade a good pre-existing output file for a
partial new one: readers should see either the old complete file or the new
complete file, never a torn write. The CLI process/batch entry points share
`AudioProcessor._process_single_file`, so these tests pin that writer once
directly and once through the parallel batch adapter.
"""

from pathlib import Path

import pytest

import main
from tests._helpers import write_sine_wave

pytestmark = pytest.mark.skipif(
    not main.HAS_NUMPY, reason="denoise requires the numpy audio pipeline"
)


def _break_save_audio(processor, monkeypatch):
    def broken_save(audio, path, sr, **kwargs):
        Path(path).write_bytes(b"partial-denoised")
        raise OSError("simulated mid-write failure")

    monkeypatch.setattr(processor, "save_audio", broken_save)


def test_failed_denoise_preserves_existing_output(tmp_path, monkeypatch):
    source_dir = tmp_path / "source"
    output_dir = tmp_path / "output"
    source_dir.mkdir()
    output_dir.mkdir()
    src = write_sine_wave(source_dir / "in.wav", duration=0.05, amplitude=4000)
    dst = write_sine_wave(output_dir / "in_denoised.wav", duration=0.05, amplitude=2000)
    before = dst.read_bytes()
    processor = main.AudioProcessor()
    _break_save_audio(processor, monkeypatch)

    with pytest.raises(OSError, match="simulated mid-write failure"):
        processor._process_single_file(
            str(src), "denoise", output_dir=str(output_dir)
        )

    assert dst.read_bytes() == before
    assert sorted(p.name for p in output_dir.iterdir()) == ["in_denoised.wav"]


def test_failed_parallel_batch_denoise_preserves_existing_outputs(
    tmp_path, monkeypatch
):
    source_dir = tmp_path / "source"
    output_dir = tmp_path / "output"
    source_dir.mkdir()
    output_dir.mkdir()
    inputs = [
        write_sine_wave(source_dir / "a.wav", duration=0.05, amplitude=4000),
        write_sine_wave(source_dir / "b.wav", duration=0.05, amplitude=5000),
    ]
    outputs = [
        write_sine_wave(output_dir / "a_denoised.wav", duration=0.05, amplitude=2000),
        write_sine_wave(output_dir / "b_denoised.wav", duration=0.05, amplitude=1000),
    ]
    before = [path.read_bytes() for path in outputs]
    processor = main.AudioProcessor()
    processor.config.parallel = True
    _break_save_audio(processor, monkeypatch)

    results = processor.batch_process(
        [str(path) for path in inputs], "denoise", output_dir=str(output_dir)
    )

    assert len(results) == 2
    assert all(
        "simulated mid-write failure" in result.get("error", "") for result in results
    )
    assert [path.read_bytes() for path in outputs] == before
    assert sorted(p.name for p in output_dir.iterdir()) == [
        "a_denoised.wav",
        "b_denoised.wav",
    ]


def test_successful_denoise_replaces_existing_output(tmp_path):
    source_dir = tmp_path / "source"
    output_dir = tmp_path / "output"
    source_dir.mkdir()
    output_dir.mkdir()
    src = write_sine_wave(source_dir / "in.wav", duration=0.05, amplitude=4000)
    dst = write_sine_wave(output_dir / "in_denoised.wav", duration=0.05, amplitude=2000)
    before = dst.read_bytes()

    result = main.AudioProcessor()._process_single_file(
        str(src), "denoise", output_dir=str(output_dir)
    )

    assert result["output"] == str(dst)
    assert dst.read_bytes() != before
    assert sorted(p.name for p in output_dir.iterdir()) == ["in_denoised.wav"]


def test_denoise_refuses_symlinked_output(tmp_path):
    # The stdlib fallback writer opened the destination with O_NOFOLLOW.
    # Atomic publication must keep that refusal rather than unlinking and
    # replacing a symlink the user did not mean to replace.
    src = write_sine_wave(tmp_path / "in.wav", duration=0.05, amplitude=4000)
    victim = tmp_path / "victim.wav"
    victim.write_bytes(b"do not touch")
    link = tmp_path / "out.wav"
    try:
        link.symlink_to(victim)
    except OSError:
        pytest.skip("symlinks unavailable on this platform")

    with pytest.raises(OSError):
        main.AudioProcessor()._process_single_file(
            str(src), "denoise", output_path=str(link)
        )

    assert victim.read_bytes() == b"do not touch"
    assert link.is_symlink()
