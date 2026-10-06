"""Nepali-vs-Hindi language gate for text metadata.

Devanagari ratio alone is not enough: Hindi shares the script, and Nepali YouTube search
results are full of Hindi channels. Getting this wrong is expensive -- it means paying
download + GPU for hours that get thrown away at the audio-LID stage.

Two discriminators, cheapest first:

1. A function-word scorer (default, dependency-free). Nepali and Hindi differ sharply in
   their highest-frequency grammatical words -- the copula alone (`छ`/`छन्` vs `है`/`हैं`)
   separates most real text. Function words are used because they are frequent, hard to
   avoid, and not shared vocabulary the way nouns are.
2. fastText `lid.176`, used automatically when the model is present. More accurate on
   short strings; the scorer is the fallback so nothing hard-depends on a model download.

Both return `(p_nepali, evidence)`. Audio-level LID in the transcribe stage is the
authoritative check; this gate exists to avoid spending bandwidth to get there.
"""

from __future__ import annotations

import functools
import logging
import re
from pathlib import Path
from typing import Any

from .common import devanagari_ratio

LOG = logging.getLogger("harvest.langid")

# Nepali-only high-frequency function words and morphology.
NEPALI_MARKERS = frozenset("""
छ छन् छु छौ छे थियो थिए थिइन् हो होइन हुन् हुन्छ हुँदैन भयो भएको भएका गर्ने गरेको गरेका
गर्नु गर्छ गर्छु गरे लागि भन्ने भन्दा भनेको अनि तर पनि हामी हाम्रो तपाईं तपाईंको उहाँ
उनले मैले हुनु सक्छ सक्छन् सकिन्छ रहेको रहेका गइरहेको दिनुभयो हुनुहुन्छ हुनुभयो
नेपाल नेपाली काठमाडौं कसरी किन के-के कुरा राम्रो धेरै थोरै अहिले भोलि हिजो
बारेमा माथि तल भित्र बाहिर साथै त्यसैले किनभने यसरी जसरी हुन्थ्यो गर्नुपर्छ
""".split())

# Hindi-only high-frequency function words.
HINDI_MARKERS = frozenset("""
है हैं हूँ हूं था थे थी नहीं नही करने किया किये किए करना करता करती करते लिए और लेकिन
भी क्या मैं आप वह वे यह ये हम हमारा हमारी आपका आपकी उसने उन्होंने होता होती होते
सकता सकती सकते रहा रही रहे गया गयी गये गए दिया दी दिये बहुत कैसे क्यों कुछ अच्छा
हिंदी हिन्दी भारत दिल्ली मुंबई कल अभी वाला वाली तरह बारे बाद पहले साथ
""".split())

# Words that look decisive but are not: identical or near-identical across both
# languages. Kept out of both sets on purpose -- counting them inflates whichever side
# happens to list them. `आज` was in both sets and scored for each; that is the bug this
# guard prevents from coming back.
_AMBIGUOUS = frozenset("""
र को का की के में से पर एक दुई दो तीन नया पुराना समय देश सरकार आज समाचार
""".split())

_overlap = (NEPALI_MARKERS & HINDI_MARKERS) | (NEPALI_MARKERS & _AMBIGUOUS) | (HINDI_MARKERS & _AMBIGUOUS)
if _overlap:
    raise AssertionError(
        f"language marker sets must be disjoint; shared tokens carry no signal: {sorted(_overlap)}"
    )

_TOKEN_RE = re.compile(r"[ऀ-ॿ]+|[A-Za-z]+")
_LATIN_NEPALI_HINTS = frozenset("""
nepal nepali nepalese kathmandu pokhara everest himalaya gorkha newari
""".split())

# Smoothing: with few markers the score should sit near 0.5, not slam to 0 or 1.
_PRIOR = 2.0


def _tokens(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN_RE.findall(text or "")]


@functools.lru_cache(maxsize=1)
def _fasttext_model() -> Any | None:
    """Load fastText lid.176 if both the package and a model file are available."""
    try:
        import fasttext  # type: ignore
    except ImportError:
        return None
    for candidate in (
        Path.home() / ".cache" / "harvest" / "lid.176.bin",
        Path.home() / ".cache" / "harvest" / "lid.176.ftz",
    ):
        if candidate.exists():
            try:
                return fasttext.load_model(str(candidate))
            except Exception as exc:  # pragma: no cover - model-dependent
                LOG.warning("fastText model at %s failed to load: %s", candidate, exc)
                return None
    return None


