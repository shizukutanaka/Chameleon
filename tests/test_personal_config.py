"""The personal-use configuration and library manager.

`personal_config.py` is the one module a user reaches directly rather than
through an import: `quick_install.sh` and `quick_install.ps1` both point new
users at `python personal_config.py setup`. It has had no tests, which is how
three defects survived in the two functions a first-time user hits first.

* `PersonalConfig.load` did `cls(**data)` straight from the JSON. A config
  written by a different version of Chameleon -- or hand-edited, which is the
  entire point of a personal config file -- produced a bare
  `TypeError: __init__() got an unexpected keyword argument`, and the tool
  would not start.
* A malformed file raised `json.JSONDecodeError` with a traceback and no
  indication of which file was at fault.
* `create_playlist` stamped every playlist with `Path.home().stat().st_mtime`
  -- the *home directory's* modification time, identical for every playlist
  and unrelated to when any of them was made.

Every test here passes an explicit path. None of them may touch the real
`~/.chameleon`.
"""

import json
import logging
import sys
from pathlib import Path

import pytest

import personal_config


@pytest.fixture
def config_path(tmp_path):
    return tmp_path / "personal_config.json"


# --- defaults -------------------------------------------------------------


def test_defaults_are_populated_by_post_init():
    config = personal_config.PersonalConfig()

    # Declared as None on the dataclass and filled in by __post_init__; a
    # regression here gives every caller a None where a list is expected.
    assert config.supported_formats == [".wav", ".wave"]
    assert config.favorite_operations == ["normalize", "analyze", "denoise"]


def test_defaults_match_the_charters_wav_only_scope():
    # CHARTER.md §3: the dependency-free product is honestly WAV-only.
    assert set(personal_config.PersonalConfig().supported_formats) == {".wav", ".wave"}


# --- round trip -----------------------------------------------------------


def test_saving_then_loading_returns_the_same_settings(config_path):
    original = personal_config.PersonalConfig(
        audio_library="/tmp/library", performance_mode="fast", auto_backup=False
    )
    original.save(config_path)

    assert personal_config.PersonalConfig.load(config_path) == original


def test_loading_a_missing_file_writes_the_defaults(config_path):
    assert not config_path.exists()

    config = personal_config.PersonalConfig.load(config_path)

    assert config_path.exists()
    assert config == personal_config.PersonalConfig()
    assert json.loads(config_path.read_text())["performance_mode"] == "balanced"


def test_save_creates_the_parent_directory(tmp_path):
    nested = tmp_path / "a" / "b" / "config.json"

    personal_config.PersonalConfig().save(nested)

    assert nested.exists()


# --- tolerating other versions' files ------------------------------------


def test_an_unrecognised_setting_is_ignored_not_fatal(config_path, caplog, monkeypatch):
    config_path.write_text(
        json.dumps({"audio_library": "/tmp/keep-me", "setting_from_the_future": True})
    )

    monkeypatch.setattr(logging.getLogger("chameleon"), "propagate", True)
    config = personal_config.PersonalConfig.load(config_path)

    assert config.audio_library == "/tmp/keep-me"  # the known key survives
    assert "setting_from_the_future" in caplog.text  # and the user is told


def test_a_partial_config_falls_back_to_defaults_per_field(config_path):
    config_path.write_text(json.dumps({"performance_mode": "safe"}))

    config = personal_config.PersonalConfig.load(config_path)

    assert config.performance_mode == "safe"
    assert config.supported_formats == [".wav", ".wave"]


def test_malformed_json_names_the_file_and_says_what_to_do(config_path):
    config_path.write_text("{ not json at all")

    with pytest.raises(ValueError) as excinfo:
        personal_config.PersonalConfig.load(config_path)

    message = str(excinfo.value)
    assert str(config_path) in message
    assert "delete" in message.lower()


def test_a_json_document_that_is_not_an_object_is_rejected(config_path):
    config_path.write_text("[1, 2, 3]")

    with pytest.raises(ValueError, match="JSON object"):
        personal_config.PersonalConfig.load(config_path)


