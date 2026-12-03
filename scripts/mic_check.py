"""Record from a microphone through the real Linux audio stack.

A cloud runner has no sound card, so this starts a **private** PulseAudio
daemon (its own runtime directory, no modules from the user's session), gives it
a pipe source — the same interface a USB microphone presents to the system — and
records from it at the rate Steward's voice enrolment expects: 16 kHz, mono,
signed 16-bit. If the capture path drops samples, truncates the buffer or
delivers silence, this says so with numbers.

What it does not prove: that a physical microphone is plugged in, unmuted and
picking up a room. That is a site visit, and `steward doctor --voice` on the
customer's machine is the acceptance test for it.

::

    python scripts/mic_check.py --seconds 3

Exit codes: 0 captured and verified, 1 the capture was wrong, 3 no audio stack
on this machine (reported, never faked).
"""

from __future__ import annotations

import argparse
import array
import math
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

RATE = 16000
CHANNELS = 1
TONE_HZ = 440.0
SOURCE = "steward_virtmic"


def _env(runtime: Path) -> dict[str, str]:
    """A sandboxed PulseAudio client environment: never the user's session."""
    env = {**os.environ, "PULSE_RUNTIME_PATH": str(runtime),
           "PULSE_SERVER": f"unix:{runtime / 'native'}"}
    return env


def _run(argv: list[str], env: dict[str, str], timeout: float = 30.0) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, check=False, env=env)


def start_server(runtime: Path, fifo: Path) -> subprocess.Popen | None:
    """Our own daemon: no default config, one pipe source, one null sink.

    ``module-pipe-source`` creates the FIFO itself and refuses to initialise if
    the path already exists, so the file must not be touched first.
    """
    runtime.mkdir(parents=True, exist_ok=True)
    argv = [
        "pulseaudio", "-n", "--daemonize=no", "--exit-idle-time=-1",
        "--load=module-native-protocol-unix",
        (f"--load=module-pipe-source source_name={SOURCE} file={fifo} "
         f"format=s16le rate={RATE} channels={CHANNELS}"),
        "--load=module-null-sink sink_name=steward_check_sink",
    ]
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace",
                            env=_env(runtime))
    env = _env(runtime)
    for _ in range(40):
        if proc.poll() is not None:
            output = proc.stdout.read() if proc.stdout else ""
            print(f"SKIP: private PulseAudio refused to start: {output.strip()[:300]}")
            return None
        if _run(["pactl", "info"], env, timeout=10).returncode == 0:
            return proc
        time.sleep(0.5)
    proc.terminate()
    print("SKIP: private PulseAudio never accepted a client")
    return None


def tone_writer(path: Path, seconds: float, hz: float) -> threading.Thread:
    """Feed the pipe source a tone in real time, 100 ms at a time.

    Pacing matters: writing the whole buffer at once lets PulseAudio pre-fill
    its own queue, and then a reader can be handed three seconds of audio in
    20 ms. That would test a memcpy, not a microphone.
    """
    def _write() -> None:
        total = int(RATE * (seconds + 1.0))
        block = 1600  # 100 ms at 16 kHz
        written = 0
        started = time.monotonic()
        try:
            with path.open("wb", buffering=0) as fifo:
                for start in range(0, total, block):
                    size = min(block, total - start)
                    chunk = array.array("h", (
                        int(12000 * math.sin(2 * math.pi * hz * (start + i) / RATE))
                        for i in range(size)
                    ))
                    fifo.write(chunk.tobytes())
                    written += size
                    ahead = started + written / RATE - time.monotonic()
                    if ahead > 0:
                        time.sleep(ahead)
        except (BrokenPipeError, OSError):
            pass  # the recorder stopped first, which is the normal ending

    thread = threading.Thread(target=_write, daemon=True)
    thread.start()
    return thread


