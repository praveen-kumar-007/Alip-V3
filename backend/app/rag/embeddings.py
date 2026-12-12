"""Embeddings (architecture 18.4), same choice as ALIP v2: BAAI bge-m3, 1024 dimensions, run LOCALLY in ONNX
on the CPU, so privileged text never leaves the machine.

Two embedders behind one interface:

  bge_m3_onnx  production. Needs the model files in ALIP_EMBED_MODEL_DIR (bge-m3_int8.onnx and
               bge-m3_tokenizer.json, the files ALIP v2 uses). One text at a time (v2 found the 8-bit model
               gives slightly different vectors when texts are batched), long texts in 1024-token windows
               averaged by token count, L2-normalised.
               NOT RUN IN THIS BUILD: the model files are not on the build machine. See docs/BUILD_STATUS.md.

  hashing      development and tests ONLY. A deterministic character-n-gram feature hash. It finds texts that
               share words and spellings; it does NOT understand meaning. The API and the screens say which
               embedder produced a score, and the two are never mixed in one search (chunk.embedder).

No recall figure is claimed for either: Step 17 item 6 requires recall@5 to be measured on pairs the user
has confirmed, and the PROBABLE threshold to be set from that measurement.
"""

from __future__ import annotations

import hashlib
import math
import re
from functools import lru_cache
from typing import Protocol

from app.config import get_settings
from app.domain.text import norm_for_compare

DIM = 1024


class Embedder(Protocol):
    name: str
    semantic: bool

    def embed(self, text: str) -> list[float]: ...


class HashingEmbedder:
    name = "hashing-v1"
    semantic = False

    def embed(self, text: str) -> list[float]:
        vec = [0.0] * DIM
        norm = norm_for_compare(text)
        tokens = re.findall(r"[^\W_]+", norm, re.UNICODE)
        grams = list(tokens)
        for tok in tokens:
            padded = f"^{tok}$"
            grams += [padded[i:i + n] for n in (3, 4) for i in range(len(padded) - n + 1)]
        for g in grams:
            h = hashlib.blake2b(g.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(h[:4], "little") % DIM
            vec[idx] += 1.0 if h[4] & 1 else -1.0
        length = math.sqrt(sum(v * v for v in vec))
        return [v / length for v in vec] if length else vec


class BgeM3Onnx:
    name = "bge-m3-onnx-int8"
    semantic = True
    window_tokens = 1024

    def __init__(self) -> None:
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as exc:
            raise RuntimeError("bge-m3 needs onnxruntime and tokenizers (pip install '.[embed]')") from exc
        model_dir = get_settings().embed_model_dir
        model, tok = model_dir / "bge-m3_int8.onnx", model_dir / "bge-m3_tokenizer.json"
        if not model.exists() or not tok.exists():
            raise RuntimeError(f"bge-m3 model files not found in {model_dir} (expected {model.name} and {tok.name})")
        self._np = np
        self._session = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])
        self._tokenizer = Tokenizer.from_file(str(tok))
        self._inputs = {i.name for i in self._session.get_inputs()}

    def _one(self, ids: list[int]) -> list[float]:
        np = self._np
        feed = {"input_ids": np.array([ids], dtype=np.int64), "attention_mask": np.ones((1, len(ids)), dtype=np.int64)}
        out = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
        vec = out[0][0] if out.ndim == 3 else out[0]             # CLS vector = the dense embedding of bge-m3
        return list(vec / (np.linalg.norm(vec) or 1.0))

    def embed(self, text: str) -> list[float]:
        np = self._np
        ids = self._tokenizer.encode(text or " ").ids
        windows = [ids[i:i + self.window_tokens] for i in range(0, len(ids), self.window_tokens)] or [ids]
        vecs = np.array([self._one(w) for w in windows])
        weights = np.array([len(w) for w in windows], dtype=float)
        mean = (vecs * weights[:, None]).sum(axis=0) / weights.sum()
        return [float(x) for x in mean / (np.linalg.norm(mean) or 1.0)]


@lru_cache
def get_embedder() -> Embedder:
    return BgeM3Onnx() if get_settings().embedder == "bge_m3_onnx" else HashingEmbedder()


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))       # both sides are L2-normalised
