"""Generate or resume local notebook narration and word audio with Edge TTS."""

import argparse
import asyncio
from dataclasses import dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import random
import re
import sqlite3
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CACHE = ROOT / "corpus/cache/edge-tts.sqlite3"
DEFAULT_SKILL = Path(os.environ.get("KIDS_SCIENCE_SKILL", str(ROOT.parent / "kids-science-notebook")))
LOCAL_DEPS = ROOT / ".deps/edge-tts-7.4.2"

if LOCAL_DEPS.is_dir():
    sys.path.insert(0, str(LOCAL_DEPS))


@dataclass(frozen=True)
class Clip:
    path: str
    text: str
    words: tuple[str, ...] = ()

    @property
    def boundary(self):
        return "WordBoundary" if self.words else "SentenceBoundary"

    def cache_key(self, voice, rate):
        settings = ("edge-tts-mp3-v1", voice, rate, self.boundary, self.text)
        return hashlib.sha256(json.dumps(settings).encode()).hexdigest()


def lesson_clips(data, skill):
    manifest = {}
    word_map = {}
    clips = []
    words = {}

    def add(key, text, tokens=()):
        if not re.fullmatch(r"[\w-]+", key) or key in manifest or not text.strip():
            raise ValueError(f"Invalid, duplicate or empty audio clip: {key!r}")
        path = f"assets/audio/{key}.mp3"
        manifest[key] = path
        clips.append(Clip(path, text, tokens))

    for key, raw in narration_texts(data):
        tokens = tuple(skill.WORD_RE.findall(skill.plain_for_dom(raw)))
        if not tokens:
            raise ValueError(f"Narration {key!r} has no word tokens")
        add(key, skill.plain_for_tts(raw), tokens)
        for token in tokens:
            lower = token.lower()
            # Title case at the start of a sentence shares the ordinary word.
            # An acronym or mixed-case term keeps its authored pronunciation.
            words.setdefault(lower, lower)
            if token.isupper() or any(char.isupper() for char in token[1:]):
                words[lower] = token

    for item in data["vocab"]:
        label = item["word"].strip()
        if skill.WORD_RE.fullmatch(label):
            label = words.get(label.lower(), label)
        add(f"vocab_{item['id'].replace(' ', '_')}", label)

    for word, spoken in sorted(words.items()):
        path = f"assets/audio/words/{skill.word_filename(word)}"
        word_map[word] = path
        clips.append(Clip(path, spoken))
    return clips, manifest, word_map


def narration_texts(data):
    narration = [(f"warm_{card['id']}", card["en"]) for card in data["warmup"]]
    for section in data["sections"]:
        narration.extend((f"sec_{section['id']}_{i}", para["en"])
                         for i, para in enumerate(section["paras"]))
    if not narration:
        raise ValueError("Lesson has no narration")
    return narration


