"""Build and validate a portable, content-addressed shared word-audio site.

Source lessons remain standalone authoring inputs. Only published copies use
the shared library; paragraph recordings and timing data are never resynthesized.
"""

import argparse
from collections import defaultdict
from fnmatch import fnmatchcase
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil


WORD_MAP = re.compile(r"(?m)^window\.WORD_AUDIO_MAP\s*=\s*")
LEGACY = re.compile(r"assets/audio/words/[A-Za-z0-9_.-]+\.mp3")
SHARED = re.compile(r"\.\./\.\./assets/shared-word-audio/([a-f0-9]{64})\.mp3")
SHARED_DIR = Path("assets/shared-word-audio")
DECODER = json.JSONDecoder()


def read_map(path):
    text = path.read_text(encoding="utf-8")
    matches = list(WORD_MAP.finditer(text))
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one word map: {path}")
    start = matches[0].end()
    mapping, end = DECODER.raw_decode(text, start)
    if not isinstance(mapping, dict) or not mapping or any(not isinstance(k, str) or not isinstance(v, str) for k, v in mapping.items()):
        raise ValueError(f"Invalid word map: {path}")
    return text, start, end, mapping


def audio_bytes(site, lesson, rel):
    """Resolve only the two supported local layouts; reject symlink escapes."""
    if LEGACY.fullmatch(rel):
        base, parts = lesson, Path(rel).parts
        expected = None
    else:
        match = SHARED.fullmatch(rel)
        if not match:
            raise ValueError(f"Invalid word audio path: {rel!r}")
        base, parts, expected = site, (*SHARED_DIR.parts, match[1] + ".mp3"), match[1]
    if base.is_symlink():
        raise ValueError(f"Audio base is a symlink: {base}")
    current = base
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"Audio path contains a symlink: {current}")
    if not current.is_file() or not current.resolve().is_relative_to(base.resolve()):
        raise ValueError(f"Missing or invalid audio: {current}")
    content = current.read_bytes()
    if len(content) < 500 or not (content.startswith(b"ID3") or (len(content) >= 2 and content[0] == 0xff and content[1] & 0xe0 == 0xe0)):
        raise ValueError(f"Invalid MP3: {current}")
    digest = sha256(content).hexdigest()
    if expected and digest != expected:
        raise ValueError(f"Shared audio digest mismatch: {current}")
    return content, digest


def ignored(directory, names):
    directory = Path(directory)
    return {name for name in names if name.startswith(".") or fnmatchcase(name, "qa-*.png")
            or (directory.name == "audio" and directory.parent.name == "assets" and name == "words")
            or (directory.name == "assets" and name == "shared-word-audio")}


def rewrite_lesson(source_site, source_lesson, destination_site, destination_lesson):
    """Rewrite a copied lesson and populate the destination's shared library."""
    text, start, end, original = read_map(source_lesson / "data/audio_timings.js")
    shared_dir = destination_site / SHARED_DIR
    shared_dir.mkdir(parents=True, exist_ok=True)
    converted = {}
    byte_count = 0
    for word, rel in original.items():
        content, digest = audio_bytes(source_site, source_lesson, rel)
        target = shared_dir / f"{digest}.mp3"
        if target.is_symlink():
            raise ValueError(f"Shared destination is a symlink: {target}")
        if target.exists():
            if target.read_bytes() != content:
                raise ValueError(f"Corrupt or colliding shared audio: {target}")
        else:
            target.write_bytes(content)
        converted[word] = f"../../assets/shared-word-audio/{digest}.mp3"
        byte_count += len(content)
    encoded = json.dumps(converted, ensure_ascii=False, separators=(",", ":"))
    (destination_lesson / "data/audio_timings.js").write_text(text[:start] + encoded + text[end:], encoding="utf-8")
    return {"wordMappings": len(original), "sourceWordBytes": byte_count}


def prepare_lesson(source_site, slug, destination_site):
    """Create one isolated candidate, including only the word clips it needs."""
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError("Invalid lesson slug")
    source_lesson = source_site / "lessons" / slug
    destination_lesson = destination_site / "lessons" / slug
    if destination_site.resolve().is_relative_to(source_lesson.resolve()):
        raise ValueError("Candidate cannot be inside the source lesson")
    if destination_lesson.exists():
        raise ValueError(f"Candidate already exists: {destination_lesson}")
    if not (source_lesson / "index.html").is_file():
        raise ValueError(f"Missing source lesson: {source_lesson}")
    if source_lesson.is_symlink() or any(p.is_symlink() for p in source_lesson.rglob("*")):
        raise ValueError(f"Source lesson contains a symlink: {source_lesson}")
    destination_lesson.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source_lesson, destination_lesson, ignore=ignored)
    return rewrite_lesson(source_site, source_lesson, destination_site, destination_lesson)


def prepare_site(source_site, destination_site, ready):
    if destination_site.exists():
        raise ValueError(f"Candidate site already exists: {destination_site}")
    if destination_site.resolve().is_relative_to(source_site.resolve()) or source_site.resolve().is_relative_to(destination_site.resolve()):
        raise ValueError("Source and candidate sites must be separate")
    expected = set(ready)
    actual = {p.name for p in (source_site / "lessons").iterdir() if p.is_dir()}
    if actual != expected:
        raise ValueError(f"Site lessons differ from ready manifest: missing={sorted(expected-actual)}, extra={sorted(actual-expected)}")
    if source_site.is_symlink() or any(p.is_symlink() for p in source_site.rglob("*")):
        raise ValueError("Source site contains a symlink")
    shutil.copytree(source_site, destination_site, ignore=ignored)
    counts = {}
    for slug in sorted(expected):
        counts[slug] = rewrite_lesson(source_site, source_site / "lessons" / slug,
                                      destination_site, destination_site / "lessons" / slug)
    return counts


