"""Run the original notebook skill's browser verifier and record its evidence."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
from zoneinfo import ZoneInfo

from build_library import lesson_digest
from shared_audio import site_audio_digest


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--shared-site", type=Path,
                        help="Verify a published shared-audio candidate site rather than an authoring lesson")
    parser.add_argument("--screenshots-dir", type=Path,
                        help="Save screenshots here, outside the candidate site")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9-]+", args.slug):
        raise ValueError("Expected one catalogue slug")
    work = ROOT / "corpus/work"
    site = args.shared_site.resolve() if args.shared_site else None
    lesson = (site / "lessons" / args.slug) if site else (work / "lessons" / args.slug)
    report = args.report or (ROOT / "corpus/qa/shared-audio" / f"{args.slug}.json" if site else ROOT / "corpus/qa" / f"{args.slug}.json")
    if not (lesson / "index.html").is_file():
        raise ValueError(f"Lesson build has not been staged: {args.slug}")
    verified_digest = lesson_digest(lesson)
    verified_audio = site_audio_digest(site, lesson) if site else None
    env = os.environ.copy()
    if site:
        env["SJK_PORTABLE_SITE"] = str(site)
        screenshots = (args.screenshots_dir or (work / "qa-shared" / args.slug)).resolve()
        if screenshots.is_relative_to(site):
            raise ValueError("Shared-site screenshots must be saved outside the candidate site")
        env["QA_SCREENSHOT_DIR"] = str(screenshots)
    commands = [
        ["node", str(ROOT / "tools/verify_scene_positions.mjs"), args.slug],
        ["node", str(work / "qa/scripts/verify_app.mjs"), str(lesson)],
    ]
    output = ""
    for command in commands:
        result = subprocess.run(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
        output += result.stdout
        if result.returncode:
            break
    match = re.search(r"^SUMMARY (\d+)/(\d+) checks passed$", output, re.MULTILINE)
    unchanged = lesson_digest(lesson) == verified_digest
    if site:
        unchanged = unchanged and site_audio_digest(site, lesson) == verified_audio
    if not unchanged:
        output += "Lesson files changed during verification. Run the checks on the updated build.\n"
    print(output, end="")
    passed = unchanged and result.returncode == 0 and match is not None and match[1] == match[2]
    evidence = {
        "slug": args.slug,
        "passed": passed,
        "lessonSha256": verified_digest,
        "checkedAt": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds"),
        "checks": int(match[2]) if match else 0,
        "output": output,
    }
    if site:
        evidence.update(mode="shared-audio", sharedAudioSha256=verified_audio,
                        layoutStatus="passed" if passed else "failed")
    report.parent.mkdir(parents=True, exist_ok=True)
    pending = report.with_suffix(".json.part")
    pending.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(report)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