def record(env: dict[str, str], seconds: float) -> tuple[bytes, float]:
    """Read until `seconds` of audio has *arrived*, and time how long that took.

    Counting wall-clock and hoping is not the same test: `parec` needs about a
    second to attach to a pipe source, so a fixed sleep loses the head of the
    stream and looks like a drop. What matters is that the source sustains 16 kHz
    (16 000 samples a second, i.e. 32 000 bytes) for as long as we ask.
    """
    wanted = int(RATE * seconds) * 2
    proc = subprocess.Popen(
        ["parec", f"--device={SOURCE}", "--format=s16le", f"--rate={RATE}",
         f"--channels={CHANNELS}", "--raw", "--latency-msec=20"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
    )
    buffer = bytearray()
    started = time.monotonic()
    deadline = started + seconds * 2.0 + 10.0
    try:
        while len(buffer) < wanted and time.monotonic() < deadline:
            chunk = proc.stdout.read(4096)
            if not chunk:
                break
            buffer.extend(chunk)
    finally:
        elapsed = time.monotonic() - started
        proc.terminate()
        try:
            _, err = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            _, err = proc.communicate(timeout=10)
    if len(buffer) < wanted:
        print(f"parec said: {(err or b'').decode(errors='replace').strip()[:300]}")
    return bytes(buffer[:wanted]), elapsed


def dominant_hz(samples: array.array) -> float:
    best_hz, best_power = 0.0, -1.0
    window = samples[: min(len(samples), RATE)]
    for hz in range(100, 1001, 5):
        re = sum(s * math.cos(2 * math.pi * hz * i / RATE) for i, s in enumerate(window))
        im = sum(s * math.sin(2 * math.pi * hz * i / RATE) for i, s in enumerate(window))
        power = re * re + im * im
        if power > best_power:
            best_hz, best_power = hz, power
    return best_hz


def main() -> int:
    parser = argparse.ArgumentParser(description="Record through a virtual microphone")
    parser.add_argument("--seconds", type=float, default=3.0)
    parser.add_argument("--tone-hz", type=float, default=TONE_HZ)
    args = parser.parse_args()

    if not (shutil.which("pulseaudio") and shutil.which("pactl") and shutil.which("parec")):
        print("SKIP: no PulseAudio tools (apt-get install pulseaudio pulseaudio-utils)")
        return 3

    with tempfile.TemporaryDirectory(prefix="steward-mic-") as raw:
        root = Path(raw)
        runtime = root / "pulse"
        fifo = root / "virtmic.fifo"
        server = start_server(runtime, fifo)
        if server is None:
            return 3
        try:
            tone_writer(fifo, args.seconds, args.tone_hz)
            time.sleep(0.5)  # let the source settle before recording
            pcm, elapsed = record(_env(runtime), args.seconds)
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()

    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) - (len(pcm) % 2)])
    expected = int(RATE * args.seconds)
    captured = len(samples)
    seconds = captured / RATE
    rms = math.sqrt(sum(s * s for s in samples) / captured) if captured else 0.0
    peak = max((abs(s) for s in samples), default=0)

    print(f"device    {SOURCE} (own PulseAudio daemon, {RATE} Hz mono s16le)")
    print(f"captured  {captured} samples = {seconds:.2f}s (asked {args.seconds:.2f}s) "
          f"in {elapsed:.2f}s wall")
    print(f"rate      {captured / elapsed if elapsed else 0:.0f} samples/s "
          f"(needs {RATE})")
    print(f"level     rms {rms:.0f}, peak {peak} of 32767")
    hz = dominant_hz(samples) if captured else 0.0
    if captured:
        print(f"spectrum  peak near {hz:.0f} Hz (tone was {args.tone_hz:.0f} Hz)")

    problems = []
    if captured < expected:
        problems.append(f"only {seconds:.2f}s of {args.seconds:.2f}s arrived")
    if elapsed > args.seconds * 1.6 + 3:
        problems.append(f"the stream took {elapsed:.1f}s to deliver {seconds:.1f}s of audio")
    if elapsed < args.seconds * 0.5:
        problems.append(
            f"{seconds:.1f}s of audio arrived in {elapsed:.1f}s: it was buffered, "
            "not streamed, so this proved nothing about capture")
    if rms < 500:
        problems.append(f"capture is silent (rms {rms:.0f})")
    if peak < 5000:
        problems.append(f"capture is far too quiet (peak {peak})")
    if captured and abs(hz - args.tone_hz) > 25:
        problems.append(f"dominant tone is {hz:.0f} Hz, expected {args.tone_hz:.0f} Hz")

    print()
    if problems:
        for problem in problems:
            print(f"FAIL: {problem}")
        return 1
    print("PASS: 16 kHz mono audio was captured intact from a live source")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
