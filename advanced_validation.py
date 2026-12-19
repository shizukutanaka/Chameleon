#!/usr/bin/env python3
"""
Advanced Validation Module
Deep WAV/file-structure inspection: magic-number validation, container
integrity checks, and tamper detection (see DeepFileInspector). This is NOT
a malware/signature scanner — it validates that a file really is the audio
container it claims to be, it does not detect malicious payloads.
"""

import os
import struct
import hashlib
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
import logging

from security_validator import atomic_output_path

logger = logging.getLogger("chameleon.validation")


@dataclass
class FileValidationResult:
    """Result of file validation"""

    is_valid: bool
    file_type: str
    size_bytes: int
    checksum_sha256: str
    warnings: List[str]
    errors: List[str]
    metadata: Dict


class DeepFileInspector:
    """Deep file inspection for security validation"""

    # WAV file magic numbers
    WAV_MAGIC = {b"RIFF": "WAV", b"RIFX": "WAV_BIG_ENDIAN"}

    # Signatures that make a file executable -- and only do so at offset 0.
    # `MZ` in the middle of a WAV is two PCM samples; `MZ` at the start is a
    # Windows binary wearing a .wav extension.
    EXECUTABLE_SIGNATURES = [
        (b"MZ", "DOS/Windows executable"),
        (b"\x7fELF", "Linux executable"),
        (b"#!", "shell script"),
    ]

    # Markup and code fragments. These matter in a container's *text* regions,
    # where another tool might read and render them -- never in the `data`
    # chunk, which holds arbitrary sample values by definition.
    TEXT_PATTERNS = [
        (b"<?php", "PHP code"),
        (b"<script", "JavaScript"),
        (b"<html", "HTML content"),
        (b"import ", "Python import"),
        (b"eval(", "code evaluation"),
        (b"exec(", "code execution"),
        (b"system(", "system command"),
    ]

    # Retained for callers that referenced the old flat list.
    SUSPICIOUS_PATTERNS = [
        pattern for pattern, _ in EXECUTABLE_SIGNATURES + TEXT_PATTERNS
    ]

    def __init__(self, max_scan_bytes: int = 10 * 1024 * 1024):
        self.max_scan_bytes = max_scan_bytes

    def inspect_file(self, file_path: Path) -> FileValidationResult:
        """Perform deep inspection of file"""
        return self._inspect(file_path, checksum=True)

    def validate_for_processing(self, file_path: Path) -> FileValidationResult:
        """Lightweight format validation for the default batch/load path.

        Identical to ``inspect_file`` except it skips the full-file SHA-256
        checksum (``checksum_sha256`` is left empty), so it does not impose a
        whole-file read on every file in a batch. ``is_valid`` carries the same
        meaning as ``inspect_file``: it is False only when the magic number does
        not identify a real WAV container (e.g. an executable renamed to .wav).
        Suspicious byte patterns inside the data are reported as *warnings*, not
        errors — a WAV's PCM payload can legitimately contain those byte
        sequences — so callers should log them, not reject on them.
        """
        return self._inspect(file_path, checksum=False)

    def _inspect(self, file_path: Path, *, checksum: bool) -> FileValidationResult:
        """Shared pipeline of ``inspect_file`` and ``validate_for_processing``."""

        warnings: List[str] = []
        errors: List[str] = []
        metadata: Dict = {}

        try:
            stats = file_path.stat()
            size = stats.st_size

            checksum_sha256 = self._calculate_checksum(file_path) if checksum else ""

            file_type = self._identify_file_type(file_path)

            if file_type not in ("WAV", "WAV_BIG_ENDIAN"):
                errors.append(f"Invalid file type: {file_type}")

            suspicious = self._scan_for_suspicious_content(file_path)
            if suspicious:
                warnings.extend(
                    [
                        f"Suspicious pattern: {p.decode('latin1', errors='ignore')}"
                        for p in suspicious
                    ]
                )

            if file_type.startswith("WAV"):
                metadata.update(self._validate_wav_structure(file_path))

            if stats.st_mode & 0o111:  # Executable bit set
                warnings.append("File has executable permissions")

            if file_path.name.startswith("."):  # Hidden file (Unix)
                warnings.append("Hidden file")

            return FileValidationResult(
                is_valid=len(errors) == 0,
                file_type=file_type,
                size_bytes=size,
                checksum_sha256=checksum_sha256,
                warnings=warnings,
                errors=errors,
                metadata=metadata,
            )

        except Exception as e:
            logger.error(
                f"{'Inspection' if checksum else 'Format validation'} failed: {e}"
            )
            return FileValidationResult(
                is_valid=False,
                file_type="UNKNOWN",
                size_bytes=0,
                checksum_sha256="",
                warnings=[],
                errors=[str(e)],
                metadata={},
            )

    def _calculate_checksum(self, file_path: Path) -> str:
        """Calculate SHA-256 checksum"""

        sha256 = hashlib.sha256()

        with open(file_path, "rb") as f:
            # Read in chunks for large files
            for chunk in iter(lambda: f.read(8192), b""):
                sha256.update(chunk)

        return sha256.hexdigest()

    def _identify_file_type(self, file_path: Path) -> str:
        """Identify file type by magic number"""

        with open(file_path, "rb") as f:
            header = f.read(12)

        # Check WAV magic numbers
        for magic, file_type in self.WAV_MAGIC.items():
            if header.startswith(magic):
                # Verify WAVE format
                if header[8:12] == b"WAVE":
                    return file_type

        return "UNKNOWN"

    def _scan_for_suspicious_content(self, file_path: Path) -> List[bytes]:
        """Look for injected code where injected code could actually mean something.

        This used to search the whole file -- up to 10 MB, PCM payload included
        -- for every pattern in one flat list. Two of those patterns are two
        bytes long, so in 16-bit audio each has roughly a 1-in-65,536 chance at
        every offset, which is to say it is a near-certainty in any real
        recording. Measured on ordinary content: a 1-second sine, a 10-second
        sine and 10 seconds of white noise all reported `Suspicious pattern:
        #!`. A check that fires on almost everything is worse than no check,
        because a genuine hit arrives looking exactly like the other thousand.

        The patterns are not interchangeable, so they are no longer treated as
        if they were:

        * `MZ`, `\x7fELF` and `#!` make a file executable, and only at offset
          0. Elsewhere they are two or four bytes of audio.
        * Markup and code fragments matter in the container's text regions --
          RIFF's `LIST`/`INFO` chunks, where a player might read them -- and
          never inside `data`, whose contents are arbitrary sample values.

        A file that is not RIFF at all gets the whole scanned prefix searched:
        nothing in it is audio, so there is no payload to exempt.
        """
        found_patterns: List[bytes] = []
        scan_size = min(self.max_scan_bytes, file_path.stat().st_size)
        if scan_size <= 0:
            return found_patterns

        # A plain read, not an mmap: the window is capped at 10 MB, so there
        # is nothing to gain from mapping, and mmap brings failure modes a
        # read does not have -- ENOMEM under a low address-space limit, and
        # a ValueError on an empty file (observed in CI: Errno 12 under
        # memory pressure silently emptied every warning).
        try:
            with open(file_path, "rb") as f:
                data = f.read(scan_size)
        except OSError as e:
            logger.warning(f"Suspicious content scan failed: {e}")
            return found_patterns

        for signature, _description in self.EXECUTABLE_SIGNATURES:
            if data.startswith(signature):
                found_patterns.append(signature)

        for region in self._non_audio_regions(data):
            for pattern, _description in self.TEXT_PATTERNS:
                if pattern in region and pattern not in found_patterns:
                    found_patterns.append(pattern)

        return found_patterns

    def _non_audio_regions(self, data: bytes) -> List[bytes]:
        """The parts of the buffer that are not PCM samples.

        For a RIFF file: the header plus every chunk except `data`. For
        anything else: all of it.
        """
        if data[:4] not in (b"RIFF", b"RIFX"):
            return [data]

        regions = [data[:12]]
        offset = 12
        limit = len(data)

        while offset + 8 <= limit:
            chunk_id = data[offset : offset + 4]
            try:
                chunk_size = struct.unpack("<I", data[offset + 4 : offset + 8])[0]
            except struct.error:
                break

            body_start = offset + 8
            body_end = min(body_start + chunk_size, limit)
            if body_end < body_start:  # size field overflowed
                break

            regions.append(data[offset:body_start])  # the chunk header
            if chunk_id != b"data":
                regions.append(data[body_start:body_end])

            offset = body_end + (chunk_size % 2)  # RIFF pads odd-sized chunks
            if chunk_size == 0 and chunk_id != b"data":
                offset = body_start  # never stall on a zero-size chunk
                break

        return regions

    def _validate_wav_structure(self, file_path: Path) -> Dict:
        """Validate WAV file structure"""

        metadata = {}

        try:
            with open(file_path, "rb") as f:
                # Read RIFF header
                riff_header = f.read(12)

                if len(riff_header) < 12:
                    return {"error": "Truncated RIFF header"}

                file_size = struct.unpack("<I", riff_header[4:8])[0]
                metadata["declared_size"] = file_size

                # Parse chunks
                chunks_found = []
                while True:
                    chunk_header = f.read(8)
                    if len(chunk_header) < 8:
                        break

                    chunk_id = chunk_header[:4]
                    chunk_size = struct.unpack("<I", chunk_header[4:8])[0]

                    chunks_found.append(chunk_id.decode("latin1", errors="ignore"))

                    if chunk_id == b"fmt ":
                        # Parse format chunk
                        fmt_data = f.read(min(chunk_size, 40))
                        if len(fmt_data) >= 16:
                            format_tag, channels, sample_rate, _, _, bits_per_sample = (
                                struct.unpack("<HHIIHH", fmt_data[:16])
                            )

                            metadata.update(
                                {
                                    "format_tag": format_tag,
                                    "channels": channels,
                                    "sample_rate": sample_rate,
                                    "bits_per_sample": bits_per_sample,
                                }
                            )

                            # Validate format
                            if format_tag != 1:  # PCM
                                metadata["warning"] = f"Non-PCM format: {format_tag}"

                            if channels < 1 or channels > 8:
                                metadata["warning"] = (
                                    f"Unusual channel count: {channels}"
                                )

                            # The full standard ladder: telephony/broadcast
                            # (8k-32k), consumer (44.1k/48k and halves), and
                            # the hi-res multiples up to 192k. Anything off
                            # the ladder -- 12345 Hz, say -- is the warning.
                            if sample_rate not in (
                                8000,
                                11025,
                                16000,
                                22050,
                                24000,
                                32000,
                                44100,
                                48000,
                                88200,
                                96000,
                                176400,
                                192000,
                            ):
                                metadata["warning"] = (
                                    f"Non-standard sample rate: {sample_rate}"
                                )

                        # Skip any unread remainder of an oversized fmt body.
                        remainder = chunk_size - len(fmt_data)
                        if remainder > 0:
                            f.seek(remainder, 1)

                    else:
                        # Skip other chunks
                        f.seek(chunk_size, 1)

                    if chunk_size % 2 == 1:
                        f.seek(1, 1)  # RIFF pad byte after odd-sized chunks

                metadata["chunks"] = chunks_found

                # Verify required chunks
                if "fmt " not in chunks_found:
                    metadata["error"] = "Missing fmt chunk"
                if "data" not in chunks_found:
                    metadata["error"] = "Missing data chunk"

        except Exception as e:
            metadata["error"] = str(e)

        return metadata


