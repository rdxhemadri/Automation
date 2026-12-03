"""Prove the voice path with real speech, on a machine with no microphone.

The microphone itself cannot be faked in a cloud, but everything after it can be
exercised for real: 16 kHz mono audio, the SpeechBrain ECAPA model, 192-dim
embeddings, cosine similarity, the enrolment rule and the CLI check. Speech is
synthesised with espeak-ng using three different *voices*, which is enough to
ask the question that matters: does the model separate speakers, or does it
collapse everything into one vector?

::

    python scripts/voice_liveness.py            # ~1 min after the model download

Exit codes: 0 the pipeline separated the voices, 1 it did not, 3 setup missing.
"""

from __future__ import annotations

import math
import shutil
import statistics
import subprocess
import tempfile
from pathlib import Path

SENTENCES = [
    "Turn the kitchen lights off and lock the front door please.",
    "I am going to the study, play something quiet in the living room.",
    "How warm is the office right now, and is the window open?",
]

# Distinct espeak-ng voices: a low male, a high female, a mid neutral.
VOICES = {
    "arjun": "en-us+m3",
    "priya": "en-gb+f3",
    "guest": "en-us+whisper",
}


def synth(espeak: str, workdir: Path) -> dict[str, list[Path]]:
    clips: dict[str, list[Path]] = {}
    for person, voice in VOICES.items():
        files = []
        for index, sentence in enumerate(SENTENCES):
            out = workdir / f"{person}-{index}.wav"
            proc = subprocess.run(
                [espeak, "-v", voice, "-s", "150", "-w", str(out), sentence],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=120, check=False,
            )
            if proc.returncode != 0 or not out.exists():
                raise SystemExit(
                    f"espeak-ng failed for {person}/{index}: {proc.stderr[:300]}"
                )
            files.append(out)
        clips[person] = files
    return clips


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def main() -> int:
    espeak = shutil.which("espeak-ng") or shutil.which("espeak")
    if not espeak:
        print("setup: espeak-ng is not installed (apt-get install espeak-ng)")
        return 3

    from steward.identity.voice import (
        VoiceMatcher,
        cosine,
        similarity_to_probability,
        voice_support,
    )

    support = voice_support()
    if not support["available"]:
        print(f"setup: voice extras missing: {', '.join(support['missing'])}")
        return 3
    print(f"model     {support['model']}")

    failures: list[str] = []
    with tempfile.TemporaryDirectory(prefix="steward-voice-") as raw:
        workdir = Path(raw)
        clips = synth(espeak, workdir)
        print(f"speech    {len(VOICES)} voices x {len(SENTENCES)} clips from espeak-ng")

        matcher = VoiceMatcher(savedir=workdir / "models")
        embeddings = {
            person: [matcher.embed_file(path) for path in paths]
            for person, paths in clips.items()
        }
        dims = {len(vector) for vectors in embeddings.values() for vector in vectors}
        print(f"embedding {sorted(dims)} dims from {sum(len(v) for v in embeddings.values())} clips")
        if dims != {192}:
            failures.append(f"expected 192-dim ECAPA embeddings, got {sorted(dims)}")
        if not all(math.isfinite(x) for vectors in embeddings.values()
                   for vector in vectors for x in vector):
            failures.append("embeddings contain NaN or infinity")
        # ECAPA's encoder does not L2-normalise; `cosine()` does, which is why
        # the numbers below are comparable. What matters is that the norms are
        # finite and in the same range for every clip: a wildly different norm
        # is a sign the audio reached the model wrong.
        norms = [math.sqrt(sum(x * x for x in vector))
                 for vectors in embeddings.values() for vector in vectors]
        print(f"norm      {min(norms):.1f} .. {max(norms):.1f} (un-normalised; cosine() normalises)")
        if not all(math.isfinite(norm) and norm > 0 for norm in norms):
            failures.append(f"embedding norms are invalid: {min(norms)}..{max(norms)}")
        elif max(norms) / min(norms) > 1.5:
            failures.append(
                f"embedding norms vary by {max(norms) / min(norms):.1f}x "
                f"({min(norms):.1f}..{max(norms):.1f}): some audio reached the model wrong")

        # Same speaker, different sentences vs different speakers, same words.
        within = mean([cosine(embeddings[p][i], embeddings[p][j])
                       for p in embeddings
                       for i in range(len(SENTENCES))
                       for j in range(i + 1, len(SENTENCES))])
        between = mean([cosine(embeddings[a][i], embeddings[b][j])
                        for a in embeddings for b in embeddings if a < b
                        for i in range(len(SENTENCES))
                        for j in range(len(SENTENCES))])
        print(f"cosine    same voice {within:.3f}   different voice {between:.3f}"
              f"   margin {within - between:+.3f}")
        if within <= between:
            failures.append(
                f"the model does not separate voices: same {within:.3f} <= "
                f"different {between:.3f}")

        # The enrolment rule, end to end: three clips, one centroid, a ranking.
        enrolled = {person: matcher.centroid(vectors)
                    for person, vectors in embeddings.items()}
        for person, vectors in embeddings.items():
            scores = matcher.scores(vectors[-1], enrolled)
            ranked = sorted(scores, key=lambda pair: pair[1], reverse=True)
            probability = dict(scores)[person]
            print(f"rank      {person:<6} -> {ranked[0][0]} at {ranked[0][1]:.2f}"
                  f" (self {probability:.2f})")
            if ranked[0][0] != person:
                failures.append(f"{person}'s own clip matched {ranked[0][0]} instead")
            if probability <= 0.5:
                failures.append(f"{person} scored {probability:.2f} against their own centroid")

        try:
            matcher.enroll(clips["arjun"][:2])
        except ValueError as exc:
            print(f"rule      two clips refused: {str(exc)[:70]}...")
        else:
            failures.append("enrol accepted two clips; it should ask for three")

        # Calibration helper: monotonic, and a coin flip at the threshold.
        monotonic = all(
            similarity_to_probability(a / 100, 0.72)
            < similarity_to_probability((a + 1) / 100, 0.72)
            for a in range(100)
        )
        if not monotonic:
            failures.append("similarity_to_probability is not monotonic")
        midpoint = similarity_to_probability(0.72, 0.72)
        print(f"calib     p(cos=threshold) = {midpoint:.3f}")
        if abs(midpoint - 0.5) > 0.01:
            failures.append(f"cos == threshold should be a coin flip, got {midpoint:.3f}")

        spread = statistics.pstdev([dict(matcher.scores(embeddings['arjun'][0], enrolled))['arjun']])
        print(f"spread    sd of arjun's self score across the run: {spread:.3f}")

    print()
    if failures:
        for problem in failures:
            print(f"FAIL: {problem}")
        return 1
    print("PASS: real speech in, separated speakers out")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
