"""Negative fixture for subprocess-timeout: each wait is bounded, waived with its reason, or not a subprocess."""
import asyncio
import subprocess
import threading
from typing import Any


def fetch(repo: str) -> None:
    subprocess.run(["git", "fetch", "origin"], cwd=repo, check=True, timeout=120)


def passes_options(cmd: list[str], **kw: Any) -> None:
    subprocess.run(cmd, **kw)


def after_kill() -> None:
    proc = subprocess.Popen(["sleep", "60"], stdout=subprocess.PIPE)
    try:
        proc.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def positional(proc: subprocess.Popen[bytes]) -> None:
    proc.communicate(b"in", 5)
    proc.wait(5)


def foreground(cmd: list[str]) -> int:
    proc = subprocess.Popen(cmd)
    return proc.wait()  # nosemgrep: subprocess-timeout the wrapper lives as long as the server it starts


async def in_a_loop(cmd: list[str]) -> None:
    proc = await asyncio.create_subprocess_exec(*cmd)
    await asyncio.wait_for(proc.wait(), timeout=5)


def event(done: threading.Event) -> None:
    done.wait()


def optional_child(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is not None:
        proc.wait(timeout=5)


def optional_event(done: threading.Event | None) -> None:
    if done is not None:
        done.wait()


def callers_choice(cmd: list[str], timeout: float | None = None) -> None:
    subprocess.run(cmd, timeout=timeout)