class IntegrityVerifier:
    """File integrity verification and tamper detection"""

    def __init__(self, manifest_dir: Optional[Path] = None):
        self.manifest_dir = manifest_dir or Path.home() / ".chameleon" / "manifests"
        self.manifest_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    def create_manifest(self, files: List[Path], manifest_name: str) -> Path:
        """Create integrity manifest for files"""

        manifest = {}

        for file_path in files:
            if not file_path.exists():
                # A skipped path is excluded from the manifest AND from
                # verify_manifest's "Missing:" reporting -- the caller
                # believed N files were tracked and gets N-1. Warn so the
                # omission is visible.
                logger.warning("Skipping non-existent file in manifest: %s", file_path)
                continue

            inspector = DeepFileInspector()
            result = inspector.inspect_file(file_path)
            if not result.checksum_sha256:
                detail = "; ".join(result.errors) or "no checksum produced"
                raise ValueError(
                    f"Cannot create manifest entry for {file_path}: "
                    f"inspection failed ({detail})"
                )

            manifest[str(file_path)] = {
                "checksum": result.checksum_sha256,
                "size": result.size_bytes,
                "file_type": result.file_type,
                "metadata": result.metadata,
            }

        # Save manifest atomically: a torn write leaves a corrupt JSON that
        # would fail every future verify for a reason the user cannot see.
        manifest_path = self.manifest_dir / f"{manifest_name}.json"
        import json

        tmp_path = manifest_path.with_suffix(manifest_path.suffix + ".tmp")
        with open(tmp_path, "w") as f:
            json.dump(manifest, f, indent=2)
        os.replace(tmp_path, manifest_path)

        os.chmod(manifest_path, 0o600)
        logger.info(f"Manifest created: {manifest_path}")

        return manifest_path

    def verify_manifest(self, manifest_path: Path) -> Tuple[bool, List[str]]:
        """Verify files against manifest"""

        import json

        try:
            with open(manifest_path, "r") as f:
                manifest = json.load(f)
        except RecursionError as exc:
            raise ValueError(
                f"Manifest '{manifest_path}' is too deeply nested to parse "
                "on this Python runtime"
            ) from exc

        if not isinstance(manifest, dict):
            raise ValueError(
                "Manifest top-level must be an object, "
                f"got {type(manifest).__name__}"
            )

        all_valid = True
        issues = []

        for file_path_str, expected in manifest.items():
            file_path = Path(file_path_str)

            if not isinstance(expected, dict):
                all_valid = False
                issues.append(
                    f"Invalid manifest entry: {file_path} "
                    f"(expected object, got {type(expected).__name__})"
                )
                continue

            missing_fields = [
                field for field in ("checksum", "size") if field not in expected
            ]
            if missing_fields:
                all_valid = False
                issues.append(
                    f"Invalid manifest entry: {file_path} "
                    f"(missing {', '.join(missing_fields)})"
                )
                continue

            type_errors = []
            if not isinstance(expected["checksum"], str):
                type_errors.append(
                    "checksum must be str, "
                    f"got {type(expected['checksum']).__name__}"
                )
            if not isinstance(expected["size"], int) or isinstance(
                expected["size"], bool
            ):
                type_errors.append(
                    f"size must be int, got {type(expected['size']).__name__}"
                )
            if type_errors:
                all_valid = False
                issues.append(
                    f"Invalid manifest entry: {file_path} "
                    f"({'; '.join(type_errors)})"
                )
                continue

            if not file_path.exists():
                all_valid = False
                issues.append(f"Missing: {file_path}")
                continue

            # Verify checksum
            inspector = DeepFileInspector()
            result = inspector.inspect_file(file_path)
            if not result.checksum_sha256:
                all_valid = False
                detail = "; ".join(result.errors) or "no checksum produced"
                issues.append(f"Inspection failed: {file_path} ({detail})")
                continue

            if result.checksum_sha256 != expected["checksum"]:
                all_valid = False
                issues.append(f"Checksum mismatch: {file_path}")

            if result.size_bytes != expected["size"]:
                all_valid = False
                issues.append(f"Size mismatch: {file_path}")

        return all_valid, issues