def score_text(text: str, *, use_fasttext: bool = True) -> tuple[float, dict[str, Any]]:
    """Probability that `text` is Nepali rather than Hindi/other.

    Returns (p_nepali in [0,1], evidence dict). Evidence is stored on the channel/video
    row so a rejection can be explained later.
    """
    text = (text or "").strip()
    if not text:
        return 0.0, {"reason": "empty"}

    toks = _tokens(text)
    dev = devanagari_ratio(text)
    ne_hits = [t for t in toks if t in NEPALI_MARKERS]
    hi_hits = [t for t in toks if t in HINDI_MARKERS]
    latin_hits = [t for t in toks if t in _LATIN_NEPALI_HINTS]

    ne, hi = len(ne_hits) + len(latin_hits), len(hi_hits)
    p_lex = (ne + _PRIOR / 2) / (ne + hi + _PRIOR)

    evidence: dict[str, Any] = {
        "method": "lexicon",
        "tokens": len(toks),
        "n_markers": ne + hi,
        "devanagari_ratio": round(dev, 4),
        "nepali_markers": ne_hits[:12],
        "hindi_markers": hi_hits[:12],
        "latin_hints": latin_hits[:6],
        "p_lexicon": round(p_lex, 4),
    }

    if use_fasttext and (model := _fasttext_model()) is not None:
        try:
            labels, probs = model.predict(text.replace("\n", " "), k=5)
            dist = {l.replace("__label__", ""): float(p) for l, p in zip(labels, probs)}
            ne_p, hi_p = dist.get("ne", 0.0), dist.get("hi", 0.0)
            if ne_p + hi_p > 0.05:
                p_ft = ne_p / (ne_p + hi_p)
                evidence.update(method="fasttext+lexicon", p_fasttext=round(p_ft, 4),
                                fasttext_dist={k: round(v, 4) for k, v in dist.items()})
                # fastText is better on short strings; weight it, keep lexicon as a check.
                return round(0.65 * p_ft + 0.35 * p_lex, 4), evidence
        except Exception as exc:  # pragma: no cover - model-dependent
            LOG.debug("fastText predict failed: %s", exc)

    # No Devanagari and no Latin Nepali hint: almost certainly not Nepali speech.
    if dev < 0.10 and not latin_hits:
        evidence["reason"] = "no_devanagari_no_hint"
        return round(min(p_lex, 0.25), 4), evidence

    return round(p_lex, 4), evidence


def score_channel(title: str | None, description: str | None,
                  video_titles: list[str] | None = None) -> tuple[float, dict[str, Any]]:
    """Channel-level gate over title + description + recent video titles.

    More text than a single title, so the lexicon scorer gets a real sample. Run this
    before enumerating a channel's full catalog.
    """
    parts = [p for p in (title, description) if p]
    parts.extend(video_titles or [])
    blob = "\n".join(parts)
    p, evidence = score_text(blob)
    evidence["n_video_titles"] = len(video_titles or [])
    evidence["chars"] = len(blob)
    return p, evidence


# How many markers before a text's own score is trusted outright. Below this, the score
# is blended toward the channel prior; at or above it, the text speaks for itself.
_FULL_CONFIDENCE_MARKERS = 4


def blend_with_channel_prior(p_text: float, n_markers: int, p_channel: float) -> float:
    """Combine a video's own language score with its channel's.

    A plain `max()` here is wrong, and was: a Nepali channel's high prior would drag a
    clearly-Hindi video title up past the gate, so the per-video check could never
    reject anything on a good channel -- exactly the case it exists to catch.

    Instead the text's weight scales with how much evidence it actually has:

    - 0 markers (an English title, say): fall back entirely to the channel prior.
    - 4+ markers: trust the text, even when it contradicts the channel.
    - in between: blend proportionally.
    """
    w_text = min(1.0, max(0, n_markers) / _FULL_CONFIDENCE_MARKERS)
    return round(w_text * p_text + (1.0 - w_text) * p_channel, 4)
