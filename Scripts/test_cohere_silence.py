#!/usr/bin/env python3
"""Silence gate: 3s digital silence never starts the Cohere server."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HARNESS = r'''
import Foundation

func writeSilence(_ path: URL, seconds: Int, rate: Int = 16000) {
    let samples = [Int16](repeating: 0, count: rate * seconds)
    var payload = Data()
    for sample in samples {
        var le = sample.littleEndian
        withUnsafeBytes(of: &le) { payload.append(contentsOf: $0) }
    }
    let wav = CohereSpeech.WAVPCM(channels: 1, sampleWidth: 2, rate: rate, frames: samples.count, payload: payload)
    try! CohereSpeech.writeWAV(path, wav: wav, payload: payload)
}

func writeTone(_ path: URL, amplitude: Int16, rate: Int = 16000) {
    let samples = [Int16](repeating: amplitude, count: 1600)
    var payload = Data()
    for sample in samples {
        var le = sample.littleEndian
        withUnsafeBytes(of: &le) { payload.append(contentsOf: $0) }
    }
    let wav = CohereSpeech.WAVPCM(channels: 1, sampleWidth: 2, rate: rate, frames: samples.count, payload: payload)
    try! CohereSpeech.writeWAV(path, wav: wav, payload: payload)
}

@main struct Tests {
    static func main() {
        let root = URL(fileURLWithPath: CommandLine.arguments[1])
        let silence = root.appendingPathComponent("silence.wav")
        writeSilence(silence, seconds: 3)
        if CohereSpeech.speechPresent(silence) {
            fputs("FAIL test_silence_skips_server speechPresent true\n", stderr)
            exit(1)
        }
        let started = root.appendingPathComponent("started")
        let engine = CohereEngine(
            binary: URL(fileURLWithPath: "/usr/bin/python3"),
            textModel: root.appendingPathComponent("text.gguf"),
            audioModel: root.appendingPathComponent("audio.gguf")
        )
        engine.argvBuilder = { _, _ in
            FileManager.default.createFile(atPath: started.path, contents: Data())
            return ["/usr/bin/python3", "-c", "import time; time.sleep(30)"]
        }
        let text = try! engine.transcribe(wav: silence)
        engine.cancel()
        if text != "" || FileManager.default.fileExists(atPath: started.path) {
            fputs("FAIL test_silence_skips_server started=\(FileManager.default.fileExists(atPath: started.path)) text=\(text)\n", stderr)
            exit(1)
        }
        if engine.lastReason != "no-speech" {
            fputs("FAIL test_silence_skips_server reason=\(engine.lastReason)\n", stderr)
            exit(1)
        }
        let loud = root.appendingPathComponent("loud.wav")
        writeTone(loud, amplitude: 40)
        if !CohereSpeech.speechPresent(loud) {
            fputs("FAIL quiet bench floor keeps audible samples\n", stderr)
            exit(1)
        }
        let below = root.appendingPathComponent("below.wav")
        writeTone(below, amplitude: 10)
        if CohereSpeech.speechPresent(below) {
            fputs("FAIL below floor should be silence\n", stderr)
            exit(1)
        }
        print("PASS test_silence_skips_server")
    }
}
'''


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="ipta-cohere-silence-") as tmp:
        folder = Path(tmp)
        (folder / "Harness.swift").write_text(HARNESS, encoding="utf-8")
        binary = folder / "test"
        subprocess.run(
            ["swiftc", "-swift-version", "5", str(ROOT / "App/Sources/CohereEngine.swift"),
             str(folder / "Harness.swift"), "-o", str(binary)],
            check=True,
        )
        proc = subprocess.run([str(binary), str(folder)], capture_output=True, text=True, timeout=20)
        sys.stdout.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        if proc.returncode != 0:
            print("FAIL test_silence_skips_server")
            return 1
        if "PASS test_silence_skips_server" not in proc.stdout:
            print("FAIL test_silence_skips_server")
            return 1
        # Keep a tiny wav write so the helper import stays honest if the harness changes.
        silence = folder / "probe.wav"
        with wave.open(str(silence), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * 160)
        print("PASS test_silence_skips_server")
        return 0


if __name__ == "__main__":
    sys.exit(main())