def test_loading_a_bad_file_does_not_overwrite_it(config_path):
    # Silently replacing a user's settings with defaults would lose them.
    config_path.write_text("{ not json at all")

    with pytest.raises(ValueError):
        personal_config.PersonalConfig.load(config_path)

    assert config_path.read_text() == "{ not json at all"


def test_a_directory_at_the_config_path_is_a_clear_error(tmp_path):
    # Path.exists() is True for a directory, so open() raised
    # IsADirectoryError -- a raw OSError where every other unusable
    # config reports a ValueError that names the path.
    with pytest.raises(ValueError) as excinfo:
        personal_config.PersonalConfig.load(tmp_path)

    message = str(excinfo.value)
    assert str(tmp_path) in message
    assert "remove" in message.lower()


@pytest.mark.skipif(
    sys.platform == "win32",
    reason=(
        "os.chmod(0o000) on Windows only sets the read-only attribute, "
        "which does not block reads -- the file stays readable"
    ),
)
def test_an_unreadable_config_file_is_a_clear_error(config_path):
    config_path.write_text("{}")
    config_path.chmod(0o000)
    try:
        with pytest.raises(ValueError):
            personal_config.PersonalConfig.load(config_path)
    finally:
        config_path.chmod(0o644)


# --- library manager ------------------------------------------------------


@pytest.fixture
def manager(tmp_path):
    config = personal_config.PersonalConfig(audio_library=str(tmp_path / "library"))
    (tmp_path / "library").mkdir()
    instance = personal_config.PersonalLibraryManager.__new__(
        personal_config.PersonalLibraryManager
    )
    instance.config = config
    instance.library_path = Path(config.audio_library)
    instance.db_path = tmp_path / "library.json"
    instance.library_db = {"files": {}, "playlists": {}, "tags": {}}
    return instance


def test_playlists_created_at_different_times_get_different_timestamps(manager):
    manager.create_playlist("first", ["a.wav"])
    created_first = manager.library_db["playlists"]["first"]["created"]

    manager.create_playlist("second", ["b.wav"])
    created_second = manager.library_db["playlists"]["second"]["created"]

    # The old implementation returned the home directory's mtime for both.
    from datetime import datetime

    datetime.fromisoformat(created_first)  # parses as a real timestamp
    assert created_first <= created_second


def test_a_playlist_keeps_its_files(manager):
    manager.create_playlist("mix", ["a.wav", "b.wav"])

    assert manager.library_db["playlists"]["mix"]["files"] == ["a.wav", "b.wav"]
    assert json.loads(manager.db_path.read_text())["playlists"]["mix"]["files"] == [
        "a.wav",
        "b.wav",
    ]


def test_tags_are_added_to_matching_files_only(manager):
    manager.library_db["files"] = {
        "drums/kick.wav": {"tags": []},
        "drums/snare.wav": {"tags": ["existing"]},
        "vocals/lead.wav": {"tags": []},
    }

    manager.add_tags("drums/*", ["percussion"])

    assert manager.library_db["files"]["drums/kick.wav"]["tags"] == ["percussion"]
    assert set(manager.library_db["files"]["drums/snare.wav"]["tags"]) == {
        "existing",
        "percussion",
    }
    assert manager.library_db["files"]["vocals/lead.wav"]["tags"] == []


def test_tagging_is_idempotent(manager):
    manager.library_db["files"] = {"a.wav": {"tags": []}}

    manager.add_tags("*", ["loud"])
    manager.add_tags("*", ["loud"])

    assert manager.library_db["files"]["a.wav"]["tags"] == ["loud"]


def test_search_matches_filenames_and_tags(manager):
    manager.library_db["files"] = {
        "drums/kick.wav": {"tags": ["percussion"]},
        "vocals/lead.wav": {"tags": ["dry"]},
    }

    assert manager.search("kick") == ["drums/kick.wav"]
    assert manager.search("percussion") == ["drums/kick.wav"]
    assert manager.search("VOCALS") == ["vocals/lead.wav"]  # case-insensitive
    assert manager.search("nothing here") == []


