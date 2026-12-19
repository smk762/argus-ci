"""Positive fixture for subprocess-timeout: every wait on a child can last forever."""
import subprocess
import subprocess as sp
from subprocess import check_output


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
