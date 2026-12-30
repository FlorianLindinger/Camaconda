"""Run hook checks in disposable Git checkouts of the index or pushed commit tips.

Only the temporary repository is written: no stash, checkout, staging, or commit in the source.
A temporary repository shares the source objects and retains its refs for leak and release checks.
Checkout-index applies the submitted .gitattributes and the caller's checkout line-ending policy.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, Generator, List, Optional, Tuple

import _git
from _paths import PROJECT_ROOT, VENV_PYTHON

LAUNCHER = Path("code/pyapp/DONT_CHANGE")
SNAPSHOT_ENV = "PYAPP_CHECKING_GIT_SNAPSHOT"
MAIN_REF = "refs/heads/main"


def clean_environment() -> Dict[str, str]:
    """Git hook variables must not redirect commands in the temporary repo to the source index."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    # Author/committer overrides describe the attempted commit, rather than a repository location.
    for key in (
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_AUTHOR_DATE",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
        "GIT_COMMITTER_DATE",
    ):
        if key in os.environ:
            env[key] = os.environ[key]
    env.pop("PYAPP_SETTINGS_PUSH_REFS", None)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def git(
    root: Path, *arguments: str, data: Optional[bytes] = None, optional: bool = False, source_index: bool = False
) -> bytes:
    """A fixed Git operation; callers never ask this helper to mutate the source repo."""
    env = clean_environment()
    if source_index and "GIT_INDEX_FILE" in os.environ:
        # Partial/path-only commits may give the hook a temporary index rather than .git/index.
        env["GIT_INDEX_FILE"] = str(Path(os.environ["GIT_INDEX_FILE"]).absolute())
    return _git.output(
        root,
        *arguments,
        data=data,
        readable_paths=False,
        empty_on_failure=optional,
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def validate_entries(entries: bytes) -> None:
    """Fail closed on unresolved merges and entries whose contents cannot be isolated here."""
    for entry in entries.split(b"\0"):
        if not entry:
            continue
        metadata, name = entry.split(b"\t", 1)
        mode, _object_id, stage = metadata.split()
        if stage != b"0":
            raise RuntimeError("Resolve the staged merge conflict before checking: " + name.decode("utf-8", "replace"))
        if mode not in (b"100644", b"100755"):
            raise RuntimeError(
                "Snapshot checks require regular files (no symlinks/submodules): " + name.decode("utf-8", "replace")
            )


def _share_repository(root: Path, target: Path) -> None:
    """Reference the local objects and copy the refs without launching an upload-pack shell."""
    locations = git(
        root,
        "rev-parse",
        "--show-object-format",
        "--path-format=absolute",
        "--git-path",
        "objects",
        "--git-path",
        "shallow",
    )
    object_format, objects, shallow = locations.decode("utf-8").splitlines()
    git_dir = target / ".git"
    git(target, "init", "--quiet", "--template=", f"--object-format={object_format}")
    git(target, "config", "core.hooksPath", str(git_dir / "disabled-hooks"))
    (git_dir / "objects" / "info" / "alternates").write_bytes((Path(objects).as_posix() + "\n").encode("utf-8"))
    if Path(shallow).is_file():
        shutil.copyfile(shallow, git_dir / "shallow")

    # Keep refs/remotes as they are. Treating every source branch as published to a new origin
    # would weaken the first-push leak check.
    updates = []
    aliases = []
    refs = git(root, "for-each-ref", "--format=%(objectname) %(refname) %(symref)")
    for line in refs.splitlines():
        object_id, name, *destination = line.split()
        if destination:
            aliases.append((name.decode("utf-8"), destination[0].decode("utf-8")))
        else:
            updates.append(b"create " + name + b" " + object_id + b"\n")
    git(target, "update-ref", "--stdin", data=b"".join(updates))
    for alias, destination_name in aliases:
        git(target, "symbolic-ref", alias, destination_name)

    head = git(root, "symbolic-ref", "--quiet", "HEAD", optional=True).decode("utf-8").strip()
    if head:
        git(target, "symbolic-ref", "HEAD", head)
    else:
        revision = git(root, "rev-parse", "HEAD").decode("ascii").strip()
        git(target, "update-ref", "--no-deref", "HEAD", revision)


@contextlib.contextmanager
def checkout(root: Path, revision: Optional[str] = None) -> Generator[Path, None, None]:
    """A submitted checkout: None exports the index; a revision exports that immutable commit.

    The generated directory and its .git metadata are owned by TemporaryDirectory, which removes
    only that directory on exit. Shared object access is read-only; writes stay in the snapshot.
    """
    entries = git(root, "ls-files", "--stage", "-z", source_index=True) if revision is None else None
    if entries is not None:
        # git add -N records a placeholder that git commit deliberately omits. It must not
        # become an empty submitted file merely because ls-files includes it.
        visible = set(
            git(root, "diff", "--cached", "--name-only", "-z", "--ita-visible-in-index", source_index=True).split(b"\0")
        )
        submitted = set(
            git(root, "diff", "--cached", "--name-only", "-z", "--ita-invisible-in-index", source_index=True).split(
                b"\0"
            )
        )
        placeholders = visible - submitted
        entries = (
            b"\0".join(
                entry for entry in entries.split(b"\0") if entry and entry.split(b"\t", 1)[1] not in placeholders
            )
            + b"\0"
        )
        validate_entries(entries)
    with tempfile.TemporaryDirectory(prefix="pyapp-check-") as folder:
        target = Path(folder) / "repo"
        target.mkdir()
        _share_repository(root, target)
        for key in ("core.autocrlf", "core.eol", "core.symlinks", "user.name", "user.email", "remote.origin.url"):
            value = git(root, "config", "--get", key, optional=True).decode("utf-8").strip()
            if value:
                git(target, "config", key, value)
            elif key == "remote.origin.url":
                git(target, "config", "--unset", key, optional=True)
        if revision is None:
            git(target, "read-tree", "--empty")
            git(target, "update-index", "-z", "--index-info", data=entries)
        else:
            # Detached HEAD ensures code/tests that inspect HEAD see the exact pushed tip,
            # including a branch other than the one currently checked out in the source.
            git(target, "update-ref", "--no-deref", "HEAD", revision)
            git(target, "read-tree", "--reset", revision)
            validate_entries(git(target, "ls-files", "--stage", "-z"))
        git(target, "checkout-index", "--all", "--force")
        yield target


def run(
    root: Path, snapshot: Path, command: List[str], *, refs: Optional[str] = None, scope: Optional[str] = None
) -> int:
    """Run submitted check code/configuration; retain diagnostics after the checkout is removed."""
    env = clean_environment()
    env[SNAPSHOT_ENV] = "1"
    completed = subprocess.run(  # noqa: S603
        command,
        cwd=snapshot,
        env=env,
        input=refs.encode("utf-8") if refs is not None else None,
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )
    output = (completed.stdout + completed.stderr).decode("utf-8", "replace")
    # Links must remain usable after cleanup. The scope label explains that line
    # numbers/content belong to the submitted snapshot, which may differ from the editor.
    output = output.replace(snapshot.as_uri(), root.as_uri())
    output = output.replace(str(snapshot), str(root)).replace(snapshot.as_posix(), root.as_posix())
    if output.strip():
        lines = output.strip().splitlines()
        # Editors use the first line as the failure headline: keep its actionable cause first.
        print(lines[0], file=sys.stderr)
        if scope:
            print(scope, file=sys.stderr)
        if len(lines) > 1:
            print("\n".join(lines[1:]), file=sys.stderr)
    elif scope:
        print(scope, file=sys.stderr)
    return completed.returncode


def commit_checks(root: Path = PROJECT_ROOT) -> int:
    """Check the index with the launcher checks and the optional app checks on main."""
    branch = git(root, "symbolic-ref", "--quiet", "HEAD", optional=True).decode("utf-8", "replace").strip()
    app_checks = _app_check_options(root, "pre-commit") if branch == MAIN_REF else None
    with checkout(root) as snapshot:
        source = snapshot / LAUNCHER / "pyapp_tools" / "src"
        commands = (
            [sys.executable, "-B", str(source / "check_git_leaks.py"), "--committing"],
            [sys.executable, "-B", str(source / "check_staged_ruff.py")],
            [
                sys.executable,
                "-B",
                str(snapshot / LAUNCHER / "scripts" / "settings" / "settings_defaults.py"),
                "--staged",
            ],
            [sys.executable, "-B", str(source / "check_protected.py")],
        )
        if app_checks is not None:
            commands += (_app_check_command(root, snapshot, app_checks),)
        for command in commands:
            code = run(root, snapshot, command)
            if code:
                print(
                    "Commit checks used the staged snapshot. Locations refer to staged content; "
                    'click "Show Command Output" for details.',
                    file=sys.stderr,
                )
                return code
    return 0


def push_checks(refs: str, root: Path = PROJECT_ROOT) -> int:
    """Run the complete submitted pre-push pipeline for every distinct non-deletion local tip."""
    revisions: Dict[str, bool] = {}
    for line in refs.splitlines():
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) != 4:
            raise ValueError("Invalid pre-push input: expected four fields per ref.")
        _, revision, destination, _ = fields
        # rev-parse rejects non-commit/tag targets before any submitted Python is executed.
        if set(revision) == {"0"}:
            continue
        resolved = git(root, "rev-parse", "--verify", "--end-of-options", revision + "^{commit}").decode().strip()
        revisions[resolved] = revisions.get(resolved, False) or destination == MAIN_REF

    app_checks = _app_check_options(root, "pre-push") if any(revisions.values()) else None
    for revision, targets_main in revisions.items():
        with checkout(root, revision) as snapshot:
            checker = snapshot / LAUNCHER / "pyapp_tools" / "src" / "check_all.py"
            code = run(
                root,
                snapshot,
                [sys.executable, "-B", str(checker), "--pushing"],
                refs=refs,
                scope=f"Checked submitted commit {revision} (isolated checkout).",
            )
            if code:
                return code
            if targets_main and app_checks is not None:
                code = run(root, snapshot, _app_check_command(root, snapshot, app_checks, pushing=True))
                if code:
                    return code
    return 0


