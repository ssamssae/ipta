#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from ipta_win.selftest import check

MASTER = REPO / "App" / "Resources" / "icon_1024.png"
ICNS = REPO / "App" / "Resources" / "AppIcon.icns"
ICO = ROOT / "ipta.ico"

# 홈페이지에 공개한 그림(product-icons/ipta-002a4f57-1024.png). 그림을 바꾸면 이 값도 바꾼다.
PUBLISHED_SHA256 = "002a4f57f387b064f844738684cd4c43508c1834dd7043874134d7410d7c82c3"
ICNS_SIZES = {
    (512, 512, 2), (512, 512, 1), (256, 256, 2), (256, 256, 1),
    (128, 128, 2), (128, 128, 1), (32, 32, 2), (16, 16, 2),
}
# macOS 가 이 ARGB 칸(16px·32px 1배)의 마지막 반복 구간을 버려 아이콘 아래쪽에 노란 띠가 생긴다.
ICNS_BANNED = {"ic04", "ic05"}
ICO_SIZES = {(n, n) for n in (16, 24, 32, 48, 64, 128, 256)}
MAX_COLOR_GAP = 12.0


def icns_chunks(data: bytes) -> list[str]:
    """icns 의 칸 이름을 바이트로 직접 읽는다. Pillow 는 ic04·ic05 를 목록에 내지 않는다."""
    if data[:4] != b"icns" or struct.unpack(">I", data[4:8])[0] != len(data):
        raise ValueError("bad icns header")
    names, pos = [], 8
    while pos < len(data):
        name, length = struct.unpack(">4sI", data[pos:pos + 8])
        if length < 8 or pos + length > len(data):
            raise ValueError(f"bad icns chunk {name!r} at {pos}")
        names.append(name.decode("latin-1"))
        pos += length
    return names


def color_gap(frame, master) -> float:
    """불투명한 부분만 master 와 겹쳐 본 평균 색 차이(0~255). 여백과 둥근 모서리는 뺀다."""
    from PIL import Image, ImageChops, ImageStat

    frame = frame.convert("RGBA")
    solid = frame.getchannel("A").point(lambda v: 255 if v >= 250 else 0)
    box = solid.getbbox()
    if box is None:
        return 255.0
    ref = master.resize((box[2] - box[0], box[3] - box[1]), Image.Resampling.LANCZOS)
    diff = ImageChops.difference(frame.convert("RGB").crop(box), ref)
    return sum(ImageStat.Stat(diff, solid.crop(box)).mean) / 3


def main() -> int:
    failed = 0
    digest = hashlib.sha256(MASTER.read_bytes()).hexdigest()
    failed += check("icon_1024 is the published picture", digest == PUBLISHED_SHA256)
    banned = sorted(ICNS_BANNED & set(icns_chunks(ICNS.read_bytes())))
    failed += check(f"icns has no 1x ARGB chunk, found={banned}", not banned)

    try:
        from PIL import Image
    except ImportError:
        print("SKIP bundle checks: Pillow is not installed")
        print(f"failed={failed}")
        return 1 if failed else 0

    master = Image.open(MASTER).convert("RGB")
    failed += check("icon_1024 is 1024px", master.size == (1024, 1024))

    icns = Image.open(ICNS)
    ico = Image.open(ICO)
    icns_sizes = set(icns.info["sizes"])
    ico_sizes = set(ico.info["sizes"])
    failed += check(f"icns has every size, missing={sorted(ICNS_SIZES - icns_sizes)}", ICNS_SIZES <= icns_sizes)
    failed += check(f"ico has every size, missing={sorted(ICO_SIZES - ico_sizes)}", ICO_SIZES <= ico_sizes)

    for name, sizes, getimage in (("icns", icns_sizes, icns.icns.getimage), ("ico", ico_sizes, ico.ico.getimage)):
        for size in sorted(sizes, reverse=True):
            gap = color_gap(getimage(size), master)
            failed += check(f"{name} {size} matches icon_1024, gap={gap:.1f}", gap <= MAX_COLOR_GAP)

    print(f"failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
