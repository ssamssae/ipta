"""받아 적은 글을 다른 컴퓨터의 입력칸으로 보내는 바깥 명령.

키보드·마우스 하나로 여러 컴퓨터를 쓸 때, 마이크가 있는 컴퓨터 한 대에서 듣고 글만 보낸다.
settings.json 의 `remote_output_command`(글자 목록)가 비어 있으면 아무것도 하지 않는다. 기본은 비어 있다.

약속:
  <명령> begin        녹음을 시작할 때. 첫 줄에 넣을 컴퓨터 이름, 이 컴퓨터면 `local` 을 찍는다.
  <명령> put <이름>   글을 UTF-8 로 표준 입력에 준다. 넣었으면 `pasted`, 복사만 했으면 `copied` 를 찍는다.
"""
from __future__ import annotations

import subprocess
import threading
import time
from typing import Any

from . import info
from .winhide import hidden_kwargs

LOCAL = "local"
BEGIN_SECONDS = 8
PUT_SECONDS = 12


def command_from(data: dict[str, Any]) -> list[str]:
    raw = data.get("remote_output_command")
    if not isinstance(raw, list) or not raw or not all(isinstance(part, str) and part for part in raw):
        return []
    return list(raw)


def _run(command: list[str], text: str | None, timeout: float) -> str:
    done = subprocess.run(
        command,
        input=(text or "").encode("utf-8"),
        capture_output=True,
        timeout=timeout,
        **hidden_kwargs(),
    )
    if done.returncode != 0:
        raise RuntimeError(f"exit {done.returncode}")
    lines = done.stdout.decode("utf-8", errors="replace").split("\n")
    return lines[0].strip()


class RemoteJob:
    """녹음 한 번. 만들면 곧바로 뒤에서 `begin` 을 부른다 — 말하는 동안 길을 열어 둔다."""

    def __init__(self, command: list[str], on_target=None):
        self.command = command
        self._target = ""
        self._ready = threading.Event()
        self._on_target = on_target
        threading.Thread(target=self._begin, daemon=True).start()

    def _begin(self) -> None:
        started = time.monotonic()
        try:
            self._target = _run([*self.command, "begin"], None, BEGIN_SECONDS)
        except Exception as exc:
            info.log(f"remote begin failed type={type(exc).__name__}")
        finally:
            self._ready.set()
        info.log(f"remote begin target={self._target or '-'} elapsed={time.monotonic() - started:.2f}")
        if self._target and self._on_target:
            self._on_target(self._target)

    def target(self) -> str:
        """`local`, 컴퓨터 이름, 알아내지 못했으면 빈 글자."""
        self._ready.wait(timeout=BEGIN_SECONDS + 1)
        return self._target

    def put(self, text: str) -> str:
        """`pasted` / `copied` / 실패면 빈 글자."""
        started = time.monotonic()
        result = ""
        try:
            result = _run([*self.command, "put", self._target], text, PUT_SECONDS)
        except Exception as exc:
            info.log(f"remote put failed type={type(exc).__name__}")
        info.log(f"remote put target={self._target} result={result or '-'} elapsed={time.monotonic() - started:.2f}")
        return result if result in ("pasted", "copied") else ""
