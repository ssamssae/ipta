#!/usr/bin/env python3
"""Hard-kill the Cohere parent and require the fake llama-server to die within 3s."""
from __future__ import annotations

import os
import select
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = (ROOT / "App/Sources/CohereEngine.swift").read_text(encoding="utf-8")
DELEGATE = (ROOT / "App/Sources/AppDelegate.swift").read_text(encoding="utf-8")
TRANSCRIBER = (ROOT / "App/Sources/Transcriber.swift").read_text(encoding="utf-8")

FAKE_SERVER = r'''
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

port = None
args = sys.argv[1:]
i = 0
while i < len(args):
    if args[i] == "--port":
        port = int(args[i + 1]); i += 2
    else:
        i += 1

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}')

    def log_message(self, *args):
        return

ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
'''

HARNESS = r'''
import Foundation

@main struct Tests {
    static func main() {
        let server = URL(fileURLWithPath: CommandLine.arguments[1])
        let marker = CommandLine.arguments[2]
        let engine = CohereEngine(
            binary: URL(fileURLWithPath: "/usr/bin/python3"),
            textModel: URL(fileURLWithPath: "/tmp/ipta-orphan-text.gguf"),
            audioModel: URL(fileURLWithPath: "/tmp/ipta-orphan-audio.gguf"),
            timeout: 20
        )
        engine.argvBuilder = { port, _ in
            [
                "/usr/bin/python3",
                server.path,
                "--port", String(port),
                "--marker", marker,
            ]
        }
        engine.prepare()
        print("READY pid=\(ProcessInfo.processInfo.processIdentifier)")
        fflush(stdout)
        while true {
            Thread.sleep(forTimeInterval: 1)
        }
    }
}
'''


def check(name: str, cond: bool, detail: str = "") -> int:
    print(("PASS " if cond else "FAIL ") + name + ((" " + detail) if detail else ""))
    return 0 if cond else 1


def pgrep_marker(marker: str) -> list[str]:
    proc = subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True)
    if proc.returncode not in (0, 1):
        return ["pgrep-error"]
    return [line for line in proc.stdout.splitlines() if line.strip()]


def main() -> int:
    failed = 0
    failed += check(
        "applicationWillTerminate shuts down cohere server",
        "func applicationWillTerminate" in DELEGATE
        and "state.transcriber.shutdown()" in DELEGATE,
    )
    failed += check(
        "Transcriber.shutdown cancels cohere",
        "func shutdown()" in TRANSCRIBER and "cohere?.cancel()" in TRANSCRIBER,
    )
    failed += check(
        "parent watchdog armed after server start",
        "armParentWatchdog(serverPID: process.processIdentifier) // IPTA_ORPHAN_WATCHDOG" in ENGINE,
    )
    marker = f"IPTA_ORPHAN_MARK_{os.getpid()}_{int(time.time())}"
    leftover = pgrep_marker(marker)
    if leftover:
        print("FAIL test_orphan_server_dies_with_parent leftover-before")
        return 1
    with tempfile.TemporaryDirectory(prefix="ipta-cohere-orphan-") as tmp:
        folder = Path(tmp)
        (folder / "Harness.swift").write_text(HARNESS, encoding="utf-8")
        (folder / "fake_server.py").write_text(FAKE_SERVER, encoding="utf-8")
        binary = folder / "orphan"
        compile_proc = subprocess.run(
            ["swiftc", "-swift-version", "5", str(ROOT / "App/Sources/CohereEngine.swift"),
             str(folder / "Harness.swift"), "-o", str(binary)],
            capture_output=True, text=True,
        )
        if compile_proc.returncode != 0:
            sys.stderr.write(compile_proc.stdout)
            sys.stderr.write(compile_proc.stderr)
            print("FAIL test_orphan_server_dies_with_parent compile")
            return 1
        parent = subprocess.Popen(
            [str(binary), str(folder / "fake_server.py"), marker],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        ready = False
        deadline = time.time() + 20
        assert parent.stdout is not None
        while time.time() < deadline:
            wait = max(0.05, deadline - time.time())
            readable, _, _ = select.select([parent.stdout], [], [], wait)
            if not readable:
                if parent.poll() is not None:
                    break
                continue
            line = parent.stdout.readline()
            if not line and parent.poll() is not None:
                break
            if line.startswith("READY "):
                ready = True
                break
        if not ready:
            err = parent.stderr.read() if parent.stderr else ""
            parent.kill()
            parent.wait(timeout=5)
            print("FAIL test_orphan_server_dies_with_parent parent-not-ready")
            if err:
                sys.stderr.write(err)
            return 1
        started = pgrep_marker(marker)
        failed += check("fake server running before kill", len(started) >= 1, f"pids={started}")
        os.kill(parent.pid, signal.SIGKILL)
        parent.wait(timeout=5)
        gone_deadline = time.time() + 3
        remaining = pgrep_marker(marker)
        while remaining and time.time() < gone_deadline:
            time.sleep(0.1)
            remaining = pgrep_marker(marker)
        if remaining:
            for pid in remaining:
                try:
                    os.kill(int(pid), signal.SIGKILL)
                except (ValueError, ProcessLookupError, PermissionError):
                    pass
            print(f"FAIL test_orphan_server_dies_with_parent remaining={remaining}")
            failed += 1
        else:
            print("PASS test_orphan_server_dies_with_parent")
    print(f"failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
