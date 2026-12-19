"""Integration tests for wiring DeepFileInspector into the default batch path.

CHARTER §5/§9: the deep file inspector must actually run on the default
batch/load path, not just exist. These tests pin three behaviours:

1. A real WAV passes inspection and survives `_filter_safe_files`.
2. A file with a .wav extension whose bytes are an executable/script is
   rejected (magic-number mismatch).
3. A *real* WAV whose PCM payload coincidentally contains a "suspicious" byte
   sequence still passes — the scan only warns, it never rejects. This is the
   false-positive guard that keeps the gate safe for legitimate audio.
"""

import struct
import wave
from pathlib import Path

import pytest

from tests._helpers import write_sine_wave

from advanced_validation import DeepFileInspector


def _write_wav_with_payload(path: Path, payload: bytes) -> Path:
    """Write a valid mono 16-bit WAV whose sample data embeds ``payload``."""
    path = Path(path)
    # Pad the payload to an even length so it forms whole 16-bit samples.
    if len(payload) % 2:
        payload += b"\x00"
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(44100)
        # A little silence, the payload bytes, then a little more silence.
        handle.writeframes(b"\x00\x00" * 100 + payload + b"\x00\x00" * 100)
    return path


# --- 1. real WAV passes -----------------------------------------------------


def test_real_wav_is_valid(tmp_path):
    wav = write_sine_wave(tmp_path / "tone.wav")
    result = DeepFileInspector().validate_for_processing(wav)
    assert result.is_valid, result.errors
    assert result.file_type == "WAV"


def test_real_wav_survives_filter(tmp_path):
    from main import AudioProcessor

    wav = write_sine_wave(tmp_path / "tone.wav")
    processor = AudioProcessor()
    safe, rejections = processor._filter_safe_files([str(wav)])
    assert safe == [str(wav)]
    assert rejections == []


# --- 2. disguised non-WAV is rejected ---------------------------------------


def test_disguised_executable_is_rejected(tmp_path):
    for name, magic in (
        ("dos.wav", b"MZ\x90\x00" + b"\x00" * 64),
        ("elf.wav", b"\x7fELF" + b"\x00" * 64),
        ("script.wav", b"#!/bin/sh\nrm -rf /\n"),
    ):
        fake = tmp_path / name
        fake.write_bytes(magic)
        result = DeepFileInspector().validate_for_processing(fake)
        assert not result.is_valid, f"{name} should be rejected"
        assert result.errors


def test_disguised_executable_is_filtered_out(tmp_path):
    from main import AudioProcessor

    good = write_sine_wave(tmp_path / "good.wav")
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"MZ\x90\x00" + b"\x00" * 128)

    processor = AudioProcessor()
    safe, rejections = processor._filter_safe_files([str(good), str(bad)])
    assert str(good) in safe
    assert str(bad) not in safe
    # Inspection failure is an input rejection, not a security-policy one.
    assert rejections == [(str(bad), "input")]


# --- 3. false-positive guard ------------------------------------------------


def test_real_wav_with_suspicious_payload_still_passes(tmp_path):
    """Bytes that look like code inside the audio payload are audio.

    The `data` chunk holds arbitrary sample values, so `MZ` or `import ` in it
    carries no information: it is the sound. This used to warn -- and to warn
    on nearly every real recording, since `MZ` and `#!` are two bytes each and
    16-bit audio produces any given pair roughly once per 65,536 samples. See
    tests/test_suspicious_content_scan.py for the measurement.
    """
    wav = _write_wav_with_payload(
        tmp_path / "noisy.wav", b"MZ here is import os; eval( something )"
    )
    result = DeepFileInspector().validate_for_processing(wav)
    assert result.is_valid, result.errors
    assert not any(
        "Suspicious pattern" in w for w in result.warnings
    ), "sample data was reported as injected code"


def test_suspicious_payload_wav_survives_filter(tmp_path):
    from main import AudioProcessor

    wav = _write_wav_with_payload(tmp_path / "noisy.wav", b"MZ import os eval(")
    processor = AudioProcessor()
    safe, rejections = processor._filter_safe_files([str(wav)])
    assert safe == [str(wav)]
    assert rejections == []


# --- method contract --------------------------------------------------------


def test_validate_for_processing_skips_checksum(tmp_path):
    wav = write_sine_wave(tmp_path / "tone.wav")
    result = DeepFileInspector().validate_for_processing(wav)
    assert result.checksum_sha256 == ""