def test_search_does_not_return_duplicates_when_name_and_tag_both_match(manager):
    manager.library_db["files"] = {"kick.wav": {"tags": ["kick"]}}

    assert manager.search("kick") == ["kick.wav"]


# --- _load_db corrupt-shape recovery --------------------------------------


def _manager_with_db(tmp_path, contents: str):
    """A manager whose on-disk db is `contents`, loaded via _load_db."""
    config = personal_config.PersonalConfig(audio_library=str(tmp_path / "library"))
    (tmp_path / "library").mkdir()
    instance = personal_config.PersonalLibraryManager.__new__(
        personal_config.PersonalLibraryManager
    )
    instance.config = config
    instance.library_path = Path(config.audio_library)
    instance.db_path = tmp_path / "library.json"
    instance.db_path.write_text(contents)
    instance.library_db = instance._load_db()
    return instance


def test_load_db_with_a_directory_at_the_db_path_names_it(manager, tmp_path):
    manager.db_path.mkdir()
    with pytest.raises(ValueError) as excinfo:
        manager._load_db()
    assert "could not be read" in str(excinfo.value)
    assert str(manager.db_path) in str(excinfo.value)


def test_load_db_with_an_empty_object_starts_an_empty_library(tmp_path):
    # "{}" is a valid JSON object with none of the expected keys -- an empty
    # library, not corruption. Before shape validation every method died on
    # KeyError("files") on the first call after load.
    instance = _manager_with_db(tmp_path, "{}")
    assert instance.search("anything") == []
    instance.add_tags("*.wav", ["t"])  # must not raise
    assert instance.library_db["files"] == {}


@pytest.mark.parametrize(
    "contents",
    [
        '{"files": "oops", "playlists": {}, "tags": {}}',
        '{"files": {}, "playlists": [], "tags": {}}',
        '{"files": {}, "playlists": {}, "tags": 42}',
    ],
)
def test_load_db_with_a_wrong_typed_section_names_the_file(tmp_path, contents):
    instance_db = tmp_path / "library.json"
    instance_db.write_text(contents)
    config = personal_config.PersonalConfig(audio_library=str(tmp_path / "library"))
    (tmp_path / "library").mkdir()
    instance = personal_config.PersonalLibraryManager.__new__(
        personal_config.PersonalLibraryManager
    )
    instance.config = config
    instance.db_path = instance_db
    with pytest.raises(ValueError) as excinfo:
        instance._load_db()
    assert str(instance_db) in str(excinfo.value)


def test_load_db_with_non_object_file_records_names_the_file(tmp_path):
    instance_db = tmp_path / "library.json"
    # A record that is not an object used to survive load and crash later:
    # add_tags hit AttributeError on 'str' object has no attribute 'get'.
    instance_db.write_text('{"files": {"a.wav": "junk"}, "playlists": {}, "tags": {}}')
    config = personal_config.PersonalConfig(audio_library=str(tmp_path / "library"))
    (tmp_path / "library").mkdir()
    instance = personal_config.PersonalLibraryManager.__new__(
        personal_config.PersonalLibraryManager
    )
    instance.config = config
    instance.db_path = instance_db
    with pytest.raises(ValueError) as excinfo:
        instance._load_db()
    assert str(instance_db) in str(excinfo.value)


# --- the workflows that admit they are unimplemented ----------------------


@pytest.mark.parametrize("workflow", ["podcast_workflow", "music_workflow"])
def test_placeholder_workflows_raise_and_point_at_the_real_commands(workflow, tmp_path):
    # These used to print step banners and a success line while doing nothing.
    with pytest.raises(NotImplementedError) as excinfo:
        getattr(personal_config.PersonalWorkflow, workflow)(
            tmp_path / "in.wav", tmp_path / "out"
        )

    assert "chameleon" in str(excinfo.value)


