"""The microphone half of voice identity, with a no-retention guarantee.

Until now Steward could score a clip, but nothing watched a microphone: every
deployment had to wire its own audio pipeline, and the most common real failure
(a laptop mic enrolled, a kitchen array deployed) stayed invisible until someone
complained.

This is a supervised listener: one device, an energy VAD, one utterance at a
time, posted to ``/v1/signals/voice`` and forgotten.

The privacy claim is structural, not a policy statement:

* Audio lives in a bounded in-memory queue (``MAX_QUEUE``) and a single segment
  buffer. There is no path that writes a clip to disk — the HTTP body carries
  base64 WAV, and the daemon deletes its temporary file before replying.
* When the queue is full the oldest segment is **dropped**, not spilled. A
  listener that cannot keep up loses data instead of growing without bound.
* ``--self-test`` prints what it heard, who matched, and how long identification
  took; it never saves the audio it used.

Live capture needs the optional extra: ``pip install -e ".[listen]"``.
File mode (``--wav``) needs nothing beyond the base install and is how CI proves
the VAD segments real speech.
"""

from __future__ import annotations

import base64
import io
import math
import struct
import time
import wave
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

SAMPLE_RATE = 16_000
FRAME_MS = 30
FRAME_BYTES = SAMPLE_RATE * FRAME_MS // 1000 * 2  # 16-bit mono
MAX_QUEUE = 4
MAX_SEGMENT_MS = 10_000


class ListenerUnavailable(RuntimeError):
    """Raised when live capture needs a package that is not installed."""


def rms_db(frame: bytes) -> float:
    count = len(frame) // 2
    if count == 0:
        return -120.0
    samples = struct.unpack(f"<{count}h", frame[: count * 2])
    mean_square = sum(s * s for s in samples) / count
    if mean_square <= 0:
        return -120.0
    return 20.0 * math.log10(math.sqrt(mean_square) / 32768.0)


def _resample(pcm: bytes, source_rate: int, target_rate: int = SAMPLE_RATE) -> bytes:
    """Linear resampling, only when numpy is present.

    A microphone at 48 kHz is the norm; refusing to handle it would make the
    default device unusable. numpy already arrives with the voice extra.
    """
    if source_rate == target_rate:
        return pcm
    try:
        import numpy as np
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise ListenerUnavailable(
            f"audio is {source_rate} Hz; install numpy to resample to {target_rate} Hz "
            "or record at 16 kHz mono"
        ) from exc
    samples = np.frombuffer(pcm, dtype="<i2").astype("float32")
    duration = samples.size / source_rate
    target_count = round(duration * target_rate)
    if target_count <= 0:
        return b""
    source_x = np.linspace(0.0, duration, samples.size, endpoint=False)
    target_x = np.linspace(0.0, duration, target_count, endpoint=False)
    out = np.interp(target_x, source_x, samples)
    return np.clip(out, -32768, 32767).astype("<i2").tobytes()


def read_pcm16(path: str | Path) -> bytes:
    """Read any common clip to 16 kHz mono 16-bit PCM, in memory."""
    path = Path(path)
    # soundfile handles float WAV, FLAC and OGG; the stdlib handles plain PCM.
    try:
        import soundfile  # type: ignore

        data, rate = soundfile.read(str(path), dtype="int16", always_2d=True)
        frames = data.mean(axis=1) if data.shape[1] > 1 else data[:, 0]
        return _resample(frames.astype("<i2").tobytes(), int(rate))
    except ImportError:
        pass

    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        raw = handle.readframes(handle.getnframes())
    if width != 2:
        raise ListenerUnavailable(
            f"{path} is {width * 8}-bit; convert it to 16-bit PCM first "
            "(or install the `voice` extra, which brings soundfile)"
        )
    if channels > 1:
        samples = struct.unpack(f"<{len(raw) // 2}h", raw)
        mono = [
            int(sum(samples[i:i + channels]) / channels)
            for i in range(0, len(samples), channels)
        ]
        raw = struct.pack(f"<{len(mono)}h", *mono)
    return _resample(raw, rate)


def to_wav_bytes(pcm: bytes, rate: int = SAMPLE_RATE) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(pcm)
    return buffer.getvalue()


def to_b64_wav(pcm: bytes, rate: int = SAMPLE_RATE) -> str:
    return base64.b64encode(to_wav_bytes(pcm, rate)).decode("ascii")


@dataclass(frozen=True)
class Segment:
    pcm: bytes
    started_at: float
    duration_s: float
    peak_db: float

    def b64(self) -> str:
        return to_b64_wav(self.pcm)


