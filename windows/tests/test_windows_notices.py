#!/usr/bin/env python3
"""EXE 에 든 남의 소프트웨어가 고지에 모두 있는지 보는 검사(Scripts/check_notices.py)의 시험."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(REPO / "Scripts"))

import check_notices  # noqa: E402
from ipta_win import info  # noqa: E402
from ipta_win.selftest import check  # noqa: E402

PORTAUDIO = "_sounddevice_data/portaudio-binaries/"


def main() -> int:
    released = json.loads((ROOT / "tests/fixtures/bundle-0.1.34.json").read_text(encoding="utf-8"))
    modules = set(released["modules"])
    texts = ["LICENSE", "THIRD_PARTY_NOTICES.md"]
    texts += ["licenses/" + p.name for p in (REPO / "licenses").iterdir()]
    good = [f for f in released["files"] if not f.startswith(PORTAUDIO)]
    good += [PORTAUDIO + "libportaudio64bit.dll", PORTAUDIO + "README.md"] + texts

    def problems(files, mods=modules):
        return check_notices.windows_problems(files, mods)

    failed = 0
    failed += check("notices, registry and build pins agree", check_notices.repo_problems() == [])
    failed += check("current bundle is fully listed", problems(good) == [])
    old = problems(released["files"] + texts)
    failed += check("0.1.34 ASIO DLLs are caught", sum("-asio.dll" in p for p in old) == 3)
    failed += check("0.1.34 without notices is caught", len(problems(released["files"])) > len(old))
    failed += check("new binary is caught", problems(good + ["PIL\\_imaging.cp312-win_amd64.pyd"]) != [])
    failed += check("new root binary is caught", problems(good + ["sqlite3.dll"]) != [])
    failed += check("new helper is caught", problems(good + ["Helpers/llama/ggml-vulkan.dll"]) != [])
    failed += check("new module is caught", problems(good, modules | {"pystray"}) == ["고지에 없는 모듈: pystray"])
    failed += check("missing license text is caught", problems([f for f in good if f != "licenses/zlib-1.3.1.txt"]) != [])

    build = (ROOT / "scripts/build_windows.ps1").read_text(encoding="utf-8")
    failed += check("build bundles notices", all(f'"../{n}' in build for n in ("LICENSE", "THIRD_PARTY_NOTICES.md", "licenses")))
    failed += check("build runs the notice check", "check_notices.py --exe $Exe" in build)
    failed += check("build uses the PortAudio hook", '"--additional-hooks-dir", "hooks"' in build)
    failed += check("settings opens the notices", "open_notices" in (ROOT / "ipta_win/ui.py").read_text(encoding="utf-8"))

    before = os.environ.get("IPTA_SUPPORT_DIR")
    with tempfile.TemporaryDirectory() as folder:
        os.environ["IPTA_SUPPORT_DIR"] = folder
        try:
            notice = info.export_notices()
            info.export_notices()
            failed += check("notices are readable outside the EXE", "llama.cpp" in notice.read_text(encoding="utf-8")
                            and (notice.parent / "licenses/python-3.12.10.txt").is_file())
        finally:
            os.environ.pop("IPTA_SUPPORT_DIR") if before is None else os.environ.update(IPTA_SUPPORT_DIR=before)
    print(f"failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
