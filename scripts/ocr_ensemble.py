#!/usr/bin/env python3
"""OCR ensemble (FULL-PLAN section 4, build order steps 2 and 3).

Tiered voting over the proven local models, with a disk cache so no
image is read twice. Scripts only, no paid AI. Free local models run
to full strength.

Tier 1 on every image: PaddleOCR (primary) and docTR. Agreement is
the normalized character similarity (difflib ratio on lowercased,
whitespace-collapsed text) at or above the threshold in
config/ensemble.json (default 0.95). When they agree, the PaddleOCR
text is taken.

Tier 2 only on disagreement or held items: RapidOCR (with a
word-split step, because it merges words) and Tesseract vote. A
cluster wins with a strict majority of the votes cast. When the
fast votes tie or are inconclusive, SmolDocling runs and can break
the tie. No strict majority: held, reason ocr_no_majority, for Musi
review then human review.

SmolDocling returns DocTags, not plain text: its output is a
chat-template prefix plus <text>x1>y1>x2>y2>TEXT</text>
elements (and bare coordinate-prefixed elements). The adapter
parses those elements into clean text and dedupes consecutive
repeated elements (the model rambles and repeats on small
images). Returning the raw DocTags was a bug: the vote never
agreed with any other model, so it could never break a tie.

An engine read that returns empty text with no error is not a
silent pass: it is recorded as a named finding in the report,
{"engine": <name>, "image": <file>, "image_sha256": <sha>,
"finding": "empty_output"}, on the per-image result and in the
run summary. A finding names the engine and the image so the
empty read can be traced instead of vanishing from the vote.

Every model call is behind a small adapter interface, so the tests
use fake models and no real model is needed in the unit tests. Each
adapter is loaded once per job, not per image. Cache entries are
keyed by image sha256 plus model name plus model version, stored as
JSON on disk. A rerun never re-reads a cached image.

Real adapters import their library lazily and raise a clear
ModelUnavailable error when it is not installed. Tesseract runs
through the tesseract binary. PaddleOCR, docTR, RapidOCR and
SmolDocling need their pinned packages (see config/bench_models.json
and docs/ENSEMBLE.md).

Usage:
  python scripts/ocr_ensemble.py --images <dir> --config config/ensemble.json \
    --cache <dir>/ocr-cache --report <dir>/ensemble-report.json
  python scripts/ocr_ensemble.py --image <file> --config config/ensemble.json \
    --cache <dir>/ocr-cache
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

WS_RE = re.compile(r"\s+")

# Priority order for picking the winning text inside a cluster.
MODEL_PRIORITY = ["paddleocr", "doctr", "rapidocr", "tesseract", "smoldocling"]


def parse_smoldocling_text(raw: str) -> str:
    """Clean text from a SmolDocling DocTags response.

    The model returns a chat-template prefix (``User: ... Assistant: ``)
    followed by DocTags: ``<text>x1>y1>x2>y2>TEXT</text>`` elements and
    bare coordinate-prefixed elements (``x1>y1>x2>y2>TEXT`` or with a
    fifth size number). The coordinates are 0-1000 positions, not
    text. Elements are taken in document order. Consecutive identical
    (or near-identical) elements are deduped: the model rambles and
    repeats elements on small images, and the first occurrence is
    the read. Returns the clean text, or "" when nothing readable
    is in the response.
    """
    t = str(raw or "")
    m = re.search(r"Assistant:\s*", t)
    if m:
        t = t[m.end():]
    # One pass in document order: a <text>...</text> element, or a
    # bare run of 4-5 coordinate numbers followed by text.
    parts: list[str] = []
    pattern = re.compile(
        r"<text>(.*?)</text>|(?:\d+>){4,5}\s*([^<>]+?)(?=(?:\d+>){4,5}|<text>|$)",
        re.S)
    for m in pattern.finditer(t):
        if m.group(1) is not None:
            inner = m.group(1)
            segs = inner.split(">")
            parts.append(segs[4] if len(segs) >= 5 else segs[-1])
        elif m.group(2) is not None:
            txt = m.group(2).strip()
            if txt:
                parts.append(txt)
    deduped: list[str] = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if deduped and p == deduped[-1]:
            continue
        if deduped and difflib.SequenceMatcher(a=p, b=deduped[-1], autojunk=False).ratio() >= 0.95:
            continue
        deduped.append(p)
    return WS_RE.sub(" ", " ".join(deduped)).strip()


class ModelUnavailable(Exception):
    """A real model adapter cannot run because its library is missing."""


@dataclass
class ModelResult:
    text: str
    confidence: float | None = None  # 0-100 when the model reports one
    time_seconds: float = 0.0
    error: str | None = None


def normalize_text(text: str) -> str:
    return WS_RE.sub(" ", (text or "").lower()).strip()


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, normalize_text(a), normalize_text(b), autojunk=False).ratio()


def image_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def split_merged_words(text: str, wordlist: set[str]) -> str:
    """Split tokens that are two known words run together.

    RapidOCR merges words ("Operatingsystem"). A token is split when
    it can be cut into two words that are both in the word list, and
    the cut keeps at least 2 characters on each side. The longest
    left word wins. Tokens that do not split are left alone.
    """
    if not wordlist:
        return text
    out = []
    for token in (text or "").split():
        lower = token.lower()
        best = None
        for i in range(2, len(lower) - 1):
            left, right = lower[:i], lower[i:]
            if left in wordlist and right in wordlist:
                best = (i, left, right)
                break
        if best:
            i, left, right = best
            # Preserve the original case on the first word only.
            out.append(token[:i] + " " + token[i:])
        else:
            out.append(token)
    return " ".join(out)


def load_wordlist() -> set[str]:
    """System dictionary when present, else a built-in common-words list."""
    for path in ("/usr/share/dict/words", "/usr/share/dict/american-english"):
        try:
            words = {w.strip().lower() for w in Path(path).read_text(encoding="utf-8", errors="ignore").splitlines()}
            words = {w for w in words if w.isalpha() and len(w) >= 2}
            if words:
                return words
        except OSError:
            continue
    return set(COMMON_WORDS)


COMMON_WORDS = [
    "the", "of", "and", "a", "to", "in", "is", "you", "that", "it", "he",
    "was", "for", "on", "are", "as", "with", "his", "they", "at", "be",
    "this", "have", "from", "or", "one", "had", "by", "word", "but", "not",
    "what", "all", "were", "we", "when", "your", "can", "said", "there",
    "use", "an", "each", "which", "she", "do", "how", "their", "if",
    "will", "up", "other", "about", "out", "many", "then", "them", "these",
    "so", "some", "her", "would", "make", "like", "him", "into", "time",
    "has", "look", "two", "more", "write", "go", "see", "number", "no",
    "way", "could", "people", "my", "than", "first", "water", "been",
    "call", "who", "oil", "its", "now", "find", "long", "down", "day",
    "did", "get", "come", "made", "may", "part", "over", "new", "sound",
    "take", "only", "little", "work", "know", "place", "year", "live",
    "me", "back", "give", "most", "very", "after", "thing", "our", "just",
    "name", "good", "sentence", "man", "think", "say", "great", "where",
    "help", "through", "much", "before", "line", "right", "too", "mean",
    "old", "any", "same", "tell", "boy", "follow", "came", "want", "show",
    "also", "around", "form", "three", "small", "set", "put", "end",
    "does", "another", "well", "large", "must", "big", "even", "such",
    "because", "turn", "here", "why", "ask", "went", "men", "read",
    "need", "land", "different", "home", "us", "move", "try", "kind",
    "hand", "picture", "again", "change", "off", "play", "spell", "air",
    "away", "animal", "house", "point", "page", "letter", "mother",
    "answer", "found", "study", "still", "learn", "should", "world",
    "high", "every", "near", "add", "food", "between", "own", "below",
    "country", "plant", "last", "school", "father", "keep", "tree",
    "never", "start", "city", "earth", "eye", "light", "thought",
    "head", "under", "story", "saw", "left", "few", "while", "along",
    "might", "close", "something", "seem", "next", "hard", "open",
    "example", "begin", "life", "always", "those", "both", "paper",
    "together", "got", "group", "often", "run", "system", "operating",
    "windows", "macos", "mojave", "server", "network", "security",
    "cloud", "azure", "microsoft", "question", "answer", "correct",
    "select", "choose", "following", "which", "statement", "true",
    "false", "option", "config", "user", "account", "resource",
]


class ModelAdapter:
    """One OCR model behind a small interface. Tests use fake adapters."""

    name = "base"
    version = "0"
    thread_safe = False

    def read(self, image_path: Path) -> ModelResult:
        raise NotImplementedError


class PaddleOCRAdapter(ModelAdapter):
    name = "paddleocr"
    version = "2.8.1"

    def __init__(self):
        self._ocr = None

    def _load(self):
        if self._ocr is None:
            try:
                from paddleocr import PaddleOCR
            except ImportError as exc:
                raise ModelUnavailable("paddleocr 2.8.1 is not installed: %s" % exc) from exc
            self._ocr = PaddleOCR(use_angle_cls=True, lang="en")
        return self._ocr

    def read(self, image_path: Path) -> ModelResult:
        start = time.monotonic()
        ocr = self._load()
        result = ocr.ocr(str(image_path), cls=True)
        words = []
        confs = []
        for page in result or []:
            for line in page or []:
                if len(line) >= 2:
                    words.append(str(line[1][0]))
                    confs.append(float(line[1][1]))
        conf = round(sum(confs) / len(confs) * 100, 1) if confs else None
        return ModelResult(text=" ".join(words), confidence=conf, time_seconds=time.monotonic() - start)


class DocTRAdapter(ModelAdapter):
    name = "doctr"
    version = "0.10.0"

    def __init__(self):
        self._model = None

    def _load(self):
        if self._model is None:
            try:
                from doctr.io import DocumentFile
                from doctr.models import ocr_predictor
            except ImportError as exc:
                raise ModelUnavailable("python-doctr 0.10.0 is not installed: %s" % exc) from exc
            self._model = ocr_predictor(pretrained=True)
            self._DocumentFile = DocumentFile
        return self._model

    def read(self, image_path: Path) -> ModelResult:
        start = time.monotonic()
        model = self._load()
        doc = self._DocumentFile.from_images(str(image_path))
        result = model(doc)
        words = []
        confs = []
        for page in result.pages:
            for block in page.blocks:
                for line in block.lines:
                    for word in line.words:
                        words.append(word.value)
                        confs.append(float(word.confidence))
        conf = round(sum(confs) / len(confs) * 100, 1) if confs else None
        return ModelResult(text=" ".join(words), confidence=conf, time_seconds=time.monotonic() - start)


class RapidOCRAdapter(ModelAdapter):
    name = "rapidocr"
    version = "1.4.4"

    def __init__(self, wordlist: set[str] | None = None):
        self._engine = None
        self.wordlist = wordlist if wordlist is not None else load_wordlist()

    def _load(self):
        if self._engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
            except ImportError as exc:
                raise ModelUnavailable("rapidocr-onnxruntime 1.4.4 is not installed: %s" % exc) from exc
            self._engine = RapidOCR()
        return self._engine

    def read(self, image_path: Path) -> ModelResult:
        start = time.monotonic()
        engine = self._load()
        result, _ = engine(str(image_path))
        words = []
        confs = []
        for item in result or []:
            if len(item) >= 3:
                words.append(str(item[1]))
                confs.append(float(item[2]))
        text = split_merged_words(" ".join(words), self.wordlist)
        conf = round(sum(confs) / len(confs) * 100, 1) if confs else None
        return ModelResult(text=text, confidence=conf, time_seconds=time.monotonic() - start)


class TesseractAdapter(ModelAdapter):
    name = "tesseract"
    version = "5.5"

    def read(self, image_path: Path) -> ModelResult:
        start = time.monotonic()
        try:
            proc = subprocess.run(
                ["tesseract", str(image_path), "stdout", "--psm", "6"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
            )
        except FileNotFoundError as exc:
            raise ModelUnavailable("tesseract binary is not installed: %s" % exc) from exc
        if proc.returncode != 0:
            return ModelResult(text="", error="tesseract exit %d: %s" % (proc.returncode, proc.stderr[:200]),
                               time_seconds=time.monotonic() - start)
        text = WS_RE.sub(" ", proc.stdout).strip()
        return ModelResult(text=text, confidence=None, time_seconds=time.monotonic() - start)


class SmolDoclingAdapter(ModelAdapter):
    name = "smoldocling"
    version = "256M-preview"

    def __init__(self):
        self._model = None

    def _load(self):
        if self._model is None:
            try:
                import torch
                from transformers import AutoModelForImageTextToText, AutoProcessor
            except ImportError as exc:
                raise ModelUnavailable("transformers/torch for SmolDocling is not installed: %s" % exc) from exc
            self._processor = AutoProcessor.from_pretrained("ds4sd/SmolDocling-256M-preview")
            self._model = AutoModelForImageTextToText.from_pretrained("ds4sd/SmolDocling-256M-preview")
            self._torch = torch
        return self._model

    def read(self, image_path: Path) -> ModelResult:
        start = time.monotonic()
        model = self._load()
        from PIL import Image
        image = Image.open(image_path).convert("RGB")
        messages = [{"role": "user", "content": [{"type": "image"}, {"type": "text", "text": "Convert this page to markdown."}]}]
        prompt = self._processor.apply_chat_template(messages, add_generation_prompt=True)
        inputs = self._processor(text=prompt, images=[image], return_tensors="pt")
        generated = model.generate(**inputs, max_new_tokens=4096)
        text = self._processor.batch_decode(generated, skip_special_tokens=True)[0]
        return ModelResult(text=parse_smoldocling_text(text), confidence=None, time_seconds=time.monotonic() - start)


ADAPTERS = {
    "paddleocr": PaddleOCRAdapter,
    "doctr": DocTRAdapter,
    "rapidocr": RapidOCRAdapter,
    "tesseract": TesseractAdapter,
    "smoldocling": SmolDoclingAdapter,
}


@dataclass
class ConfidenceConfig:
    """Weights, source values and hold bar for the confidence score.

    Loaded from config/ensemble.json. The hardcoded values below are
    defaults only, used when the config section is missing.
    """
    weights: dict = field(default_factory=lambda: dict(CONFIDENCE_WEIGHTS))
    source_values: dict = field(default_factory=lambda: dict(CONFIDENCE_SOURCE_VALUES))
    hold_bar: float = 0.0

    @classmethod
    def from_data(cls, data: dict | None) -> "ConfidenceConfig":
        if not isinstance(data, dict):
            return cls()
        weights = dict(CONFIDENCE_WEIGHTS)
        weights.update({k: float(v) for k, v in (data.get("weights") or {}).items()})
        source_values = dict(CONFIDENCE_SOURCE_VALUES)
        source_values.update({k: float(v) for k, v in (data.get("source_values") or {}).items()})
        return cls(
            weights=weights,
            source_values=source_values,
            hold_bar=float(data.get("hold_bar", 0.0)),
        )


@dataclass
class EnsembleConfig:
    agreement_threshold: float = 0.95
    cache_dir: Path | None = None
    workers: int = 0  # 0 means all cores
    confidence: ConfidenceConfig = field(default_factory=ConfidenceConfig)

    @classmethod
    def from_file(cls, path: Path | None) -> "EnsembleConfig":
        if path is None or not Path(path).is_file():
            return cls()
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        ens = data.get("ensemble") or data
        return cls(
            agreement_threshold=float(ens.get("agreement_threshold", 0.95)),
            cache_dir=Path(ens["cache_dir"]) if ens.get("cache_dir") else None,
            workers=int(ens.get("workers", 0)),
            confidence=ConfidenceConfig.from_data(data.get("confidence")),
        )


@dataclass
class ImageVote:
    image: str
    image_sha256: str
    text: str
    tier: int
    tier1_agreement: float
    tier2_margin: float
    model_confidence: float | None
    held: bool = False
    hold_reason: str = ""
    votes: list[dict] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)
    timings: dict = field(default_factory=dict)


class Ensemble:
    """Tiered voting over model adapters, with a disk cache."""

    def __init__(self, adapters: dict[str, ModelAdapter] | None = None, config: EnsembleConfig | None = None):
        self.config = config or EnsembleConfig()
        self.adapters = adapters if adapters is not None else {name: cls() for name, cls in ADAPTERS.items()}
        self._locks = {name: threading.Lock() for name in self.adapters}
        self.cache_dir = self.config.cache_dir
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _cache_path(self, image_sha: str, adapter: ModelAdapter) -> Path | None:
        if not self.cache_dir:
            return None
        return self.cache_dir / ("%s_%s_%s.json" % (image_sha[:16], adapter.name, adapter.version))

    def _cached(self, image_sha: str, adapter: ModelAdapter) -> ModelResult | None:
        path = self._cache_path(image_sha, adapter)
        if path is None or not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return ModelResult(text=data.get("text", ""), confidence=data.get("confidence"),
                           time_seconds=0.0, error=data.get("error"))

    def _store(self, image_sha: str, adapter: ModelAdapter, result: ModelResult) -> None:
        path = self._cache_path(image_sha, adapter)
        if path is None:
            return
        path.write_text(json.dumps({
            "image_sha256": image_sha, "model": adapter.name, "version": adapter.version,
            "text": result.text, "confidence": result.confidence, "error": result.error,
        }, indent=2) + "\n", encoding="utf-8")

    def _call(self, image_sha: str, image_path: Path, adapter: ModelAdapter) -> tuple[ModelResult, bool]:
        cached = self._cached(image_sha, adapter)
        if cached is not None:
            return cached, True
        lock = self._locks.get(adapter.name)
        if lock is not None and not adapter.thread_safe:
            with lock:
                result = adapter.read(image_path)
        else:
            result = adapter.read(image_path)
        if result.error is None:
            self._store(image_sha, adapter, result)
        return result, False

    def _cluster(self, votes: list[tuple[str, str]]) -> list[list[tuple[str, str]]]:
        """Group (model, text) votes by character similarity."""
        clusters: list[list[tuple[str, str]]] = []
        for model, text in votes:
            placed = False
            for cluster in clusters:
                if similarity(text, cluster[0][1]) >= self.config.agreement_threshold:
                    cluster.append((model, text))
                    placed = True
                    break
            if not placed:
                clusters.append([(model, text)])
        clusters.sort(key=len, reverse=True)
        return clusters

    def _pick_text(self, cluster: list[tuple[str, str]]) -> str:
        """The winning text is the highest-priority model's text in the cluster."""
        by_model = {model: text for model, text in cluster}
        for name in MODEL_PRIORITY:
            if name in by_model:
                return by_model[name]
        return cluster[0][1]

    def read_image(self, image_path: Path) -> ImageVote:
        image_path = Path(image_path)
        image_sha = image_sha256(image_path)
        timings: dict[str, float] = {}
        votes: list[dict] = []
        findings: list[dict] = []

        def call(name: str) -> tuple[ModelResult, bool]:
            adapter = self.adapters[name]
            start = time.monotonic()
            result, cached = self._call(image_sha, image_path, adapter)
            timings[name] = round(time.monotonic() - start, 3)
            votes.append({"model": name, "text": result.text, "confidence": result.confidence,
                          "cached": cached, "error": result.error})
            if result.error is None and not (result.text or "").strip():
                findings.append({"engine": name, "image": image_path.name,
                                 "image_sha256": image_sha, "finding": "empty_output"})
            return result, cached

        # Tier 1 on every image.
        t1_start = time.monotonic()
        paddle, _ = call("paddleocr")
        doctr, _ = call("doctr")
        tier1_agreement = similarity(paddle.text, doctr.text) if paddle.error is None and doctr.error is None else 0.0
        timings["tier1"] = round(time.monotonic() - t1_start, 3)
        if paddle.error is None and doctr.error is None and tier1_agreement >= self.config.agreement_threshold:
            confs = [v["confidence"] for v in votes if v["confidence"] is not None]
            return ImageVote(
                image=image_path.name, image_sha256=image_sha, text=paddle.text, tier=1,
                tier1_agreement=round(tier1_agreement, 4), tier2_margin=1.0,
                model_confidence=round(sum(confs) / len(confs), 1) if confs else None,
                votes=votes, findings=findings, timings=timings,
            )

        # Tier 2 fast vote, only on disagreement or a Tier 1 error.
        t2_start = time.monotonic()
        rapid, _ = call("rapidocr")
        tesseract, _ = call("tesseract")
        all_votes = [(v["model"], v["text"]) for v in votes if v["error"] is None and v["text"]]
        clusters = self._cluster(all_votes)
        total = len(all_votes)
        majority = total // 2 + 1
        winner = clusters[0] if clusters and len(clusters[0]) >= majority else None
        if winner is None:
            # Fast votes tie or are inconclusive: run SmolDocling.
            smol, _ = call("smoldocling")
            if smol.error is None and smol.text:
                all_votes.append(("smoldocling", smol.text))
                clusters = self._cluster(all_votes)
                total = len(all_votes)
                majority = total // 2 + 1
                winner = clusters[0] if clusters and len(clusters[0]) >= majority else None
        timings["tier2"] = round(time.monotonic() - t2_start, 3)
        confs = [v["confidence"] for v in votes if v["confidence"] is not None]
        mean_conf = round(sum(confs) / len(confs), 1) if confs else None
        if winner is not None:
            second = len(clusters[1]) if len(clusters) > 1 else 0
            margin = round((len(winner) - second) / total, 4) if total else 0.0
            return ImageVote(
                image=image_path.name, image_sha256=image_sha, text=self._pick_text(winner), tier=2,
                tier1_agreement=round(tier1_agreement, 4), tier2_margin=margin,
                model_confidence=mean_conf, votes=votes, findings=findings, timings=timings,
            )
        return ImageVote(
            image=image_path.name, image_sha256=image_sha, text="", tier=2,
            tier1_agreement=round(tier1_agreement, 4), tier2_margin=0.0,
            model_confidence=mean_conf, held=True, hold_reason="ocr_no_majority",
            votes=votes, findings=findings, timings=timings,
        )

    def run(self, images: list[Path]) -> dict:
        """Read a list of images, in parallel where the models allow."""
        workers = self.config.workers or (os.cpu_count() or 1)
        start = time.monotonic()
        results: list[ImageVote] = []
        if workers <= 1 or len(images) <= 1:
            results = [self.read_image(p) for p in images]
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                results = list(pool.map(self.read_image, images))
        model_time: dict[str, float] = {}
        for vote in results:
            for name, seconds in vote.timings.items():
                model_time[name] = round(model_time.get(name, 0.0) + seconds, 3)
        held = [v for v in results if v.held]
        findings = [f for v in results for f in v.findings]
        return {
            "images": len(results),
            "held": len(held),
            "held_reasons": {r: sum(1 for v in held if v.hold_reason == r) for r in {v.hold_reason for v in held}},
            "findings": findings,
            "tier1_agree": sum(1 for v in results if v.tier == 1),
            "tier2": sum(1 for v in results if v.tier == 2 and not v.held),
            "total_seconds": round(time.monotonic() - start, 3),
            "model_seconds": model_time,
            "results": [self._vote_dict(v) for v in results],
        }

    @staticmethod
    def _vote_dict(vote: ImageVote) -> dict:
        return {
            "image": vote.image, "image_sha256": vote.image_sha256,
            "text": vote.text, "tier": vote.tier,
            "tier1_agreement": vote.tier1_agreement, "tier2_margin": vote.tier2_margin,
            "model_confidence": vote.model_confidence,
            "held": vote.held, "hold_reason": vote.hold_reason,
            "votes": vote.votes, "findings": vote.findings, "timings": vote.timings,
        }


