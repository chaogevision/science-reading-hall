"""Package one shared-audio lesson with exactly the local clips it needs."""

import argparse
from hashlib import sha256
import html
from pathlib import Path
import re
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile
import shared_audio


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    parser.add_argument("--site", type=Path, default=ROOT / "site")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", args.slug):
        raise ValueError("Invalid lesson slug")
    site, output = args.site.resolve(), args.output.resolve()
    lesson = site / "lessons" / args.slug
    if not (lesson / "index.html").is_file() or not output.parent.is_dir() or output.is_relative_to(site):
        raise ValueError("Lesson or output directory is missing, or output is inside the site")
    shared_audio.site_audio_digest(site, lesson)
    _, _, _, mapping = shared_audio.read_map(lesson / "data/audio_timings.js")
    clips = sorted({Path(rel).name for rel in mapping.values()})
    title = html.escape(args.slug)
    index = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
             '<meta name="viewport" content="width=device-width, initial-scale=1">'
             '<title>科学点读馆 · 单篇课程</title><h1>科学点读馆 · 单篇课程</h1>'
             f'<p><a href="lessons/{title}/index.html">打开课程</a></p></html>')
    with tempfile.NamedTemporaryFile(prefix="lesson-", suffix=".zip", dir=output.parent, delete=False) as f:
        pending = Path(f.name)
    try:
        with ZipFile(pending, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
            prefix = Path("科学点读馆")
            archive.writestr((prefix / "index.html").as_posix(), index)
            for file in sorted(lesson.rglob("*")):
                rel = file.relative_to(lesson)
                if any(part.startswith(".") for part in rel.parts) or (file.name.startswith("qa-") and file.suffix == ".png"):
                    continue
                if file.is_symlink():
                    raise ValueError(f"Symlink is not portable: {file}")
                if file.is_file():
                    archive.write(file, (prefix / "lessons" / args.slug / rel).as_posix())
            for name in clips:
                clip = site / shared_audio.SHARED_DIR / name
                content = clip.read_bytes()
                if sha256(content).hexdigest() + ".mp3" != name:
                    raise ValueError(f"Shared MP3 changed while packaging: {clip}")
                archive.writestr((prefix / shared_audio.SHARED_DIR / name).as_posix(), content)
        with ZipFile(pending) as archive:
            if archive.testzip() is not None:
                raise ValueError("Standalone archive failed CRC")
        pending.replace(output)
    finally:
        pending.unlink(missing_ok=True)
    print(f"{output} ({output.stat().st_size / 1024**2:.1f} MiB; {len(clips)} shared clips)")


if __name__ == "__main__":
    main()