class Segmenter:
    """Energy VAD: frames in, utterances out.

    Not a speech model. It is deliberately simple so its failure modes are
    legible: a fan can hold the gate open, and the ``max_segment_ms`` ceiling
    bounds the damage. The identity layer's weights, not the VAD, decide what an
    utterance means.
    """

    def __init__(
        self,
        *,
        threshold_db: float = -38.0,
        min_speech_ms: int = 350,
        end_silence_ms: int = 600,
        pre_roll_ms: int = 240,
    ) -> None:
        self.threshold_db = threshold_db
        self.min_speech_frames = max(1, min_speech_ms // FRAME_MS)
        self.end_silence_frames = max(1, end_silence_ms // FRAME_MS)
        self.pre_roll_frames = max(0, pre_roll_ms // FRAME_MS)
        self.max_frames = max(1, MAX_SEGMENT_MS // FRAME_MS)
        self._pre_roll: list[bytes] = []
        self._speech: list[bytes] = []
        self._silence = 0
        self._peak = -120.0
        self._started_at = 0.0

    def push(self, frame: bytes, now: float) -> list[Segment]:
        level = rms_db(frame)
        speaking = level >= self.threshold_db
        out: list[Segment] = []

        if not self._speech:
            if speaking:
                self._speech = self._pre_roll + [frame]
                self._pre_roll = []
                self._silence = 0
                self._peak = level
                self._started_at = now - len(self._speech) * FRAME_MS / 1000
            else:
                self._pre_roll.append(frame)
                if len(self._pre_roll) > self.pre_roll_frames:
                    self._pre_roll.pop(0)
            return out

        self._speech.append(frame)
        self._peak = max(self._peak, level)
        self._silence = 0 if speaking else self._silence + 1
        if self._silence >= self.end_silence_frames or len(self._speech) >= self.max_frames:
            segment = self._cut()
            if segment is not None:
                out.append(segment)
        return out

    def flush(self) -> list[Segment]:
        if not self._speech:
            return []
        segment = self._cut()
        return [segment] if segment is not None else []

    def _cut(self) -> Segment | None:
        frames = self._speech
        self._speech = []
        self._silence = 0
        # Trim trailing silence, keep at least the speech that triggered it.
        if self._silence:
            frames = frames[: len(frames) - self._silence]
        if len(frames) < self.min_speech_frames:
            # A click, a door, a single frame of noise: not an utterance. It is
            # dropped rather than emitted as an empty segment, so a caller never
            # has to distinguish "silence" from "a very short sound".
            return None
        pcm = b"".join(frames)
        return Segment(
            pcm=pcm,
            started_at=self._started_at,
            duration_s=len(pcm) / (SAMPLE_RATE * 2),
            peak_db=round(self._peak, 1),
        )


class Listener:
    """Feed frames; get segments. Bounded memory by construction."""

    def __init__(
        self,
        on_segment: Callable[[Segment], dict],
        segmenter: Segmenter | None = None,
        *,
        on_event: Callable[[str], None] | None = None,
    ) -> None:
        self.segmenter = segmenter or Segmenter()
        self.on_segment = on_segment
        self.on_event = on_event or (lambda _message: None)
        self.segments = 0
        self.dropped = 0
        self._pending: list[Segment] = []

    def push(self, frame: bytes, now: float | None = None) -> None:
        now = time.time() if now is None else now
        for segment in self.segmenter.push(frame, now):
            self._accept(segment)

    def close(self) -> None:
        for segment in self.segmenter.flush():
            self._accept(segment)

    def _accept(self, segment: Segment) -> None:
        if not segment.pcm:
            return
        if len(self._pending) >= MAX_QUEUE:
            # Drop, never spill to disk or grow into swap.
            self._pending.pop(0)
            self.dropped += 1
            self.on_event(f"queue full: dropped the oldest utterance ({self.dropped} total)")
        self._pending.append(segment)
        self.segments += 1
        self._drain()

    def _drain(self) -> None:
        while self._pending:
            segment = self._pending.pop(0)
            try:
                self.on_segment(segment)
            except Exception as exc:  # noqa: BLE001 - a bad segment must not stop the listener
                self.on_event(f"segment failed: {type(exc).__name__}: {exc}")
            finally:
                # The only strong reference dies here; audio is not retained.
                del segment


def frames(pcm: bytes, size: int = FRAME_BYTES) -> Iterable[bytes]:
    for offset in range(0, len(pcm), size):
        chunk = pcm[offset: offset + size]
        if len(chunk) == size:
            yield chunk


def capture_forever(on_frame: Callable[[bytes], None], *, device: int | str | None = None,
                    max_seconds: float | None = None) -> None:
    """Capture from one microphone until stopped. Requires ``[listen]``."""
    try:
        import sounddevice  # type: ignore
    except ImportError as exc:
        raise ListenerUnavailable(
            "live capture needs the optional extra: pip install -e \".[listen]\""
        ) from exc

    deadline = time.time() + max_seconds if max_seconds else None

    def callback(indata, _frames, _time_info, status) -> None:
        if status:
            on_frame(b"\x00" * len(indata.tobytes()))  # keep timing, log nothing
        on_frame(bytes(indata))
        if deadline and time.time() >= deadline:
            raise KeyboardInterrupt

    with sounddevice.RawInputStream(
        samplerate=SAMPLE_RATE, channels=1, dtype="int16",
        blocksize=FRAME_BYTES // 2, device=device, callback=callback,
    ):
        try:
            while True:
                time.sleep(0.2)
                if deadline and time.time() >= deadline:
                    break
        except KeyboardInterrupt:
            return


def post_segment(url: str, token: str, segment: Segment) -> dict:
    """Send one utterance to the daemon. Never writes the audio anywhere."""
    import json
    import urllib.error
    import urllib.request

    body = json.dumps({"wav_b64": segment.b64()}).encode()
    request = urllib.request.Request(
        url.rstrip("/") + "/v1/signals/voice", data=body, method="POST"
    )
    request.add_header("Content-Type", "application/json")
    request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:200]
        return {"ok": False, "error": f"HTTP {exc.code}: {detail}"}
    except (urllib.error.URLError, OSError) as exc:
        return {"ok": False, "error": f"daemon unreachable: {exc}"}