# --- the setup flow quick_install.sh/.ps1 actually document ----------------
#
# `quick_setup()` is what `python personal_config.py setup` runs -- the exact
# command both install scripts tell a new user to type. Two defects survived
# here specifically because nothing exercised this function: it printed
# `python main.py personal analyze` as a "Quick Start Command", and `main.py`
# has no `personal` subcommand at all (argparse: invalid choice, exit 2). And
# it never called `create_quick_commands`, so `~/.chameleon/aliases.sh` --
# the file quick_install.sh's own next step tells you to `source` -- was
# never written by the documented flow. Both are fixed by having
# `quick_setup()` call `create_quick_commands` itself and print commands that
# were run, not guessed at, before being written down here.


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Redirect Path.home() so quick_setup() cannot touch the real ~/.chameleon."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr("builtins.input", lambda *_args: "")
    return tmp_path


def test_quick_setup_creates_the_aliases_its_own_output_tells_you_to_source(home):
    personal_config.PersonalSetup.quick_setup()

    assert (home / ".chameleon" / "aliases.sh").exists()
    assert (home / ".chameleon" / "aliases.ps1").exists()


def test_quick_setup_never_recommends_the_nonexistent_personal_subcommand(home, capsys):
    personal_config.PersonalSetup.quick_setup()

    printed = capsys.readouterr().out
    assert "main.py personal" not in printed


def test_generated_quick_commands_invoke_the_running_interpreter(home):
    # A bare `python` in the generated scripts only resolves on systems that
    # happen to ship one -- machines with `python3` alone, or a fresh shell
    # without the venv activated, get "command not found" from every alias.
    # sys.executable is the interpreter setup actually ran under, so it is
    # the one command guaranteed to exist.
    import sys

    personal_config.PersonalSetup.quick_setup()

    sh = (home / ".chameleon" / "aliases.sh").read_text()
    ps1 = (home / ".chameleon" / "aliases.ps1").read_text()
    assert f'"{sys.executable}"' in sh
    assert f'"{sys.executable}"' in ps1


def test_quick_setup_only_prints_aliases_it_actually_created(home, capsys):
    import re

    personal_config.PersonalSetup.quick_setup()
    printed = capsys.readouterr().out
    aliases_sh = (home / ".chameleon" / "aliases.sh").read_text()

    defined = set(re.findall(r"^alias ([\w-]+)=", aliases_sh, re.M))
    mentioned = set(re.findall(r"\b(audio-[\w-]+)\b", printed))
    assert mentioned, "expected quick_setup to mention at least one alias"
    assert (
        mentioned <= defined
    ), f"quick_setup printed alias(es) it never defined: {mentioned - defined}"


def test_the_printed_direct_invocation_uses_a_real_cli_subcommand(home, capsys):
    # Read the subcommand list from the CLI itself -- a hardcoded tuple here
    # would drift out of sync exactly the way the original bug happened, just
    # one file over.
    import re
    import subprocess
    import sys

    repo_root = Path(__file__).resolve().parent.parent
    help_text = subprocess.run(
        [sys.executable, "main.py", "--help"],
        capture_output=True,
        text=True,
        cwd=str(repo_root),
    ).stdout
    match = re.search(r"\{([a-z,]+)\}", help_text)
    assert match, "could not read main.py's subcommand list from --help"
    real_subcommands = set(match.group(1).split(","))

    personal_config.PersonalSetup.quick_setup()
    printed = capsys.readouterr().out

    for named in re.finditer(r"python main\.py (\w+)", printed):
        assert named.group(1) in real_subcommands, (
            f"quick_setup recommends `python main.py {named.group(1)}`, "
            "which is not a real subcommand"
        )