def test_sanitize_preserves_data_after_odd_sized_metadata(tmp_path):
    # Skipping an odd-sized metadata chunk must also consume its RIFF pad
    # byte -- otherwise the next chunk header desyncs and the audio data
    # chunk is stripped along with the metadata.
    import struct as _st
    from advanced_validation import SanitizationEngine

    fmt = _st.pack("<HHIIHH", 1, 1, 44100, 88200, 2, 16)
    payload = _st.pack("<4h", 100, 200, 300, 400)
    odd_list = b"LIST" + _st.pack("<I", 5) + b"INFAx" + b"\x00"
    body = (
        b"fmt "
        + _st.pack("<I", 16)
        + fmt
        + odd_list
        + b"data"
        + _st.pack("<I", len(payload))
        + payload
    )
    src = tmp_path / "meta.wav"
    src.write_bytes(b"RIFF" + _st.pack("<I", 4 + len(body)) + b"WAVE" + body)

    dst = tmp_path / "clean.wav"
    SanitizationEngine.sanitize_wav_metadata(src, dst)

    with wave.open(str(dst)) as w:
        assert w.readframes(4) == payload


def test_main_block_self_test_writes_no_state_into_the_real_home(tmp_path):
    """`python advanced_validation.py` used to leave a test_manifest.json
    inside ~/.chameleon/manifests permanently -- the self-test deleted its
    WAV fixtures but not the manifest it created in the user's state dir."""
    import os
    import subprocess
    import sys

    repo_root = Path(__file__).resolve().parent.parent
    home = tmp_path / "home"
    home.mkdir()

    result = subprocess.run(
        [sys.executable, "advanced_validation.py"],
        capture_output=True,
        text=True,
        cwd=str(repo_root),
        env={**os.environ, "HOME": str(home)},
    )

    assert result.returncode == 0, result.stderr
    assert "Verification: True" in result.stdout
    assert not (home / ".chameleon").exists()


def test_create_manifest_warns_instead_of_silently_dropping_missing(
    tmp_path, caplog, monkeypatch
):
    """A nonexistent input used to be skipped without a word -- and, being
    absent from the manifest, verify_manifest could never even report it
    'Missing:'. The omission must be visible."""
    import logging
    from advanced_validation import IntegrityVerifier

    real = tmp_path / "real.wav"
    write_sine_wave(real)
    missing = tmp_path / "typo.wav"

    verifier = IntegrityVerifier(manifest_dir=tmp_path / "manifests")
    monkeypatch.setattr(logging.getLogger("chameleon"), "propagate", True)
    with caplog.at_level(logging.WARNING):
        verifier.create_manifest([real, missing], "m")

    assert "typo.wav" in caplog.text


def test_create_manifest_still_covers_existing_files(tmp_path):
    import json
    from advanced_validation import IntegrityVerifier

    real = tmp_path / "real.wav"
    write_sine_wave(real)

    verifier = IntegrityVerifier(manifest_dir=tmp_path / "manifests")
    path = verifier.create_manifest([real], "m")
    manifest = json.loads(path.read_text())
    assert len(manifest) == 1 and str(real) in manifest


@pytest.mark.parametrize("payload", ["[]", "null", "3", "\"text\""])
def test_verify_manifest_rejects_non_object_top_level(tmp_path, payload):
    from advanced_validation import IntegrityVerifier

    manifest_path = tmp_path / "broken.json"
    manifest_path.write_text(payload)
    verifier = IntegrityVerifier(manifest_dir=tmp_path / "manifests")

    with pytest.raises(ValueError, match="top-level must be an object"):
        verifier.verify_manifest(manifest_path)


def test_verify_manifest_valid_object_still_verifies(tmp_path):
    from advanced_validation import IntegrityVerifier

    real = tmp_path / "real.wav"
    write_sine_wave(real)
    verifier = IntegrityVerifier(manifest_dir=tmp_path / "manifests")
    path = verifier.create_manifest([real], "m")

    assert verifier.verify_manifest(path) == (True, [])