class SanitizationEngine:
    """File sanitization and content cleaning"""

    @staticmethod
    def sanitize_wav_metadata(file_path: Path, output_path: Path) -> None:
        """Remove metadata chunks from WAV file"""

        KEEP_CHUNKS = {b"RIFF", b"WAVE", b"fmt ", b"data"}

        # The `with` below opens the output O_TRUNC alongside the input:
        # a same-file pair would zero the source before its first read and
        # then report success over a 4-byte stub (verified). Refuse it.
        try:
            if os.path.samefile(file_path, output_path):
                raise ValueError(
                    "input and output paths are the same file; "
                    "in-place sanitization is not supported"
                )
        except OSError:
            # A nonexistent output can never be the input's file.
            pass

        with open(file_path, "rb") as infile, atomic_output_path(
            output_path
        ) as staged_output_path, open(staged_output_path, "wb") as outfile:
            # Read and write RIFF header
            riff_header = infile.read(12)
            outfile.write(riff_header[:4])  # RIFF

            # We'll update size later
            size_pos = outfile.tell()
            outfile.write(b"\x00\x00\x00\x00")  # Placeholder

            outfile.write(riff_header[8:12])  # WAVE

            total_size = 4  # WAVE tag

            # Process chunks
            while True:
                chunk_header = infile.read(8)
                if len(chunk_header) < 8:
                    break

                chunk_id = chunk_header[:4]
                chunk_size = struct.unpack("<I", chunk_header[4:8])[0]

                # Only keep essential chunks
                if chunk_id in KEEP_CHUNKS:
                    outfile.write(chunk_header)
                    chunk_data = infile.read(chunk_size)
                    outfile.write(chunk_data)
                    total_size += 8 + chunk_size

                    # Pad to even boundary -- and consume the source's pad
                    # byte too: leaving it unread makes the next header
                    # start one byte early, desyncing the chunk walk the
                    # same way an unconsumed pad on the skip path did.
                    if chunk_size % 2:
                        infile.read(1)
                        outfile.write(b"\x00")
                        total_size += 1
                else:
                    # Skip metadata chunk -- including its RIFF pad byte,
                    # otherwise the next header is read one byte early and
                    # the chunk walk desyncs (an odd-sized LIST once made
                    # the data chunk vanish).
                    infile.seek(chunk_size + (chunk_size % 2), 1)
                    logger.info(
                        f"Removed chunk: {chunk_id.decode('latin1', errors='ignore')}"
                    )

            # Update file size
            outfile.seek(size_pos)
            outfile.write(struct.pack("<I", total_size))

        os.chmod(output_path, 0o600)
        logger.info(f"Sanitized: {file_path} -> {output_path}")


