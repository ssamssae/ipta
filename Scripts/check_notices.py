#!/usr/bin/env python3
"""나눠 줄 묶음에 든 남의 소프트웨어가 모두 고지에 있는지 확인한다.

  python Scripts/check_notices.py                  고지 글과 빌드 설정의 판만 확인
  python Scripts/check_notices.py --exe IPTA.exe   Windows EXE (PyInstaller 필요)
  python Scripts/check_notices.py --app 입타.app    Mac 앱

목록에 없는 파일·모듈이 나오면 실패한다. 고치는 순서: 원본 저장소의 그 판에서 라이선스 글을
licenses/ 로 가져오고, THIRD_PARTY_NOTICES.md 에 적고, licenses/components.json 에 넣는다.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from fnmatch import fnmatchcase
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LICENSES = ROOT / "licenses"
NOTICES = ROOT / "THIRD_PARTY_NOTICES.md"
# Python 3.12 표준 모듈이지만 3.14 의 sys.stdlib_module_names 에는 없는 이름.
OLD_STDLIB = {"_compression"}


def load() -> dict:
    return json.loads((LICENSES / "components.json").read_text(encoding="utf-8"))


def _known(name: str, patterns: list[str]) -> bool:
    return any(fnmatchcase(name.lower(), pattern.lower()) for pattern in patterns)


def windows_problems(files: list[str], modules: set[str], data: dict | None = None) -> list[str]:
    data = data or load()
    parts = data["components"]
    patterns = data["own"]["windows"] + [p for c in parts for p in c.get("windows", [])]
    allowed = set(data["own"]["modules"]) | {m for c in parts for m in c.get("modules", [])}
    allowed |= set(sys.stdlib_module_names) | OLD_STDLIB
    names = [f.replace("\\", "/") for f in files]
    problems = [f"고지에 없는 파일: {n}" for n in names if not _known(n, patterns)]
    problems += [f"고지에 없는 모듈: {m}" for m in sorted(modules - allowed)]
    return problems + _missing_texts(set(names), "", data)


def mac_problems(files: list[str], data: dict | None = None) -> list[str]:
    data = data or load()
    patterns = data["own"]["mac"] + [p for c in data["components"] for p in c.get("mac", [])]
    problems = [f"고지에 없는 파일: {f}" for f in files if not _known(f, patterns)]
    return problems + _missing_texts(set(files), "Contents/Resources/", data)


def _missing_texts(names: set[str], prefix: str, data: dict) -> list[str]:
    need = ["LICENSE", "THIRD_PARTY_NOTICES.md"]
    need += sorted({"licenses/" + t for c in data["components"] for t in c["texts"]})
    return [f"묶음에 고지 글이 없음: {n}" for n in need if prefix + n not in names]


def repo_problems(data: dict | None = None) -> list[str]:
    """고지 글, 부품 목록, 빌드 설정의 판이 서로 맞는지 본다."""
    data = data or load()
    notice = NOTICES.read_text(encoding="utf-8")
    problems = []
    listed = {t for c in data["components"] for t in c["texts"]} | {"openai-whisper.txt", "components.json"}
    for extra in sorted({p.name for p in LICENSES.iterdir()} - listed):
        problems.append(f"components.json 에 없는 글: licenses/{extra}")
    for c in data["components"]:
        if c["name"] not in notice:
            problems.append(f"THIRD_PARTY_NOTICES.md 에 이름이 없음: {c['name']}")
        for version in (c["version"], c.get("windows_version", "")):
            if version and version not in notice:
                problems.append(f"THIRD_PARTY_NOTICES.md 에 판이 없음: {c['name']} {version}")
        for text in c["texts"]:
            path = LICENSES / text
            if not path.is_file() or path.stat().st_size < 500:
                problems.append(f"라이선스 글이 없음: licenses/{text}")
            if f"`{text}`" not in notice and f"licenses/{text}" not in notice:
                problems.append(f"THIRD_PARTY_NOTICES.md 가 가리키지 않음: licenses/{text}")
    by = {c["name"]: c for c in data["components"]}
    mac = (ROOT / "Scripts/build.sh").read_text(encoding="utf-8")
    win = (ROOT / "windows/scripts/build_windows.ps1").read_text(encoding="utf-8")
    flow = (ROOT / ".github/workflows/windows-release.yml").read_text(encoding="utf-8")
    reqs = (ROOT / "windows/requirements-windows.txt").read_text(encoding="utf-8")
    pins = [
        ("Scripts/build.sh whisper.cpp", re.search(r"WHISPER_REF:-([^}]+)", mac), by["whisper.cpp"]["version"]),
        ("Scripts/build.sh llama.cpp", re.search(r"LLAMA_REF:-([^}]+)", mac), by["llama.cpp"]["version"]),
        ("build_windows.ps1 llama.cpp", re.search(r"releases/download/([^/]+)/", win), by["llama.cpp"]["version"]),
        ("windows-release.yml whisper.cpp", re.search(r"--branch (\S+) \S*whisper", flow), by["whisper.cpp"]["windows_version"]),
        ("build_windows.ps1 pyinstaller", re.search(r"pyinstaller==([\w.]+)", win), by["PyInstaller"]["version"]),
    ]
    for c in data["components"]:
        if c.get("pip") and c["pip"] != "pyinstaller":
            pins.append((f"requirements-windows.txt {c['pip']}", re.search(rf"(?m)^{c['pip']}==(\S+)", reqs), c["version"]))
    for where, found, want in pins:
        got = found.group(1) if found else "없음"
        if got != want:
            problems.append(f"판이 고지와 다름: {where} = {got}, 고지 = {want}")
    return problems


def read_exe(path: Path) -> tuple[list[str], set[str]]:
    from PyInstaller.archive.readers import CArchiveReader

    archive = CArchiveReader(str(path))
    files, modules = [], set()
    for name, entry in archive.toc.items():
        kind = entry[-1]
        if kind in ("b", "x", "Z", "d", "n"):
            files.append(name)
        elif kind == "z":
            modules |= {m.split(".")[0] for m in archive.open_embedded_archive(name).toc}
    return files, {m for m in modules if not m.startswith("pyi")}


def built_with_problems(data: dict) -> list[str]:
    """이 컴퓨터의 Python 과 꾸러미 판이 고지와 같은지 본다(EXE 를 만든 자리에서만 뜻이 있다)."""
    import platform
    import ssl
    from importlib.metadata import version

    problems = []
    for c in data["components"]:
        got = c["version"]
        if c.get("pip"):
            got = version(c["pip"])
        elif c["name"] == "Python":
            got = platform.python_version()
        elif c["name"] == "OpenSSL":
            got = ssl.OPENSSL_VERSION.split()[1]
        if got != c["version"]:
            problems.append(f"판이 고지와 다름: {c['name']} = {got}, 고지 = {c['version']}")
    return problems


def app_link_problems(app: Path) -> list[str]:
    problems = []
    for binary in [app / "Contents/MacOS/Ipta", *sorted((app / "Contents/Helpers").iterdir())]:
        out = subprocess.run(["/usr/bin/otool", "-arch", "all", "-L", str(binary)], capture_output=True, text=True, check=True).stdout
        for line in out.splitlines():
            if line.startswith("\t") and not line.strip().startswith(("/usr/lib/", "/System/Library/")):
                problems.append(f"고지에 없는 라이브러리: {binary.name} -> {line.split()[0]}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--app", type=Path)
    args = parser.parse_args()
    data = load()
    problems = repo_problems(data)
    if args.exe:
        files, modules = read_exe(args.exe)
        print(f"files={len(files)} modules={len(modules)}")
        problems += windows_problems(files, modules, data) + built_with_problems(data)
    if args.app:
        files = [p.relative_to(args.app).as_posix() for p in args.app.rglob("*") if p.is_file() or p.is_symlink()]
        print(f"files={len(files)}")
        problems += mac_problems(files, data) + app_link_problems(args.app)
    for problem in problems:
        print("FAIL " + problem)
    print("고지 확인: " + ("통과" if not problems else f"문제 {len(problems)}개. 고치는 순서는 Scripts/check_notices.py 맨 위에 있습니다."))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
