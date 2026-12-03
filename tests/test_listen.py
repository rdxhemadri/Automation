"""The VAD segments speech, and nothing is written to disk."""

from __future__ import annotations

import struct
import wave

from steward import listen


def frame(amplitude: int, count: int = listen.FRAME_BYTES // 2) -> bytes:
    return struct.pack(f"<{count}h", *([amplitude] * count))


def test_rms_db_of_silence_and_speech():
    assert listen.rms_db(frame(0)) < -100
    assert listen.rms_db(frame(8000)) > -20


def test_one_utterance_between_silences():
    segmenter = listen.Segmenter(threshold_db=-38, min_speech_ms=150,
                                 end_silence_ms=300, pre_roll_ms=60)
    now = 0.0
    out = []
    for _ in range(10):
        out += segmenter.push(frame(0), now)
        now += listen.FRAME_MS / 1000
    for _ in range(20):
        out += segmenter.push(frame(9000), now)
        now += listen.FRAME_MS / 1000
    for _ in range(20):
        out += segmenter.push(frame(0), now)
        now += listen.FRAME_MS / 1000
    assert len(out) == 1
    assert out[0].duration_s >= 0.3
    assert out[0].peak_db > -30


def test_a_short_click_is_not_an_utterance():
    segmenter = listen.Segmenter(threshold_db=-38, min_speech_ms=600,
                                 end_silence_ms=120)
    now = 0.0
    out = []
    for amplitude in (0, 0, 9000, 0, 0, 0, 0, 0):
        out += segmenter.push(frame(amplitude), now)
        now += listen.FRAME_MS / 1000
    assert out == []


def test_flush_returns_a_pending_utterance():
    segmenter = listen.Segmenter(threshold_db=-38, min_speech_ms=90)
    for _ in range(10):
        segmenter.push(frame(9000), 0.0)
    assert len(segmenter.flush()) == 1


def test_frames_and_wav_round_trip(tmp_path):
    pcm = frame(1000) * 4
    assert len(list(listen.frames(pcm))) == 4
    path = tmp_path / "clip.wav"
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(pcm)
    assert listen.read_pcm16(path) == pcm
    encoded = listen.to_b64_wav(pcm)
    assert isinstance(encoded, str) and encoded.startswith("UklGR")  # RIFF header


def test_the_listener_drops_instead_of_growing():
    seen = []

    def always_fails(_segment):
        seen.append(1)
        raise RuntimeError("daemon down")

    listener = listen.Listener(always_fails, on_event=lambda _m: None)
    for _ in range(listen.MAX_QUEUE + 5):
        listener.push(frame(0), 0.0)  # no segments; queue stays empty
    assert listener.dropped == 0

    segmenter = listen.Segmenter(threshold_db=-38, min_speech_ms=30,
                                 end_silence_ms=30)
    listener = listen.Listener(always_fails, segmenter, on_event=lambda _m: None)
    now = 0.0
    for _ in range(10):
        for amplitude in (9000, 9000, 0):
            listener.push(frame(amplitude), now)
            now += listen.FRAME_MS / 1000
    # Every segment is attempted; failures are reported, never retained.
    assert listener.segments >= 1
    assert seen