if __name__ == "__main__":
    print("Testing Advanced Validation Module...")

    # The whole self-test runs inside a temp directory: it used to create
    # test_validation.wav / test_sanitized.wav in the CWD (clobbering a
    # same-named user file on the way) and leave a test_manifest.json in
    # ~/.chameleon/manifests. Nothing should persist now.
    import tempfile

    with tempfile.TemporaryDirectory() as scratch:
        scratch = Path(scratch)

        # Create test WAV file
        from validation_test import create_test_wav

        test_file = scratch / "test_validation.wav"
        create_test_wav(str(test_file))

        # Test deep inspection
        inspector = DeepFileInspector()
        result = inspector.inspect_file(test_file)

        print(f"\nValidation Result:")
        print(f"  Valid: {result.is_valid}")
        print(f"  Type: {result.file_type}")
        print(f"  Size: {result.size_bytes}")
        print(f"  Checksum: {result.checksum_sha256[:16]}...")
        print(f"  Warnings: {result.warnings}")
        print(f"  Metadata: {result.metadata}")

        # Test manifest creation
        verifier = IntegrityVerifier(manifest_dir=scratch)
        manifest_path = verifier.create_manifest([test_file], "test_manifest")
        print(f"\nManifest created: {manifest_path}")

        # Verify manifest
        valid, issues = verifier.verify_manifest(manifest_path)
        print(f"Verification: {valid}, Issues: {issues}")

        # Test sanitization
        sanitized_file = scratch / "test_sanitized.wav"
        SanitizationEngine.sanitize_wav_metadata(test_file, sanitized_file)

    print("\nAdvanced validation tests completed")
