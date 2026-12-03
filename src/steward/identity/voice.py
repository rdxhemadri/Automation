"""Voice identification (optional extra: ``pip install -e ".[voice]"``).

Model: SpeechBrain's ``spkrec-ecapa-voxceleb`` — ECAPA-TDNN, 192-dimensional
embeddings, ~20 MB, Apache-2.0 code and weights, ~0.69 % EER on VoxCeleb1-O.
It is the pragmatic default: small enough for a mini-PC CPU, well documented,
and permissively licensed for resale. pyannote's diarization pipeline is
stronger on meetings but its HF checkpoints are gated and heavier; WeSpeaker
(CAM++/ResNet) is the upgrade path when a customer needs production-grade
far-field accuracy.

Everything here is local: embeddings are computed on the machine, stored in
SQLite, and never uploaded. No raw audio is retained after enrolment.
"""

from __future__ import annotations

import importlib.util
import math
from collections.abc import Iterable, Sequence
from pathlib import Path

DEFAULT_MODEL = "speechbrain/spkrec-ecapa-voxceleb"


class MatcherUnavailable(RuntimeError):
    """Raised when the optional voice dependencies are not installed."""


def _have(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def voice_support() -> dict:
    missing = [m for m in ("torch", "torchaudio", "speechbrain") if not _have(m)]
    return {"available": not missing, "missing": missing, "model": DEFAULT_MODEL}


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b) or not a:
        raise ValueError("embeddings must be non-empty and the same length")
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def similarity_to_probability(cos: float, threshold: float) -> float:
    """Calibrated-ish mapping: cos == threshold means a coin flip.

    ``threshold`` must be calibrated per room and microphone. The default 0.72
    works for close-talk on a laptop mic; far-field needs re-enrolment and a
    lower threshold. ``steward doctor --voice`` prints the separation between
    each person's enrolled centroid, which is the number to tune against.
    """
    return 1.0 / (1.0 + math.exp(-12.0 * (cos - threshold)))


class VoiceMatcher:
    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        *,
        threshold: float = 0.72,
        device: str = "cpu",
        savedir: str | Path | None = None,
    ) -> None:
        self.model_source = model
        self.threshold = threshold
        self.device = device
        self.savedir = Path(savedir or Path.home() / ".steward" / "models")
        self._classifier = None

    @property
    def available(self) -> bool:
        return voice_support()["available"]

    def ensure(self) -> None:
        support = voice_support()
        if not support["available"]:
            raise MatcherUnavailable(
                "voice identification needs the optional dependencies: "
                "pip install -e \".[voice]\" (missing: "
                + ", ".join(support["missing"])
                + ")"
            )
        if self._classifier is None:
            from speechbrain.inference.speaker import EncoderClassifier  # type: ignore

            self.savedir.mkdir(parents=True, exist_ok=True)
            self._classifier = EncoderClassifier.from_hparams(
                source=self.model_source,
                savedir=str(self.savedir),
                run_opts={"device": self.device},
            )

    def _load_mono_16k(self, path: str | Path):
        """Read any clip to a 16 kHz mono float tensor.

        Decoding goes through ``soundfile`` (already in the voice extra) rather
        than ``torchaudio.load``: since torchaudio 2.9 that call delegates to
        torchcodec, and without it every clip fails with "TorchCodec is
        required" — which is what the first real CI run reported. torchaudio is
        still used for resampling, which needs no codec.
        """
        import torch

        try:
            import soundfile  # type: ignore

            data, rate = soundfile.read(str(path), dtype="float32", always_2d=True)
            signal = torch.from_numpy(data.T)  # (channels, frames)
        except Exception:  # noqa: BLE001 - fall back to torchaudio for odd formats
            import torchaudio  # type: ignore

            signal, rate = torchaudio.load(str(path))
        if signal.shape[0] > 1:  # downmix to mono
            signal = signal.mean(dim=0, keepdim=True)
        if int(rate) != 16_000:
            import torchaudio.functional as audio_functional  # type: ignore

            signal = audio_functional.resample(signal, int(rate), 16_000)
        return signal

    def embed_file(self, path: str | Path) -> list[float]:
        self.ensure()
        signal = self._load_mono_16k(path)
        embedding = self._classifier.encode_batch(signal)  # type: ignore[union-attr]
        return [float(x) for x in embedding.squeeze().tolist()]

    @staticmethod
    def centroid(vectors: Iterable[Sequence[float]]) -> list[float]:
        vectors = [list(v) for v in vectors]
        if not vectors:
            raise ValueError("cannot build a centroid from no embeddings")
        dim = len(vectors[0])
        if any(len(v) != dim for v in vectors):
            raise ValueError("all embeddings must share a dimension")
        mean = [sum(v[i] for v in vectors) / len(vectors) for i in range(dim)]
        norm = math.sqrt(sum(x * x for x in mean)) or 1.0
        return [x / norm for x in mean]

    def enroll(self, paths: Sequence[str | Path]) -> list[float]:
        if len(paths) < 3:
            raise ValueError(
                "enrol at least 3 clips of 3–10 s each, in the room where the "
                "microphone lives; 5–8 clips is better"
            )
        return self.centroid(self.embed_file(p) for p in paths)

    def scores(self, embedding: Sequence[float], enrolled: dict[str, Sequence[float]]) -> list[tuple[str, float]]:
        """Return (person, probability) for everyone enrolled."""
        return [
            (person, similarity_to_probability(cosine(embedding, centroid_vector), self.threshold))
            for person, centroid_vector in enrolled.items()
        ]