def site_audio_digest(site, lesson):
    """Digest a lesson's mapped shared files and reject missing/corrupt audio."""
    _, _, _, mapping = read_map(lesson / "data/audio_timings.js")
    digest = sha256()
    for word, rel in sorted(mapping.items()):
        if not SHARED.fullmatch(rel):
            raise ValueError(f"Published lesson does not use shared audio: {word} {rel}")
        _, audio_sha = audio_bytes(site, lesson, rel)
        digest.update(word.encode("utf-8") + b"\0" + bytes.fromhex(audio_sha))
    return digest.hexdigest()


def verify_lesson_pair(source_site, destination_site, slug):
    """Prove a migrated lesson keeps its source audio, timing and other files."""
    original, candidate = source_site / "lessons" / slug, destination_site / "lessons" / slug
    oldtext, oldstart, oldend, old = read_map(original / "data/audio_timings.js")
    newtext, newstart, newend, new = read_map(candidate / "data/audio_timings.js")
    if set(old) != set(new) or oldtext[:oldstart] != newtext[:newstart] or oldtext[oldend:] != newtext[newend:]:
        raise ValueError(f"Timing or word keys changed: {slug}")
    variants = defaultdict(set)
    shared = set()
    for word, rel in old.items():
        _, oldhash = audio_bytes(source_site, original, rel)
        _, newhash = audio_bytes(destination_site, candidate, new[word])
        if oldhash != newhash:
            raise ValueError(f"Audio differs: {slug}: {word}")
        shared.add(f"{newhash}.mp3")
        variants[word].add(newhash)
    def other_files(root):
        return {p.relative_to(root) for p in root.rglob("*") if p.is_file()
                and not any(part.startswith(".") for part in p.relative_to(root).parts)
                and not fnmatchcase(p.name, "qa-*.png")
                and not p.relative_to(root).as_posix().startswith("assets/audio/words/")
                and p.relative_to(root).as_posix() != "data/audio_timings.js"}
    before, after = other_files(original), other_files(candidate)
    if before != after:
        raise ValueError(f"Non-word file set changed: {slug}")
    for rel in before:
        if sha256((original / rel).read_bytes()).digest() != sha256((candidate / rel).read_bytes()).digest():
            raise ValueError(f"Non-word file changed: {slug}: {rel}")
    site_audio_digest(destination_site, candidate)
    return {"wordMappings": len(old), "unchangedFiles": len(before), "shared": shared, "variants": variants}


def verify_site(source_site, destination_site, ready, compare_library=True):
    """Compare every source mapping, unchanged asset, timing and shared clip."""
    source_slugs = set(ready)
    dest_slugs = {p.name for p in (destination_site / "lessons").iterdir() if p.is_dir()}
    if source_slugs != dest_slugs:
        raise ValueError("Candidate course set does not match the accepted manifest")
    counts = defaultdict(int)
    def root_files(site):
        return {p.relative_to(site) for p in site.rglob("*") if p.is_file()
                and not any(part.startswith(".") for part in p.relative_to(site).parts)
                and p.relative_to(site).parts[0] != "lessons"
                and not p.relative_to(site).as_posix().startswith("assets/shared-word-audio/")}
    if compare_library:
        before_root, after_root = root_files(source_site), root_files(destination_site)
        if before_root != after_root:
            raise ValueError("Library-level file set changed")
        for rel in before_root:
            if sha256((source_site / rel).read_bytes()).digest() != sha256((destination_site / rel).read_bytes()).digest():
                raise ValueError(f"Library-level file changed: {rel}")
            counts["unchangedLibraryFiles"] += 1
    variant_hashes = defaultdict(set)
    expected_shared = set()
    for slug in sorted(source_slugs):
        result = verify_lesson_pair(source_site, destination_site, slug)
        expected_shared.update(result["shared"])
        for word, values in result["variants"].items():
            variant_hashes[word].update(values)
        counts["wordMappings"] += result["wordMappings"]
        counts["unchangedFiles"] += result["unchangedFiles"]
    files = list((destination_site / SHARED_DIR).glob("*.mp3"))
    actual_shared = {p.name for p in (destination_site / SHARED_DIR).iterdir()}
    if actual_shared != expected_shared or any(p.is_symlink() or not p.is_file() for p in files):
        raise ValueError("Shared audio contains missing, unexpected or non-regular files")
    return {"passed": True, "lessons": len(source_slugs), **counts,
            "sharedFiles": len(files), "sharedBytes": sum(p.stat().st_size for p in files),
            "wordsWithMultipleRecordings": sum(len(v) > 1 for v in variant_hashes.values())}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["prepare", "verify"])
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--site", type=Path, required=True)
    p.add_argument("--ready", type=Path, required=True)
    p.add_argument("--report", type=Path, required=True)
    a = p.parse_args()
    ready = json.loads(a.ready.read_text(encoding="utf-8"))
    if a.command == "prepare":
        prepared = prepare_site(a.source, a.site, ready)
        result = {"lessons": len(prepared), "wordMappings": sum(x["wordMappings"] for x in prepared.values()),
                  "sourceWordBytes": sum(x["sourceWordBytes"] for x in prepared.values())}
    else:
        result = verify_site(a.source, a.site, ready)
    a.report.parent.mkdir(parents=True, exist_ok=True)
    a.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