def confidence_score(signals: dict, config: ConfidenceConfig | None = None,
                     weights: dict | None = None, source_values: dict | None = None) -> dict:
    """Per-question confidence score, 0 to 100.

    Inputs (all optional except the ones present are used; missing
    inputs are skipped and the weights re-normalised):
      tier1_agreement: float 0-1, Tier 1 PaddleOCR/docTR similarity.
      tier2_margin: float 0-1, winning cluster margin in the Tier 2 vote.
        1.0 when Tier 1 agreed and no Tier 2 vote ran.
      model_confidence: float 0-100, mean model confidence where reported.
      fidelity_gate: "pass" or "fail" (or a margin 0-1).
      source: "text_layer", "ocr" or "musi_read" (key provenance tier).
      dedupe: "ok" or "held_duplicate".
    Weights and source values come from the config (a
    ConfidenceConfig, normally loaded from config/ensemble.json).
    The hardcoded CONFIDENCE_WEIGHTS and CONFIDENCE_SOURCE_VALUES are
    defaults only, used when the config section is missing.
    This function only computes the score. Writing it into the
    questions index is the job of scripts/score_confidence.py, which
    writes the index only, never the site file.
    """
    cfg = config or ConfidenceConfig()
    weights = weights if weights is not None else cfg.weights
    source_values = source_values if source_values is not None else cfg.source_values
    parts: list[tuple[float, float]] = []
    agree = signals.get("tier1_agreement")
    if agree is not None:
        parts.append((float(agree), float(weights.get("agreement", 30))))
    margin = signals.get("tier2_margin")
    if margin is not None:
        parts.append((float(margin), float(weights.get("margin", 20))))
    conf = signals.get("model_confidence")
    if conf is not None:
        parts.append((float(conf) / 100.0, float(weights.get("model_confidence", 15))))
    gate = signals.get("fidelity_gate")
    if gate is not None:
        if isinstance(gate, str):
            gate_value = 1.0 if gate == "pass" else 0.0
        else:
            gate_value = float(gate)
        parts.append((gate_value, float(weights.get("fidelity_gate", 20))))
    source = signals.get("source")
    if source is not None:
        source_value = float(source_values.get(str(source), 0.5))
        parts.append((source_value, float(weights.get("source", 10))))
    dedupe = signals.get("dedupe")
    if dedupe is not None:
        dedupe_value = 1.0 if str(dedupe) == "ok" else 0.0
        parts.append((dedupe_value, float(weights.get("dedupe", 5))))
    if not parts:
        return {"score": 0, "components": {}}
    total_weight = sum(w for _, w in parts)
    score = sum(value * weight for value, weight in parts) / total_weight * 100
    return {
        "score": round(score, 1),
        "components": {
            "tier1_agreement": agree,
            "tier2_margin": margin,
            "model_confidence": conf,
            "fidelity_gate": gate,
            "source": source,
            "dedupe": dedupe,
        },
    }


