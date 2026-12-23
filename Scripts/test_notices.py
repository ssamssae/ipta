#!/usr/bin/env python3
"""Mac 앱에 든 남의 소프트웨어가 고지에 모두 있는지 보는 검사(check_notices.py)의 시험."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Scripts"))

import check_notices  # noqa: E402

RES = "Contents/Resources/"


def check(name: str, cond: bool) -> int:
    print(("PASS " if cond else "FAIL ") + name)
    return 0 if cond else 1


def main() -> int:
    # 공개 배포본 Ipta-0.1.33-macos.dmg 의 앱에 든 파일.
    released = ["Contents/Info.plist", "Contents/_CodeSignature/CodeResources", "Contents/MacOS/Ipta",
                "Contents/Helpers/ipta-transcriber", "Contents/Helpers/whisper-cli", "Contents/Helpers/llama-server"]
    released += [RES + n for n in ("signing.txt", "whisper-ref.txt", "notarized.txt", "llama-ref.txt",
                                   "AppIcon.icns", "whisper-commit.txt", "arch.txt", "llama-commit.txt")]
    texts = [RES + n for n in ("LICENSE", "THIRD_PARTY_NOTICES.md", "Credits.rtf")]
    texts += [RES + "licenses/" + p.name for p in (ROOT / "licenses").iterdir()]
    build = (ROOT / "Scripts/build.sh").read_text(encoding="utf-8")
    problems = check_notices.mac_problems
    failed = 0
    failed += check("notices, registry and build pins agree", check_notices.repo_problems() == [])
    failed += check("current app is fully listed", problems(released + texts) == [])
    failed += check("0.1.33 without notices is caught", problems(released) != [])
    failed += check("new helper is caught", problems(released + texts + ["Contents/Helpers/ffmpeg"]) != [])
    failed += check("new framework is caught", problems(released + texts + ["Contents/Frameworks/Sparkle.framework/Sparkle"]) != [])
    failed += check("build runs the notice check", 'check_notices.py" --app "$APP"' in build)
    failed += check("About window text is built", "Contents/Resources/Credits.rtf" in build)
    failed += check("notices are copied before signing", build.index("THIRD_PARTY_NOTICES.md") < build.index("codesign --force"))
    print(f"failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