@pytest.mark.parametrize("bad_entry", ["not-an-object", [], None, 3])
def test_verify_manifest_reports_non_object_entry_without_stopping(tmp_path, bad_entry):
    import json
    from advanced_validation import IntegrityVerifier

    real = tmp_path / "real.wav"
    malformed_target = tmp_path / "malformed.wav"
    write_sine_wave(real)
    write_sine_wave(malformed_target)
    verifier = IntegrityVerifier(manifest_dir=tmp_path / "manifests")
    valid_path = verifier.create_manifest([real], "valid")
    valid_entry = json.loads(valid_path.read_text())[str(real)]

    real.write_bytes(real.read_bytes() + b"tampered")
    broken_path = tmp_path / "broken.json"
    broken_path.write_text(
        json.dumps(
            {
                str(malformed_target): bad_entry,
                str(real): valid_entry,
            }
        )
    )

    valid, issues = verifier.verify_manifest(broken_path)

    assert valid is False
    assert any(
        f"Invalid manifest entry: {malformed_target}" in issue
        and "expected object" in issue
        for issue in issues
    )
    assert any(f"Checksum mismatch: {real}" in issue for issue in issues)


@pytest.mark.parametrize("missing_field", ["checksum", "size"])
def test_verify_manifest_reports_entry_missing_required_field(tmp_path, missing_field):
    import json
    from advanced_validation import IntegrityVerifier

    real = tmp_path / "real.wav"
    write_sine_wave(real)
    verifier = IntegrityVerifier(manifest_dir=tmp_path / "manifests")
    valid_path = verifier.create_manifest([real], "valid")
    entry = json.loads(valid_path.read_text())[str(real)]
    del entry[missing_field]

    broken_path = tmp_path / "broken.json"
    broken_path.write_text(json.dumps({str(real): entry}))

    valid, issues = verifier.verify_manifest(broken_path)

    assert valid is False
    assert issues == [
        f"Invalid manifest entry: {real} (missing {missing_field})"
    ]


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("checksum", None),
        ("checksum", 3),
        ("size", "123"),
        ("size", True),
    ],
)
def test_verify_manifest_reports_entry_field_type(tmp_path, field, bad_value):
    import json
    from advanced_validation import IntegrityVerifier

    real = tmp_path / "real.wav"
    write_sine_wave(real)
    verifier = IntegrityVerifier(manifest_dir=tmp_path / "manifests")
    valid_path = verifier.create_manifest([real], "valid")
    entry = json.loads(valid_path.read_text())[str(real)]
    entry[field] = bad_value

    broken_path = tmp_path / "broken.json"
    broken_path.write_text(json.dumps({str(real): entry}))

    valid, issues = verifier.verify_manifest(broken_path)

    required_type = "str" if field == "checksum" else "int"
    assert valid is False
    assert issues == [
        f"Invalid manifest entry: {real} "
        f"({field} must be {required_type}, got {type(bad_value).__name__})"
    ]


def test_sanitize_preserves_data_after_odd_sized_fmt(tmp_path):
    # The keep path writes the RIFF pad byte for an odd-sized kept chunk but
    # must also consume the source's pad -- otherwise the next chunk header
    # is read one byte early and the data chunk after an odd-sized fmt is
    # stripped (an odd-sized fmt is legal RIFF: size 17 with a pad byte).
    import struct as _st
    from advanced_validation import SanitizationEngine

    fmt = _st.pack("<HHIIHH", 1, 1, 44100, 88200, 2, 16) + b"\x00"
    payload = _st.pack("<4h", 100, 200, 300, 400)
    body = (
        b"fmt "
        + _st.pack("<I", 17)
        + fmt
        + b"\x00"
        + b"data"
        + _st.pack("<I", len(payload))
        + payload
    )
    src = tmp_path / "oddfmt.wav"
    src.write_bytes(b"RIFF" + _st.pack("<I", 4 + len(body)) + b"WAVE" + body)

    dst = tmp_path / "clean.wav"
    SanitizationEngine.sanitize_wav_metadata(src, dst)

    with wave.open(str(dst)) as w:
        assert w.readframes(4) == payload


def test_inspector_does_not_flag_standard_sample_rates(tmp_path):
    # The "Non-standard sample rate" warning is for rates genuinely off the
    # ladder -- a 192 kHz or 32 kHz file is a normal hi-res/broadcast file,
    # not a curiosity, and flagging it lands a false claim in the library
    # metadata personal_config persists.
    import struct as _st

    inspector = DeepFileInspector()

    def _wav_at(rate: int) -> Path:
        fmt = _st.pack("<HHIIHH", 1, 1, rate, rate * 2, 2, 16)
        body = (
            b"fmt "
            + _st.pack("<I", 16)
            + fmt
            + b"data"
            + _st.pack("<I", 4)
            + b"\x00\x00\x00\x00"
        )
        path = tmp_path / f"r{rate}.wav"
        path.write_bytes(b"RIFF" + _st.pack("<I", 4 + len(body)) + b"WAVE" + body)
        return path

    for rate in (32000, 44100, 88200, 192000):
        meta = inspector._validate_wav_structure(_wav_at(rate))
        assert "warning" not in meta, (rate, meta["warning"])

    meta = inspector._validate_wav_structure(_wav_at(12345))
    assert "12345" in meta["warning"]


