"""Verify a shared-audio migration with an identical pre-existing mobile overlap.

This is only for already accepted legacy lessons. New lessons must pass the
strict layout check via verify_lesson.py before acceptance.
"""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from zoneinfo import ZoneInfo

from build_library import lesson_digest
from shared_audio import site_audio_digest, verify_lesson_pair

ROOT = Path(__file__).resolve().parents[1]


def position_result(slug, site, env):
    selected = env.copy()
    selected["SJK_PORTABLE_SITE"] = str(site)
    p = subprocess.run(["node", str(ROOT / "tools/verify_scene_positions.mjs"), slug],
                       env=selected, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    match = re.search(r"^AssertionError \[ERR_ASSERTION\]: (\d+)px: (.+)$", p.stdout, re.MULTILINE)
    return p, match


def portable_output(output):
    """Do not put the maintainer's absolute local path in a public report."""
    return re.sub(r"file://[^\s]+/verify_scene_positions\.mjs", "verify_scene_positions.mjs", output)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("slug")
    p.add_argument("--baseline-site", type=Path, required=True)
    p.add_argument("--shared-site", type=Path, required=True)
    p.add_argument("--source-report", type=Path, required=True)
    p.add_argument("--screenshots-dir", type=Path, required=True)
    p.add_argument("--report", type=Path, required=True)
    a = p.parse_args()
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", a.slug):
        raise ValueError("Invalid slug")
    baseline, site = a.baseline_site.resolve(), a.shared_site.resolve()
    original, candidate = baseline / "lessons" / a.slug, site / "lessons" / a.slug
    original_digest = lesson_digest(original)
    source_report = json.loads(a.source_report.read_text(encoding="utf-8"))
    if source_report.get("slug") != a.slug or source_report.get("passed") is not True or source_report.get("lessonSha256") != original_digest:
        raise ValueError("Existing accepted source report does not match the baseline lesson")
    verify_lesson_pair(baseline, site, a.slug)
    verified_digest, verified_audio = lesson_digest(candidate), site_audio_digest(site, candidate)
    env = os.environ.copy()
    env["QA_SCREENSHOT_DIR"] = str(a.screenshots_dir.resolve())
    if a.screenshots_dir.resolve().is_relative_to(site):
        raise ValueError("Screenshots must be outside the candidate site")
    candidate_result, candidate_match = position_result(a.slug, site, env)
    baseline_result, baseline_match = position_result(a.slug, baseline, env)
    if not (candidate_result.returncode and baseline_result.returncode and candidate_match and baseline_match
            and candidate_match.group(0) == baseline_match.group(0)):
        raise ValueError("The position failure is not identical to the accepted baseline")
    width = int(candidate_match.group(1))
    cards = json.loads(candidate_match.group(2))
    if (len(cards) != 2 or not any(card.get("overlappingHotspots") for card in cards)
            or any(card.get("labels") != 5 or card.get("hotspots") != (5 if width <= 700 else 0)
                   or card.get("overlaps") or card.get("overflow") or card.get("coveredAnchors") for card in cards)):
        raise ValueError("Baseline failure includes a different geometry problem")
    browser = subprocess.run(["node", str(ROOT / "corpus/work/qa/scripts/verify_app.mjs"), str(candidate)],
                             env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    match = re.search(r"^SUMMARY (\d+)/(\d+) checks passed$", browser.stdout, re.MULTILINE)
    unchanged = (lesson_digest(candidate) == verified_digest and site_audio_digest(site, candidate) == verified_audio
                 and lesson_digest(original) == original_digest)
    passed = unchanged and browser.returncode == 0 and match is not None and match.group(1) == match.group(2) == "34"
    report = {"slug": a.slug, "passed": passed, "mode": "shared-audio", "checks": 34 if match else 0,
              "lessonSha256": verified_digest, "sharedAudioSha256": verified_audio,
              "baselineLessonSha256": original_digest, "layoutStatus": "baseline-overlap-unchanged",
              "baselinePositionSignature": candidate_match.group(0),
              "checkedAt": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds"),
              "output": "Candidate and baseline have identical pre-existing position failures.\n"
                        + "BASELINE:\n" + portable_output(baseline_result.stdout)
                        + "\nCANDIDATE:\n" + portable_output(candidate_result.stdout)
                        + "\nBROWSER:\n" + browser.stdout}
    a.report.parent.mkdir(parents=True, exist_ok=True)
    pending = a.report.with_suffix(".json.part")
    pending.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(a.report)
    print(f"{a.slug}: {'PASS migration regression checks; unchanged baseline mobile overlap' if passed else 'FAIL browser checks'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