def main() -> int:
    if sys.argv[1:] != ["--committing"]:
        raise SystemExit("Usage: git_snapshot.py --committing")
    return commit_checks()


# --- Private helpers ---


def _app_check_options(root: Path, hook: str) -> Optional[Tuple[bool, str]]:
    """Read app checker preferences from the source clone for the selected hook."""
    if _local_config(root, "pyapp.checkAppOnMain", "--type=bool") != "true":
        return None

    timing = _local_config(root, "pyapp.appCheckTiming").lower() or "pre-commit"
    if timing not in ("pre-commit", "pre-push", "both"):
        raise ValueError("pyapp.appCheckTiming must be pre-commit, pre-push, or both")
    if timing not in (hook, "both"):
        return None

    ruff = _local_config(root, "pyapp.checkAppRuff", "--type=bool") != "false"
    pyrefly = _local_config(root, "pyapp.appPyreflyPreset").lower() or "project"
    presets = ("project", "off", "basic", "default", "strict", "all")
    if pyrefly not in presets:
        raise ValueError(f"pyapp.appPyreflyPreset must be one of {', '.join(presets)}")
    return (ruff, pyrefly) if ruff or pyrefly != "off" else None


def _app_check_command(root: Path, snapshot: Path, options: Tuple[bool, str], *, pushing: bool = False) -> List[str]:
    ruff, pyrefly = options
    checker = snapshot / LAUNCHER / "pyapp_tools" / "src" / "check_app.py"
    python = root / VENV_PYTHON.relative_to(PROJECT_ROOT)
    interpreter = str(python) if python.is_file() else sys.executable
    command = [sys.executable, "-B", str(checker), interpreter, str(ruff), pyrefly]
    if pushing:
        command.append("--pushing")
    return command


def _local_config(root: Path, key: str, *options: str) -> str:
    return (
        _git.output(root, "config", "--local", *options, "--get", key, ok_codes=(0, 1), env=clean_environment())
        .decode("utf-8")
        .strip()
    )


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print(
            f'Commit blocked: Could not check staged snapshot: {error}. Click "Show Command Output" for details.',
            file=sys.stderr,
        )
        raise SystemExit(1) from None