def test_sanitize_to_same_path_refuses_and_preserves_input(tmp_path):
    # The sanitizer opens the output O_TRUNC inside the same `with` that
    # opens the input for reading, so sanitize(p, p) zeroed the file before
    # the first read -- and then returned success over a 4-byte stub.
    from advanced_validation import SanitizationEngine
    import pytest as _pt

    src = tmp_path / "in.wav"
    write_sine_wave(src)
    before = src.read_bytes()

    with _pt.raises(ValueError, match="same file"):
        SanitizationEngine.sanitize_wav_metadata(src, src)
    assert src.read_bytes() == before


def test_create_manifest_rejects_an_uninspectable_input(tmp_path):
    from advanced_validation import IntegrityVerifier

    directory = tmp_path / "not-a-file"
    directory.mkdir()
    verifier = IntegrityVerifier(manifest_dir=tmp_path / "manifests")

    with pytest.raises(ValueError, match="inspection failed"):
        verifier.create_manifest([directory], "m")
    assert not (tmp_path / "manifests" / "m.json").exists()


def test_verify_manifest_fails_closed_when_target_cannot_be_inspected(tmp_path):
    import json
    from advanced_validation import IntegrityVerifier

    directory = tmp_path / "not-a-file"
    directory.mkdir()
    manifest_path = tmp_path / "legacy.json"
    # This is the shape create_manifest itself used to write for a directory:
    # an empty checksum and size 0. Verification compared those empty values
    # against the failed inspection's empty values and reported integrity OK.
    manifest_path.write_text(
        json.dumps(
            {
                str(directory): {
                    "checksum": "",
                    "size": 0,
                    "file_type": "unknown",
                    "metadata": {},
                }
            }
        )
    )
    verifier = IntegrityVerifier(manifest_dir=tmp_path / "manifests")

    valid, issues = verifier.verify_manifest(manifest_path)

    assert not valid
    assert any("Inspection failed" in issue for issue in issues)


def test_failed_sanitize_write_leaves_no_partial_output(tmp_path, monkeypatch):
    import builtins
    import struct as _st
    from advanced_validation import SanitizationEngine

    fmt = _st.pack("<HHIIHH", 1, 1, 44100, 88200, 2, 16)
    payload = _st.pack("<4h", 100, 200, 300, 400)
    body = (
        b"fmt "
        + _st.pack("<I", 16)
        + fmt
        + b"data"
        + _st.pack("<I", len(payload))
        + payload
    )
    src = tmp_path / "meta.wav"
    src.write_bytes(b"RIFF" + _st.pack("<I", 4 + len(body)) + b"WAVE" + body)
    dst = tmp_path / "clean.wav"
    real_open = builtins.open

    class PartialWriter:
        def __init__(self, path):
            self.handle = real_open(path, "wb")

        def write(self, data):
            self.handle.write(bytes(data)[:1])
            raise OSError("simulated write failure")

        def seek(self, *args):
            return self.handle.seek(*args)

        def tell(self):
            return self.handle.tell()

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            self.handle.close()

    def flaky_open(path, mode="r", *args, **kwargs):
        if mode == "wb" and str(path).startswith(str(tmp_path)):
            return PartialWriter(path)
        return real_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", flaky_open)

    with pytest.raises(OSError, match="simulated write failure"):
        SanitizationEngine.sanitize_wav_metadata(src, dst)
    assert not dst.exists()
    assert not list(tmp_path.glob(".chameleon-normalize-*"))


def test_verify_manifest_rejects_excessive_nesting_as_malformed_input(tmp_path):
    from advanced_validation import IntegrityVerifier

    manifest_path = tmp_path / "deep.json"
    depth = 10000
    manifest_path.write_text('{"x":' + "[" * depth + "0" + "]" * depth + "}")
    verifier = IntegrityVerifier(manifest_dir=tmp_path / "manifests")

    with pytest.raises(ValueError, match="too deeply nested"):
        verifier.verify_manifest(manifest_path)