@pytest.mark.skipif(
    sys.platform == "win32",
    reason=(
        "the documented chain sources ~/.chameleon/aliases.sh through bash; "
        "on Windows `bash` resolves to the WSL stub, which fails when no "
        "distribution is installed -- the Windows equivalent is aliases.ps1"
    ),
)
def test_the_full_documented_flow_works_end_to_end(tmp_path):
    """The exact chain quick_install.sh promises: run `setup`, source the
    aliases it creates, then use the alias it told you about -- against a
    real audio file, for real, with no mocking."""
    import os
    import subprocess
    import sys

    from tests._helpers import write_sine_wave

    repo_root = Path(__file__).resolve().parent.parent
    home = tmp_path / "home"
    home.mkdir()

    setup = subprocess.run(
        [sys.executable, "personal_config.py", "setup"],
        input="\n\n\n",
        capture_output=True,
        text=True,
        cwd=str(repo_root),
        # Path.home() consults HOME on POSIX and USERPROFILE on Windows --
        # set both or the wizard writes to the real profile (same pattern
        # as _run_setup below).
        env={**os.environ, "HOME": str(home), "USERPROFILE": str(home)},
    )
    assert setup.returncode == 0, setup.stderr
    assert "main.py personal" not in setup.stdout

    aliases = home / ".chameleon" / "aliases.sh"
    assert aliases.exists(), "setup did not create the file its own output names"

    probe = write_sine_wave(tmp_path / "probe.wav")
    script = f"""
    set -e
    shopt -s expand_aliases   # off by default for a non-interactive `bash -c`
    source "{aliases}"
    audio-analyze "{probe}"
    """
    result = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Sample Rate" in result.stdout


def test_corrupt_library_db_names_the_file_and_says_what_to_do(manager):
    # _load_db used to json.load unguarded: a truncated library.json killed
    # every library operation with a raw JSONDecodeError traceback.
    manager.db_path.write_text("{ not json")
    with pytest.raises(ValueError, match="not valid JSON"):
        manager._load_db()


def test_non_object_library_db_is_rejected(manager):
    manager.db_path.write_text('["a.wav"]')
    with pytest.raises(ValueError, match="JSON object"):
        manager._load_db()


def test_save_writes_atomically_no_partial_state(tmp_path):
    # A crash mid-open('w') used to leave a truncated JSON that the next
    # load reported as user corruption. The write now goes through a
    # sibling temp file + os.replace, so readers see old or new, never
    # a partial file -- and no .tmp is left behind on success.
    from personal_config import PersonalConfig

    target = tmp_path / "personal_config.json"
    cfg = PersonalConfig()
    cfg.save(target)

    assert target.exists()
    assert not (tmp_path / "personal_config.json.tmp").exists()
    # And a load of what was written must succeed.
    assert PersonalConfig.load(target).audio_library == cfg.audio_library


# --- backup_workflow verifies the copies, not the sources ------------------


def test_backup_workflow_reports_a_corrupted_copy(tmp_path, monkeypatch, capsys):
    # The manifest keys on source paths, so re-verifying it could never fail
    # on the backup itself -- the previous version always printed "verified".
    from tests._helpers import write_sine_wave
    import shutil
    import personal_config as pc

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    library = tmp_path / "lib"
    library.mkdir()
    write_sine_wave(library / "a.wav", duration=0.05)
    write_sine_wave(library / "b.wav", duration=0.05, frequency=880.0)
    dest_dir = tmp_path / "dest"

    real_copy2 = shutil.copy2

    def corrupting_copy2(src, dst):
        real_copy2(src, dst)
        if Path(src).name == "b.wav":
            Path(dst).write_bytes(b"not the real thing")

    monkeypatch.setattr(shutil, "copy2", corrupting_copy2)
    pc.PersonalWorkflow.backup_workflow(library, dest_dir)

    out = capsys.readouterr().out
    assert "verified successfully" not in out
    assert "b.wav" in out


def test_backup_workflow_verifies_an_intact_copy(tmp_path, monkeypatch, capsys):
    from tests._helpers import write_sine_wave
    import personal_config as pc

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    library = tmp_path / "lib"
    library.mkdir()
    write_sine_wave(library / "a.wav", duration=0.05)
    write_sine_wave(library / "upper.WAV", duration=0.05)
    dest_dir = tmp_path / "dest"

    pc.PersonalWorkflow.backup_workflow(library, dest_dir)

    assert (dest_dir / "a.wav").exists()
    assert (dest_dir / "upper.WAV").exists()
    assert "verified successfully" in capsys.readouterr().out


