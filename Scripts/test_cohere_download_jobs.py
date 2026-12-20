#!/usr/bin/env python3
"""Background Cohere download must not share the recording job token or cancel path."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = (ROOT / "App/Sources/AppState.swift").read_text(encoding="utf-8")


def check(name: str, cond: bool) -> int:
    print(("PASS " if cond else "FAIL ") + name)
    return 0 if cond else 1


def slice_between(text: str, start: str, end: str) -> str:
    i = text.find(start)
    j = text.find(end, i + len(start) if i >= 0 else 0)
    if i < 0 or j < 0:
        return ""
    return text[i:j]


def main() -> int:
    failed = 0
    download = slice_between(STATE, "func downloadModel()", "func openProviderInstallPage()")
    cancel = slice_between(STATE, "func cancel()", "func stopAndTranscribe()")
    failed += check("downloadJobs token exists", "private var downloadJobs = JobToken()" in STATE)
    failed += check("keepWhisper uses downloadJobs", "job = downloadJobs.bump()" in download)
    failed += check(
        "keepWhisper completion uses downloadJobs",
        "self.downloadJobs.isCurrent(job)" in download,
    )
    failed += check(
        "foreground download still uses jobs",
        "job = jobs.bump()" in download and "self.jobs.isCurrent(job)" in download,
    )
    failed += check(
        "recording start still bumps jobs",
        "let job = jobs.bump()" in slice_between(STATE, "func start(fromHotkey:", "private func actuallyRecord"),
    )
    failed += check(
        "cancel stops download only while phase is downloading",
        "if phase == .downloading" in cancel and "models.cancel()" in cancel,
    )
    failed += check(
        "cancel does not always call models.cancel",
        cancel.count("models.cancel()") == 1,
    )
    failed += check(
        "keepWhisper cancel restores download note",
        "restoreKeepWhisperDownloadNote()" in download,
    )
    failed += check(
        "keepWhisper success still prepares transcriber",
        "self.transcriber.prepare()" in download,
    )
    print(f"failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
