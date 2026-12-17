"""Normalization must measure the whole stream, not only its opening seconds."""

import struct
import wave

import pytest

import core


def _write_stereo_wav(path, frames):
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(44100)
        handle.writeframes(frames)


def test_normalize_measures_a_peak_after_the_first_million_samples(tmp_path):
    frames = 500_001
    quiet = struct.pack("<hh", 327, 327)
    loud = struct.pack("<hh", 32767, 32767)
    source = tmp_path / "quiet-then-loud.wav"
    output = tmp_path / "normalized.wav"
    _write_stereo_wav(source, quiet * (frames - 1) + loud)

    result = core.WAVProcessor().normalize(str(source), str(output), 0.95)

    assert result.success, result.message
    assert result.data["gain_applied"] == pytest.approx(0.95, abs=0.01)
    with wave.open(str(output)) as handle:
        opening = handle.readframes(1000)
    opening_samples = struct.unpack(f"<{len(opening) // 2}h", opening)
    assert max(abs(sample) for sample in opening_samples) < 1000
    with wave.open(str(output)) as handle:
        handle.setpos(frames - 1)
        final = handle.readframes(1)
    final_left = struct.unpack("<h", final[:2])[0]
    assert final_left < 32000