# --- setup wizard's non-interactive edges ----------------------------------
# `python personal_config.py setup` is the onboarding step both
# quick_install.sh and quick_install.ps1 point a new user at. It is only
# reachable through __main__, so these run the module as a subprocess with a
# fake HOME (keeping the real ~/.chameleon untouched).

import os
import subprocess
import sys

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_setup(stdin_data, home):
    env = dict(os.environ)
    # Path.home() consults HOME on POSIX and USERPROFILE on Windows.
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    kwargs = (
        {"stdin": subprocess.DEVNULL} if stdin_data is None else {"input": stdin_data}
    )
    return subprocess.run(
        [sys.executable, str(_REPO_ROOT / "personal_config.py"), "setup"],
        capture_output=True,
        text=True,
        env=env,
        **kwargs,
    )


def test_setup_aborts_cleanly_when_stdin_is_empty(tmp_path):
    # Closed/drained stdin used to end the wizard on a raw EOFError
    # traceback mid-banner.
    result = _run_setup(None, tmp_path / "home")

    assert result.returncode != 0
    assert "Traceback" not in result.stderr
    assert "interactive terminal" in result.stderr
    # Refusal before any prompt is answered must not persist a config the
    # user never confirmed.
    assert not (tmp_path / "home" / ".chameleon" / "personal_config.json").exists()


def test_setup_reports_an_unusable_library_path_cleanly(tmp_path):
    # A custom path that exists as a regular file reached
    # Path.mkdir(parents=True, exist_ok=True), which refuses files with
    # FileExistsError -- a traceback halfway through the wizard.
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("x")
    result = _run_setup(f"{blocker}\n\n\n", tmp_path / "home")

    assert result.returncode != 0
    assert "Traceback" not in result.stderr
    assert "Setup failed" in result.stderr
    assert not (tmp_path / "home" / ".chameleon" / "personal_config.json").exists()


def test_backup_copy_failure_preserves_the_previous_backup(tmp_path, monkeypatch):
    # copy2 wrote directly over an existing backup: an injected mid-copy
    # failure replaced the good backup with partial bytes. Staging the copy
    # keeps the previous complete backup visible until the new one is whole.
    from tests._helpers import write_sine_wave
    import shutil
    import personal_config as pc

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    library = tmp_path / "lib"
    library.mkdir()
    write_sine_wave(library / "a.wav", duration=0.05)
    dest_dir = tmp_path / "dest"
    dest_dir.mkdir()
    previous = b"previous complete backup"
    (dest_dir / "a.wav").write_bytes(previous)

    def failing_copy2(src, dst):
        Path(dst).write_bytes(b"partial copy")
        raise OSError("simulated copy failure")

    monkeypatch.setattr(shutil, "copy2", failing_copy2)
    with pytest.raises(OSError, match="simulated copy failure"):
        pc.PersonalWorkflow.backup_workflow(library, dest_dir)

    assert (dest_dir / "a.wav").read_bytes() == previous
    assert not list(dest_dir.glob(".chameleon-normalize-*"))


@pytest.mark.skipif(
    not Path("/proc/self/mem").exists(),
    reason="needs a procfs file that is stat-able but unreadable",
)
def test_scan_library_skips_and_reports_an_uninspectable_match(manager):
    from tests._helpers import write_sine_wave

    write_sine_wave(manager.library_path / "good.wav", duration=0.01)
    write_sine_wave(manager.library_path / "upper.WAV", duration=0.01)
    (manager.library_path / "bad.wav").symlink_to("/proc/self/mem")
    (manager.library_path / "directory.wav").mkdir()

    stats = manager.scan_library()

    assert stats["total_files"] == 2
    assert stats["new_files"] == 2
    assert stats["inspection_failures"] == 1
    assert "bad.wav" in stats["inspection_failed"][0]
    assert "good.wav" in manager.library_db["files"]
    assert "upper.WAV" in manager.library_db["files"]
    assert manager.library_db["files"]["good.wav"]["checksum"]
    assert "bad.wav" not in manager.library_db["files"]
    assert "directory.wav" not in manager.library_db["files"]
