"""Regression test: core's module-level validator must read the environment.

core.py used to build its shared validator as
``SecurityValidator(SecurityConfig())``, which bypassed
``SecurityConfig.from_environment()`` -- so ``CHAMELEON_TRUSTED_ROOTS``,
the setting README/QUICKSTART point users at, had no effect on the core
processing path: paths outside the trusted roots were silently accepted.

The check runs in a subprocess because the environment variable is read
once, at import time; mutating os.environ in-process cannot reproduce the
real startup conditions.
"""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

_PROBE = textwrap.dedent("""
    import sys
    sys.path.insert(0, {repo!r})
    import core
    inside = core.security_validator.validate_path({inside!r})
    outside = core.security_validator.validate_path({outside!r})
    print(f"inside={{inside}} outside={{outside}}")
    sys.exit(0 if (inside and not outside) else 1)
""")


def test_core_validator_honors_chameleon_trusted_roots(tmp_path):
    trusted = tmp_path / "trusted"
    trusted.mkdir()
    inside_path = trusted / "in.wav"
    inside_path.touch()
    outside_path = tmp_path / "outside.wav"
    outside_path.touch()

    script = _PROBE.format(
        repo=str(REPO_ROOT),
        inside=str(inside_path),
        outside=str(outside_path),
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env={**os.environ, "CHAMELEON_TRUSTED_ROOTS": str(trusted)},
    )

    assert result.returncode == 0, (
        f"core's validator ignored CHAMELEON_TRUSTED_ROOTS: "
        f"stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    assert "inside=True outside=False" in result.stdout
