#!/usr/bin/env python3
"""Cohere engine: hash pins, chunk plan, 30s split, silent pieces skipped."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import wave
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN = (ROOT / "App/Sources/Main.swift").read_text(encoding="utf-8")
ENGINE = (ROOT / "App/Sources/CohereEngine.swift").read_text(encoding="utf-8")

HARNESS = r'''
import Foundation

func writeWAV(_ path: URL, samples: [Int16], rate: Int = 16000) {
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
        let mode = CommandLine.arguments.count > 2 ? CommandLine.arguments[2] : "plan"
        if mode == "plan" {
            let rate = 16000
            var samples = [Int16](repeating: 8000, count: rate * 50)
            let quietAt = Int(28.0 * Double(rate))
            let quietEnd = Int(28.2 * Double(rate))
            for i in quietAt..<quietEnd { samples[i] = 0 }
            let bounds = CohereSpeech.planChunkBounds(samples: samples, rate: rate)
            precondition(bounds.count >= 2, "expected several chunks")
            var cursor = 0
            for bound in bounds {
                precondition(bound.0 == cursor)
                precondition(bound.1 > bound.0)
                precondition(bound.1 - bound.0 <= Int(CohereSpeech.chunkSeconds * Double(rate)))
                cursor = bound.1
            }
            precondition(cursor == samples.count)
            precondition(bounds[0].1 >= quietAt && bounds[0].1 <= quietEnd, "cut not in quiet tail")
            print("PASS plan_chunk_bounds covers the file and cuts on the quiet tail")
            return
        }
        if mode == "chunks" {
            let wav = root.appendingPathComponent("long.wav")
            let out = root.appendingPathComponent("posts")
            try! FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
            let engine = CohereEngine(
                binary: URL(fileURLWithPath: "/usr/bin/python3"),
                textModel: root.appendingPathComponent("text.gguf"),
                audioModel: root.appendingPathComponent("audio.gguf"),
                timeout: 20
            )
            engine.argvBuilder = { port, _ in
                [
                    "/usr/bin/python3",
                    root.appendingPathComponent("chunk_server.py").path,
                    "--port", String(port),
                    "--dir", out.path,
                ]
            }
            let text = try! engine.transcribe(wav: wav)
            engine.cancel()
            let log = (try? String(contentsOf: out.appendingPathComponent("requests.log"), encoding: .utf8)) ?? ""
            let rows = log.split(separator: "\n").filter { !$0.isEmpty }
            precondition(rows.count >= 2, "expected several ordered requests")
            for row in rows {
                let cols = row.split(separator: " ")
                precondition(cols.count >= 4)
                precondition(Double(cols[2])! <= 34.0)
                precondition(cols[3] == "200")
            }
            let seqs = rows.map { Int($0.split(separator: " ")[0])! }
            precondition(seqs == Array(1...seqs.count))
            precondition(text == seqs.map(String.init).joined(separator: " "))
            print("PASS over_30s_is_several_ordered_requests_at_most_34s")
            return
        }
        fatalError("unknown mode \(mode)")
    }
}
'''

CHUNK_SERVER = r'''
import io, os, sys, wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

port = out_dir = None
args = sys.argv[1:]
i = 0
while i < len(args):
    if args[i] == "--port":
        port = int(args[i + 1]); i += 2
    elif args[i] == "--dir":
        out_dir = args[i + 1]; i += 2
    else:
        i += 1
seq = 0

def wav_bytes(body):
    start = body.find(b"RIFF")
    if start < 0 or start + 8 > len(body):
        return b""
    size = int.from_bytes(body[start + 4:start + 8], "little")
    end = start + 8 + size
    return body[start:end] if end <= len(body) else body[start:]

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}')

    def do_POST(self):
        global seq
        n = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(n) if n else b""
        blob = wav_bytes(body)
        frames = 0
        rate = 1
        dur = 0.0
        if blob:
            with wave.open(io.BytesIO(blob), "rb") as audio:
                frames = audio.getnframes()
                rate = audio.getframerate() or 1
                dur = frames / float(rate)
        seq += 1
        this = seq
        too_long = dur > 35.0
        status = 400 if too_long else 200
        with open(os.path.join(out_dir, "%04d.wav" % this), "wb") as handle:
            handle.write(blob)
        with open(os.path.join(out_dir, "requests.log"), "a", encoding="utf-8") as handle:
            handle.write("%d %d %.6f %d\n" % (this, frames, dur, status))
            handle.flush()
            os.fsync(handle.fileno())
        if too_long:
            payload = b'{"error":{"message":"takes a single media chunk, the audio may be too long"}}'
        else:
            payload = ('{"text":"%d"}' % this).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        return

ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
'''


def write_wav(path: Path, samples: list[int], rate: int = 16000) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(array("h", samples).tobytes())


def check(name: str, cond: bool) -> int:
    print(("PASS " if cond else "FAIL ") + name)
    return 0 if cond else 1


def main() -> int:
    failed = 0
    failed += check("cohere text bytes pin", "89_563_136" in MAIN)
    failed += check("cohere audio bytes pin", "383_457_888" in MAIN)
    failed += check("cohere text sha pin", "27564359d217fecf66bbc587108004176dadd4d0bfd7b7bde99013da72caba03" in MAIN)
    failed += check("cohere audio sha pin", "d62d82cb2613505342c83d78e0fee9d4b63aaad858f7c6d71a899e1e1f94c569" in MAIN)
    failed += check("cohere revision pin", "5f9f904d20e6f5184dbf8458400d4782dc272b58" in MAIN)
    failed += check("rms floor 15", "rmsFloor: Double = 15.0" in ENGINE)
    failed += check("chunk 30s", "chunkSeconds: Double = 30.0" in ENGINE)
    with tempfile.TemporaryDirectory(prefix="ipta-cohere-engine-") as tmp:
        folder = Path(tmp)
        (folder / "Harness.swift").write_text(HARNESS, encoding="utf-8")
        (folder / "chunk_server.py").write_text(CHUNK_SERVER, encoding="utf-8")
        binary = folder / "test"
        subprocess.run(
            ["swiftc", "-swift-version", "5", str(ROOT / "App/Sources/CohereEngine.swift"),
             str(folder / "Harness.swift"), "-o", str(binary)],
            check=True,
        )
        plan = subprocess.run([str(binary), str(folder), "plan"], capture_output=True, text=True)
        sys.stdout.write(plan.stdout)
        sys.stderr.write(plan.stderr)
        failed += check("plan_chunk_bounds", plan.returncode == 0)
        write_wav(folder / "long.wav", [8000] * (16000 * 50))
        chunks = subprocess.run([str(binary), str(folder), "chunks"], capture_output=True, text=True, timeout=40)
        sys.stdout.write(chunks.stdout)
        sys.stderr.write(chunks.stderr)
        failed += check("over_30s_is_several_ordered_requests_at_most_34s", chunks.returncode == 0)
        log = folder / "posts" / "requests.log"
        if log.is_file():
            rows = [line.split() for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
            failed += check("chunk requests stay at most 34s", rows and all(float(row[2]) <= 34.0 for row in rows))
            posted = b""
            for path in sorted((folder / "posts").glob("*.wav")):
                with wave.open(str(path), "rb") as audio:
                    posted += audio.readframes(audio.getnframes())
            with wave.open(str(folder / "long.wav"), "rb") as audio:
                original = audio.readframes(audio.getnframes())
            failed += check("chunk pieces cover the original frames", posted == original)
        else:
            failed += check("chunk requests stay at most 34s", False)
            failed += check("chunk pieces cover the original frames", False)
    print(f"failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