# Defaults only. The source of truth is config/ensemble.json, loaded
# into ConfidenceConfig by EnsembleConfig.from_file. When the config
# section is missing, these defaults are used instead.
CONFIDENCE_WEIGHTS = {
    "agreement": 30,
    "margin": 20,
    "model_confidence": 15,
    "fidelity_gate": 20,
    "source": 10,
    "dedupe": 5,
}

CONFIDENCE_SOURCE_VALUES = {
    "text_layer": 1.0,
    "ocr": 0.7,
    "musi_read": 0.5,
}


def load_config(path: Path | None) -> EnsembleConfig:
    return EnsembleConfig.from_file(path)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--images", type=Path, help="Directory of images to read")
    ap.add_argument("--image", type=Path, help="One image to read")
    ap.add_argument("--config", type=Path, default=Path(__file__).resolve().parent.parent / "config" / "ensemble.json")
    ap.add_argument("--cache", type=Path, help="Cache directory (overrides config)")
    ap.add_argument("--report", type=Path, help="Report JSON to write")
    args = ap.parse_args(argv)
    if bool(args.images) == bool(args.image):
        ap.error("give exactly one of --images and --image")
    config = load_config(args.config)
    if args.cache:
        config.cache_dir = args.cache
    ensemble = Ensemble(config=config)
    if args.image:
        vote = ensemble.read_image(args.image)
        result = Ensemble._vote_dict(vote)
    else:
        images = sorted(p for p in Path(args.images).iterdir()
                        if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".ppm", ".bmp", ".webp"})
        result = ensemble.run(images)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
