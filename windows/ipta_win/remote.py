"""받아 적은 글을 다른 컴퓨터의 입력칸으로 보내는 바깥 명령.

키보드·마우스 하나로 여러 컴퓨터를 쓸 때, 마이크가 있는 컴퓨터 한 대에서 듣고 글만 보낸다.
settings.json 의 `remote_output_command`(글자 목록)가 비어 있으면 아무것도 하지 않는다. 기본은 비어 있다.

약속:
  <명령> begin        녹음을 시작할 때. 첫 줄에 넣을 컴퓨터 이름, 이 컴퓨터면 `local` 을 찍는다.
  <명령> put <이름>   글을 UTF-8 로 표준 입력에 준다. 넣었으면 `pasted`, 복사만 했으면 `copied` 를 찍는다.
  <명령> hud <이름>   녹음하는 동안 떠 있다. 표준 입력으로 「<단계> <소리 크기 0~1>」 줄을 받다가 `end <결과>` 를 받고 끝난다.
                      그 컴퓨터 화면에 듣는 중이라고 보여 주는 데 쓴다. 지원하지 않으면 바로 끝나도 된다.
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
HUD_STEP_SECONDS = 0.08
HUD_WAIT_SECONDS = 15
ACTIVE = ("recording", "transcribing", "polishing")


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

    def __init__(self, command: list[str], on_target=None, state=None):
        self.command = command
        self._state = state          # () -> (단계, 소리 크기). 없으면 화면 표시를 하지 않는다
        self._result = ""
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
        if self._target and self._target != LOCAL and self._state:
            self._show()

    def finish(self, result: str) -> None:
        self._result = result or "failed"

    def _show(self) -> None:
        """소리를 받는 쪽을 멈추게 하지 않도록 이 스레드에서만 보낸다. 표시가 안 되어도 받아쓰기는 그대로 간다."""
        try:
            hud = subprocess.Popen(
                [*self.command, "hud", self._target],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                **hidden_kwargs(),
            )
        except Exception as exc:
            info.log(f"remote hud failed type={type(exc).__name__}")
            return
        waited = 0.0
        try:
            while not self._result:
                phase, level = self._state()
                if phase in ACTIVE:
                    hud.stdin.write(f"{phase} {min(1.0, max(0.0, level)):.2f}\n".encode())
                    hud.stdin.flush()
                elif phase == "idle" and waited < HUD_WAIT_SECONDS:
                    waited += HUD_STEP_SECONDS      # 글을 보내는 중. finish() 를 기다린다
                else:
                    self._result = phase if phase in ("cancel", "error") else "failed"
                    break
                time.sleep(HUD_STEP_SECONDS)
            hud.stdin.write(f"end {self._result}\n".encode())
            hud.stdin.close()
        except (OSError, ValueError):
            pass                                    # 표시 창이 먼저 끝났다
        try:
            hud.wait(timeout=8)
        except subprocess.TimeoutExpired:
            hud.kill()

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