def seed_lesson(lesson, cache, skill):
    lesson = lesson.resolve()
    if lesson.parent != (ROOT / "site/lessons").resolve():
        raise ValueError("--seed requires a released lesson under site/lessons")
    report_file = ROOT / "corpus/qa" / f"{lesson.name}.json"
    report = json.loads(report_file.read_text(encoding="utf-8"))
    if report.get("passed") is not True or report.get("slug") != lesson.name:
        raise ValueError(f"Missing passing verification for {lesson.name}")
    verified = ROOT / "corpus/work/lessons" / lesson.name

    def verified_file(path):
        released_path = lesson / path
        verified_path = verified / path
        if released_path.resolve() != released_path or verified_path.resolve() != verified_path:
            raise ValueError(f"Invalid released or verified path: {released_path}")
        content = released_path.read_bytes()
        if content != verified_path.read_bytes():
            raise ValueError(f"Released file differs from verified copy: {released_path}")
        return content

    data = json.loads(verified_file("data/lesson_data.json"))
    settings = data.get("audio", {})
    voice, rate = "en-US-AriaNeural", "-10%"
    if (settings.get("voice") != voice or str(settings.get("rate")) not in {"0.9", rate}
            or data.get("meta", {}).get("audioVoice", voice) != voice):
        raise ValueError(f"{lesson.name} lacks consistent Aria/-10% audio settings")

    manifest = json.loads(verified_file("data/audio_manifest.json"))
    timing_js = verified_file("data/audio_timings.js").decode()
    marker = re.search(r"(?m)^window\.WORD_AUDIO_MAP\s*=\s*", timing_js)
    if not marker:
        raise ValueError(f"Missing released word map in {lesson.name}")
    word_map, _ = json.JSONDecoder().raw_decode(timing_js, marker.end())

    # The original skill preserves the first spelling that starts uppercase.
    # Seed using that exact speech input, including case, when it is known.
    original_words = {}
    for _, raw in narration_texts(data):
        for token in skill.WORD_RE.findall(skill.plain_for_dom(raw)):
            lower = token.lower()
            if lower not in original_words or (token[0].isupper() and not original_words[lower][0].isupper()):
                original_words[lower] = token

    seed_clips = []
    for word, spoken in original_words.items():
        path = f"assets/audio/words/{skill.word_filename(word)}"
        if word_map.get(word) != path:
            raise ValueError(f"Released word map differs from the skill's path for {word!r}")
        seed_clips.append(Clip(path, spoken))
    for item in data["vocab"]:
        key = f"vocab_{item['id'].replace(' ', '_')}"
        path = f"assets/audio/{key}.mp3"
        if not re.fullmatch(r"[\w-]+", key) or manifest.get(key) != path:
            raise ValueError(f"Released vocabulary manifest differs from the skill's path for {key!r}")
        seed_clips.append(Clip(path, item["word"]))

    records = []
    for clip in seed_clips:
        audio = verified_file(clip.path)
        has_mp3_header = (audio.startswith(b"ID3") or
                          (len(audio) >= 2 and audio[0] == 0xff and audio[1] & 0xe0 == 0xe0))
        if len(audio) < 500 or not has_mp3_header:
            raise ValueError(f"Invalid released MP3: {clip.path}")
        records.append((clip.cache_key(voice, rate), audio, "[]"))

    before = cache.total_changes
    with cache:
        cache.executemany("INSERT INTO clips VALUES (?, ?, ?) ON CONFLICT(key) DO NOTHING", records)
    print(f"{lesson.name}: imported {cache.total_changes - before} unique word/vocabulary recordings "
          f"from {len(seed_clips)} verified MP3s", flush=True)


