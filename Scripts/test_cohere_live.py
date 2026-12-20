#!/usr/bin/env python3
"""Live Cohere path: Yuna Korean clip and 3s silence. Uses the build folder server and temp models."""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("MALGYEOL_OUT", ROOT / "dist")) / "Malgyeol.app"
SERVER = APP / "Contents/Helpers/llama-server"
MODELS = Path(os.environ.get("IPTA_COHERE_MODELS_DIR", "/tmp/ipta-t124-models"))
TEXT = MODELS / "cohere-transcribe-2.0-nano-Q8_0.gguf"
AUDIO = MODELS / "mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf"
TEXT_SHA = "27564359d217fecf66bbc587108004176dadd4d0bfd7b7bde99013da72caba03"
AUDIO_SHA = "d62d82cb2613505342c83d78e0fee9d4b63aaad858f7c6d71a899e1e1f94c569"

HARNESS = r'''
import Foundation

@main struct Tests {
    static func main() {
        let wav = URL(fileURLWithPath: CommandLine.arguments[1])
        let server = URL(fileURLWithPath: CommandLine.arguments[2])
        let text = URL(fileURLWithPath: CommandLine.arguments[3])
        let audio = URL(fileURLWithPath: CommandLine.arguments[4])
        let engine = CohereEngine(binary: server, textModel: text, audioModel: audio, timeout: 60)
        let started = Date()
        do {
            let out = try engine.transcribe(wav: wav)
            let elapsed = Date().timeIntervalSince(started)
            print("elapsed=\(String(format: "%.3f", elapsed))")
            print("reason=\(engine.lastReason)")
            print("chunks=\(engine.lastChunks)")
            print("text=\(out)")
            engine.cancel()
        } catch {
            engine.cancel()
            fputs("live transcribe failed \(error)\n", stderr)
            exit(1)
        }
    }
}
'''


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check(name: str, cond: bool, detail: str = "") -> int:
    print(("PASS " if cond else "FAIL ") + name + ((" " + detail) if detail else ""))
    return 0 if cond else 1


def main() -> int:
    failed = 0
    if not SERVER.is_file():
        print("SKIP llama-server missing in build app")
        return 0
    if not TEXT.is_file() or not AUDIO.is_file():
        print(f"SKIP cohere models missing in {MODELS}")
        return 0
    failed += check("text sha256", sha256(TEXT) == TEXT_SHA)
    failed += check("audio sha256", sha256(AUDIO) == AUDIO_SHA)
    failed += check("text bytes", TEXT.stat().st_size == 89_563_136)
    failed += check("audio bytes", AUDIO.stat().st_size == 383_457_888)
    if failed:
        print(f"failed={failed}")
        return 1
    with tempfile.TemporaryDirectory(prefix="ipta-cohere-live-") as tmp:
        folder = Path(tmp)
        (folder / "Harness.swift").write_text(HARNESS, encoding="utf-8")
        binary = folder / "live"
        subprocess.run(
            ["swiftc", "-swift-version", "5", str(ROOT / "App/Sources/CohereEngine.swift"),
             str(folder / "Harness.swift"), "-o", str(binary)],
            check=True,
        )
        aiff = folder / "yuna.aiff"
        wav = folder / "yuna.wav"
        subprocess.run(
            ["say", "-v", "Yuna", "안녕하세요 입타 받아쓰기 시험입니다 오늘은 맑아요", "-o", str(aiff)],
            check=True,
        )
        subprocess.run(
            ["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(aiff), str(wav)],
            check=True,
        )
        started = time.time()
        proc = subprocess.run(
            [str(binary), str(wav), str(SERVER), str(TEXT), str(AUDIO)],
            capture_output=True, text=True, timeout=90,
        )
        wall = time.time() - started
        sys.stdout.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        text = ""
        for line in proc.stdout.splitlines():
            if line.startswith("text="):
                text = line[5:]
        compact = "".join(text.split())
        failed += check("korean clip transcribed", proc.returncode == 0)
        failed += check("korean contains 안녕하세요", "안녕하세요" in compact, text)
        failed += check("korean contains 받아쓰기", "받아쓰기" in compact, text)
        print(f"korean_wall_seconds={wall:.3f}")
        silence = folder / "silence.wav"
        with wave.open(str(silence), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * 16000 * 3)
        quiet = subprocess.run(
            [str(binary), str(silence), str(SERVER), str(TEXT), str(AUDIO)],
            capture_output=True, text=True, timeout=30,
        )
        sys.stdout.write(quiet.stdout)
        sys.stderr.write(quiet.stderr)
        qtext = ""
        qreason = ""
        qchunks = ""
        for line in quiet.stdout.splitlines():
            if line.startswith("text="):
                qtext = line[5:]
            if line.startswith("reason="):
                qreason = line[7:]
            if line.startswith("chunks="):
                qchunks = line[7:]
        failed += check("silence empty", quiet.returncode == 0 and qtext == "")
        failed += check("silence no-speech", qreason == "no-speech")
        failed += check("silence sent no chunks", qchunks == "0")
        long_wav = folder / "long.wav"
        with wave.open(str(wav), "rb") as src:
            frames = src.readframes(src.getnframes())
            rate = src.getframerate()
            width = src.getsampwidth()
            channels = src.getnchannels()
        repeats = max(1, int(35 * rate / max(1, len(frames) // (width * channels))) + 1)
        with wave.open(str(long_wav), "wb") as out:
            out.setnchannels(channels)
            out.setsampwidth(width)
            out.setframerate(rate)
            out.writeframes(frames * repeats)
        with wave.open(str(long_wav), "rb") as audio:
            duration = audio.getnframes() / float(audio.getframerate())
        failed += check("long clip exceeds 30s", duration > 30, f"{duration:.2f}s")
        long_proc = subprocess.run(
            [str(binary), str(long_wav), str(SERVER), str(TEXT), str(AUDIO)],
            capture_output=True, text=True, timeout=120,
        )
        sys.stdout.write(long_proc.stdout)
        sys.stderr.write(long_proc.stderr)
        chunks = 0
        for line in long_proc.stdout.splitlines():
            if line.startswith("chunks="):
                chunks = int(line[7:] or 0)
        failed += check("over_30s_split_into_chunks", long_proc.returncode == 0 and chunks >= 2, f"chunks={chunks}")
    print(f"failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
