# -*- coding: utf-8 -*-
"""edge-tts backend for the Japanese and Korean audio builds.

The Tencent account used for Chinese cannot synthesise Japanese or Korean
(its text validator rejects kana and hangul for every voice and
PrimaryLanguage tested), so the JP/KR clips use Microsoft's neural voices over
edge-tts, the same engine behind Azure TTS. It needs no API key.

This module is the ONLY place that imports edge_tts, which is why it lives
apart from ttslib.py (the stdlib-only Tencent backend). CI never imports it:
the deploy gate runs tts_build.py --verify, which is offline and only reads
the committed mp3s. Install the backend in the local build venv only:

    python -m venv .ttsvenv && .ttsvenv\\Scripts\\pip install edge-tts
"""

import asyncio

try:
    import edge_tts
except ImportError:  # pragma: no cover - surfaced only when actually building
    edge_tts = None


# Single female voice per language, matching the one-voice Chinese library so a
# generated full name (surname clip then given-name clip) never changes timbre
# halfway through.
VOICES = {
    "ja": "ja-JP-NanamiNeural",
    "ko": "ko-KR-SunHiNeural",
}

_MAX_CONCURRENCY = 4
_RETRIES = 3


async def _synth_once(text, voice):
    communicate = edge_tts.Communicate(text, voice)
    chunks = []
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio":
            chunks.append(chunk["data"])
    return b"".join(chunks)


async def synth_bytes(text, voice):
    """One clip as mp3 bytes, with bounded retries on the network endpoint."""
    if edge_tts is None:
        raise RuntimeError(
            "edge-tts is not installed in this interpreter; build JP/KR audio "
            "inside the venv (pip install edge-tts). --verify needs no backend.")
    last = None
    for attempt in range(_RETRIES):
        try:
            data = await _synth_once(text, voice)
            if data:
                return data
            last = "empty audio stream"
        except Exception as e:  # edge-tts raises a variety of transport errors
            last = repr(e)
        await asyncio.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"edge-tts failed after {_RETRIES} tries for {text!r}: {last}")


async def synth_many(jobs):
    """jobs: iterable of (id, text, voice). Returns {id: mp3_bytes}.

    A bounded queue keeps the free endpoint happy; one failing entry is recorded
    rather than aborting the whole batch, mirroring the Chinese builder.
    """
    sem = asyncio.Semaphore(_MAX_CONCURRENCY)
    results = {}
    failures = {}

    async def worker(job_id, text, voice):
        async with sem:
            try:
                results[job_id] = await synth_bytes(text, voice)
            except RuntimeError as e:
                failures[job_id] = str(e)

    await asyncio.gather(*(worker(j[0], j[1], j[2]) for j in jobs))
    return results, failures