async def request_clip(clip, voice, rate):
    import aiohttp
    import edge_tts
    from edge_tts.exceptions import EdgeTTSException

    for attempt in range(4):
        try:
            communicator = edge_tts.Communicate(
                clip.text, voice, rate=rate, boundary=clip.boundary,
                connect_timeout=10, receive_timeout=35,
            )
            audio = bytearray()
            events = []
            async for chunk in communicator.stream():
                if chunk["type"] == "audio":
                    audio.extend(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    events.append((chunk["offset"], chunk["duration"], chunk["text"]))
            if len(audio) < 500 or (clip.words and not events):
                raise EdgeTTSException("Incomplete audio or missing native word boundaries")
            return bytes(audio), json.dumps(events, ensure_ascii=False, separators=(",", ":"))
        except (aiohttp.ClientError, EdgeTTSException, TimeoutError) as exc:
            status = getattr(exc, "status", None)
            if attempt == 3:
                reason = f"HTTP {status}" if status else type(exc).__name__
                raise RuntimeError(f"Edge TTS could not generate {clip.path} ({reason})") from exc
            delay = (4 if status == 429 else 1) * 2 ** attempt + random.random()
            await asyncio.sleep(delay)


def write_atomic(path, data):
    if path.is_file() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, pending = tempfile.mkstemp(prefix=".audio-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
        os.replace(pending, path)
    finally:
        Path(pending).unlink(missing_ok=True)


async def run_lesson(lesson, cache, skill, args):
    data = json.loads((lesson / "data/lesson_data.json").read_text(encoding="utf-8"))
    voice = args.voice or data.get("meta", {}).get("audioVoice") or "en-US-AriaNeural"
    clips, manifest, word_map = lesson_clips(data, skill)
    keyed = [(clip.cache_key(voice, args.rate), clip) for clip in clips]
    unique = dict(keyed)
    missing = [(key, clip) for key, clip in unique.items() if cache.execute(
        "SELECT 1 FROM clips WHERE key = ?", (key,)).fetchone() is None]
    print(f"{lesson.name}: {len(clips)} clips, {len(unique) - len(missing)} cache hits, "
          f"{len(missing)} requests ({voice}, {args.rate})", flush=True)
    if args.plan:
        return

    limit = asyncio.Semaphore(args.jobs)
    completed = 0

    async def generate(key, clip):
        nonlocal completed
        async with limit:
            audio, native_events = await request_clip(clip, voice, args.rate)
        # Commit each completed recording and its native metadata together.
        with cache:
            cache.execute("INSERT INTO clips VALUES (?, ?, ?)", (key, audio, native_events))
        completed += 1
        if completed % 50 == 0 or completed == len(missing):
            print(f"  saved {completed}/{len(missing)} new recordings", flush=True)

    pending = [asyncio.create_task(generate(key, clip)) for key, clip in missing]
    try:
        await asyncio.gather(*pending)
    finally:
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    # Check every narration before updating the lesson's existing files.
    timings = {}
    for key, clip in keyed:
        if not clip.words:
            continue
        raw, = cache.execute("SELECT events FROM clips WHERE key = ?", (key,)).fetchone()
        events = [(offset / 1e7, (offset + duration) / 1e7, word)
                  for offset, duration, word in json.loads(raw)]
        timings[Path(clip.path).stem] = skill.align_wb_to_dom(clip.words, events)

    for key, clip in keyed:
        audio, = cache.execute("SELECT audio FROM clips WHERE key = ?", (key,)).fetchone()
        write_atomic(lesson / clip.path, audio)

    timing_js = (f"window.AUDIO_TIMINGS = {json.dumps(timings, separators=(',', ':'))};\n"
                 f"window.WORD_AUDIO_MAP = {json.dumps(word_map, separators=(',', ':'))};\n")
    write_atomic(lesson / "data/audio_manifest.json",
                 (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode())
    write_atomic(lesson / "data/audio_timings.js", timing_js.encode())
    print(f"  ready: {len(timings)} narrations and {len(word_map)} tap-to-read words", flush=True)


async def run(args, skill):
    args.cache.parent.mkdir(parents=True, exist_ok=True)
    lock_path = args.cache.with_suffix(args.cache.suffix + ".lock")
    with lock_path.open("a+b") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(f"An audio synthesis process is already using {args.cache}") from exc
        cache = sqlite3.connect(args.cache)
        try:
            cache.execute("CREATE TABLE IF NOT EXISTS clips "
                          "(key TEXT PRIMARY KEY, audio BLOB NOT NULL CHECK(length(audio) >= 500), "
                          "events TEXT NOT NULL)")
            for lesson in args.lessons:
                if args.seed:
                    seed_lesson(lesson, cache, skill)
                else:
                    await run_lesson(lesson, cache, skill, args)
        finally:
            cache.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lessons", nargs="+", type=Path, help="lesson directories")
    parser.add_argument("--jobs", type=int, choices=range(1, 11), default=6)
    parser.add_argument("--voice", help="override lesson voice (default: en-US-AriaNeural)")
    parser.add_argument("--rate", default="-10%")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--skill", type=Path, default=DEFAULT_SKILL)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="count requests without synthesizing")
    mode.add_argument("--seed", action="store_true", help="import only verified released word and vocabulary MP3s")
    args = parser.parse_args()
    if not re.fullmatch(r"[+-]\d+%", args.rate):
        parser.error("--rate must be signed percent, e.g. --rate=-10%")
    if args.seed and (args.voice not in (None, "en-US-AriaNeural") or args.rate != "-10%"):
        parser.error("--seed requires the released Aria/-10% settings")

    sys.path.insert(0, str(args.skill / "scripts"))
    try:
        import generate_audio as skill
    except ImportError as exc:
        parser.error(f"Could not import the notebook skill and Edge TTS: {exc}")

    try:
        asyncio.run(run(args, skill))
    except (OSError, KeyError, RuntimeError, ValueError, sqlite3.Error) as exc:
        print(f"Synthesis stopped: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
