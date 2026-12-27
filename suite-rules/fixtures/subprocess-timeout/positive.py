"""Positive fixture for subprocess-timeout: every wait on a child can last forever."""
import subprocess
import subprocess as sp
from subprocess import Popen, check_output
from typing import Optional


def fetch(repo: str) -> None:
    subprocess.run(["git", "fetch", "origin"], cwd=repo, check=True)


def head(repo: str) -> bytes:
    return check_output(["git", "rev-parse", "HEAD"], cwd=repo)


def build() -> int:
    return sp.call(["make"])


def after_kill() -> None:
    proc = subprocess.Popen(["sleep", "60"], stdout=subprocess.PIPE)
    try:
        proc.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()


def waits() -> int:
    with subprocess.Popen(["make"]) as child:
        return child.wait()


def stop(proc: subprocess.Popen[bytes]) -> None:
    proc.kill()
    proc.wait()


def none_is_no_timeout(cmd: list[str]) -> None:
    subprocess.run(cmd, timeout=None)


def none_after_start(proc: subprocess.Popen[bytes]) -> None:
    proc.wait(timeout=None)


def none_communicate(proc: subprocess.Popen[bytes]) -> None:
    proc.communicate(b"in", None)


def optional_child(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is not None:
        proc.wait()


def optional_child_old_spelling(proc: Optional[Popen] = None) -> None:
    if proc:
        proc.communicate()


def optional_child_quoted(proc: "Popen | None") -> None:
    if proc:
        proc.wait()
