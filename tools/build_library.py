"""Build the portable catalogue and connect verified skill-built lessons."""

import argparse
from fnmatch import fnmatchcase
from hashlib import file_digest, sha256
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid
from urllib.parse import urlsplit
import shared_audio


ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
CORPUS = ROOT / "corpus"
DEFAULT_SKILL = Path(os.environ.get("KIDS_SCIENCE_SKILL", str(ROOT.parent / "kids-science-notebook")))
ARTICLE_LICENSE = "https://creativecommons.org/licenses/by/4.0/"


def read_json(path, fallback=None):
    if not path.exists() and fallback is not None:
        return fallback
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_suffix(path.suffix + ".part")
    staging.write_text(content, encoding="utf-8")
    staging.replace(path)


def article_map():
    return {item["slug"]: item for item in read_json(CORPUS / "catalog.json")["articles"]}


def ignore_lesson_artifacts(_directory, names):
    return {name for name in names if name.startswith(".") or fnmatchcase(name, "qa-*.png")}


def lesson_digest(lesson):
    """Hash the files that will be copied into the portable lesson."""
    digest = sha256()
    for path in sorted(lesson.rglob("*")):
        relative = path.relative_to(lesson)
        if ignore_lesson_artifacts(None, relative.parts):
            continue
        if path.is_symlink():
            raise ValueError(f"The portable lesson cannot include a symlink: {relative}")
        if path.is_file():
            digest.update(relative.as_posix().encode("utf-8") + b"\0")
            with path.open("rb") as content:
                digest.update(file_digest(content, "sha256").digest())
    return digest.hexdigest()


def stage_lesson(slug, source, skill):
    article = article_map()[slug]
    study = read_json(source / "data/lesson_data.json")
    sources = read_json(CORPUS / "sources.json", {}).get(slug, {})
    info = {
        "authors": study["meta"].get("authors"),
        "paperSource": study["meta"].get("paperSource"),
        "pdfUrl": sources.get("pdfUrl"),
        "researchUrl": sources.get("researchUrl"),
    }
    info.update(read_json(CORPUS / "lesson-info.json", {}).get(slug, {}))
    if study["meta"]["title"] != article["title"]:
        raise ValueError(f"Lesson and SJK article have different titles: {study['meta']['title']} · {article['title']}")
    for key in ("authors", "paperSource", "pdfUrl"):
        if not info.get(key):
            raise ValueError(f"Missing lesson attribution field {key}: {slug}")
    authors = info["authors"]
    contributors = f"{authors} · 英文版改编 {info['adaptedBy']}" if info.get("adaptedBy") else authors
    editors = study["meta"].get("editors")
    if editors:
        contributors += f" · 英文版编校 {editors}"
    date = info.get("citationDate", article["month"])
    study["meta"].update(info.get("meta", {}))
    study["meta"].update({
        "articleUrl": article["url"],
        "authors": authors,
        "paperSource": info["paperSource"],
        "footerSource": f"{contributors} · {article['title']} · Science Journal for Kids and Teens ({date})",
        "footerNote": "中文翻译、读前故事、词卡、教学插画和练习由科学点读馆改编。原文图注保留其署名。",
    })
    destination = CORPUS / "work" / "lessons" / slug
    if source.resolve() != destination.resolve():
        for name in ("scenes", "figures", "ui", "audio"):
            source_assets = source / "assets" / name
            if source_assets.is_dir():
                shutil.copytree(source_assets, destination / "assets" / name, dirs_exist_ok=True)
        for name in ("audio_timings.js", "audio_manifest.json"):
            source_file = source / "data" / name
            if source_file.is_file():
                (destination / "data").mkdir(parents=True, exist_ok=True)
                shutil.copy2(source_file, destination / "data" / name)
    write(destination / "data/lesson_data.json", json.dumps(study, ensure_ascii=False, indent=2) + "\n")
    subprocess.run([sys.executable, "-B", str(skill / "scripts/build_project.py"), str(destination)], check=True)

    # A vocabulary highlight must not split a token such as polymer's or
    # polymer’s: narration timings and the offline word map use whole tokens.
    reader = destination / "app.js"
    app = reader.read_text(encoding="utf-8")
    original_guard = '      if (prevCh === "-" || nextCh === "-") continue;'
    token_guard = '''      const leftInsideWord = /['’]/.test(prevCh) && /[A-Za-z0-9]/.test(text[m.index - 2] || "");
      const rightInsideWord = /['’]/.test(nextCh) && /[A-Za-z0-9]/.test(text[m.index + m[0].length + 1] || "");
      if (prevCh === "-" || nextCh === "-" || leftInsideWord || rightInsideWord) continue;'''
    if app.count(original_guard) != 1:
        raise ValueError("Skill reader tokenization changed; review the local compatibility fix")
    write(reader, app.replace(original_guard, token_guard))

    links = [('返回科学点读馆', '../../index.html#library'), ('查看 SJK 原文页', article["url"]),
             ('原文 PDF', info["pdfUrl"]), ('原文授权 CC BY 4.0', ARTICLE_LICENSE)]
    if info.get("researchUrl"):
        links.insert(3, ("查看研究论文", info["researchUrl"]))
    links.extend((credit["label"], credit["url"]) for credit in info.get("assetSources", []))
    html_links = []
    for label, url in links:
        parts = urlsplit(url)
        if parts.scheme in {"http", "https"} and parts.hostname in {"doi.org", "dx.doi.org"}:
            parts = parts._replace(scheme="https", netloc="doi.org")
            url = parts.geturl()
        attrs = ""
        if parts.scheme in {"http", "https"} and parts.hostname:
            attrs = ' target="_blank" rel="noopener noreferrer"'
        elif not url.startswith("../../index.html"):
            raise ValueError(f"Unexpected attribution link: {url}")
        html_links.append(f'<a href="{html.escape(url, quote=True)}"{attrs}>{html.escape(label)}</a>')
    nav = '\n'.join(html_links)
    entry = destination / "index.html"
    page = entry.read_text(encoding="utf-8")
    cover = html.escape(study["meta"].get("heroCover", "assets/ui/hero_cover.png"), quote=True)
    page = page.replace('src="assets/ui/hero_cover.png"', f'src="{cover}"')
    shutil.copy2(SITE / "assets/lesson-library.css", destination / "assets/ui/lesson-library.css")
    shutil.copy2(SITE / "assets/lesson-library.js", destination / "assets/ui/lesson-library.js")
    page = page.replace('</head>', '<link rel="stylesheet" href="assets/ui/lesson-library.css">\n</head>')
    page = page.replace('<footer class="footer">',
                        f'<footer class="footer"><nav class="library-sources" aria-label="课程来源">{nav}</nav>')
    page = page.replace('<div class="hero-left">',
                        '<div class="hero-left"><a class="library-return" href="../../index.html#library">科学点读馆</a>')
    page = page.replace('<script src="app.js"></script>',
                        '<script src="app.js"></script>\n<script src="assets/ui/lesson-library.js"></script>')
    write(entry, page)
    return destination


def prepare_shared_candidate(slug):
    """Prepare one isolated release candidate without changing the live site."""
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError("Invalid lesson slug")
    work = CORPUS / "work" / "lessons" / slug
    if not (work / "index.html").is_file():
        raise ValueError(f"Lesson build has not been staged: {slug}")
    candidate = CORPUS / "work" / "shared-candidates" / slug / uuid.uuid4().hex
    candidate.mkdir(parents=True, exist_ok=False)
    site = candidate / "site"
    shared_audio.prepare_lesson(CORPUS / "work", slug, site)
    lesson = site / "lessons" / slug
    metadata = {"slug": slug, "sourceLessonSha256": lesson_digest(work),
                "candidateLessonSha256": lesson_digest(lesson),
                "sharedAudioSha256": shared_audio.site_audio_digest(site, lesson)}
    write(candidate / "metadata.json", json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
    print(f"Shared candidate: {site}")
    print(f"Run: python3 -B tools/verify_lesson.py {slug} --shared-site '{site}' --report '{candidate / 'report.json'}'")
    print("Review the generated screenshots, then pass that report with --shared-report to --accept.")
    return candidate


def accept_lesson(slug, report, shared_report=None):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError("Invalid lesson slug")
    work = CORPUS / "work/lessons" / slug
    if not (work / "index.html").is_file():
        raise ValueError(f"Lesson build has not been staged: {slug}")
    evidence = read_json(report)
    if evidence.get("slug") != slug or evidence.get("passed") is not True:
        raise ValueError(f"No matching passing lesson report: {report}")
    if evidence.get("lessonSha256") != lesson_digest(work):
        raise ValueError(f"Lesson build differs from the verified files: {slug}")
    source_report_ref = report.resolve().relative_to(ROOT.resolve()).as_posix()
    cover = read_json(work / "data/lesson_data.json")["meta"]["heroCover"]
    for name in ("assets/ui", "assets/scenes", "assets/figures", "assets/audio", "data"):
        if not (work / name).is_dir():
            raise ValueError(f"Expected lesson directory is missing: {name}")
    destination = SITE / "lessons" / slug
    shared_report_path = None
    registered = read_json(CORPUS / "ready.json", {})
    shared_dest = SITE / shared_audio.SHARED_DIR
    shared_mode = shared_dest.exists() or any("sharedReport" in row for row in registered.values())
    if shared_mode:
        if shared_dest.is_symlink() or not shared_dest.is_dir():
            raise ValueError("The shared audio library is missing or is a symlink")
        if shared_report is None:
            raise ValueError("Shared-audio site: run --prepare-shared, verify the candidate, and pass --shared-report")
        candidate = shared_report.resolve().parent
        permitted = (CORPUS / "work" / "shared-candidates" / slug).resolve()
        if not candidate.is_relative_to(permitted) or candidate == permitted:
            raise ValueError("Shared report is not in this lesson's candidate workspace")
        metadata = read_json(candidate / "metadata.json")
        evidence_shared = read_json(shared_report)
        candidate_site = candidate / "site"
        candidate_lesson = candidate_site / "lessons" / slug
        if metadata.get("slug") != slug or metadata.get("sourceLessonSha256") != lesson_digest(work):
            raise ValueError("Authoring lesson changed after the shared candidate was prepared")
        if (evidence_shared.get("slug") != slug or evidence_shared.get("passed") is not True
                or evidence_shared.get("mode") != "shared-audio"
                or evidence_shared.get("checks") != 34
                or evidence_shared.get("layoutStatus") != "passed"
                or evidence_shared.get("lessonSha256") != lesson_digest(candidate_lesson)
                or evidence_shared.get("sharedAudioSha256") != shared_audio.site_audio_digest(candidate_site, candidate_lesson)
                or metadata.get("candidateLessonSha256") != evidence_shared.get("lessonSha256")
                or metadata.get("sharedAudioSha256") != evidence_shared.get("sharedAudioSha256")):
            raise ValueError("Shared candidate or its report no longer matches the verified files")
        shared_audio.verify_site(CORPUS / "work", candidate_site, {slug: {}}, compare_library=False)
        _, _, _, candidate_map = shared_audio.read_map(candidate_lesson / "data/audio_timings.js")
        expected_names = {Path(rel).name for rel in candidate_map.values()}
        if {p.name for p in (candidate_site / shared_audio.SHARED_DIR).iterdir()} != expected_names:
            raise ValueError("Candidate shared library has missing or unexpected files")
        for source in (candidate_site / shared_audio.SHARED_DIR).iterdir():
            if source.is_symlink() or not source.is_file():
                raise ValueError(f"Invalid candidate audio: {source}")
            target = shared_dest / source.name
            if target.is_symlink() or (target.exists() and target.read_bytes() != source.read_bytes()):
                raise ValueError(f"Existing shared audio differs: {target}")
            if not target.exists():
                pending = target.with_name(f".{target.name}.{uuid.uuid4().hex}.part")
                shutil.copy2(source, pending)
                pending.replace(target)
        pending_lesson = destination.with_name(f".{slug}.{uuid.uuid4().hex}.part")
        shutil.copytree(candidate_lesson, pending_lesson, ignore=ignore_lesson_artifacts)
        backup = CORPUS / "work" / "shared-accept-backups" / slug / uuid.uuid4().hex
        backup.mkdir(parents=True, exist_ok=False)
        if destination.is_symlink():
            raise ValueError(f"Lesson destination is a symlink: {destination}")
        old_lesson = backup / "lesson"
        shared_report_path = CORPUS / "qa" / "shared-audio" / f"{slug}.json"
        tracked = [CORPUS / "ready.json", SITE / "catalog.js", shared_report_path]
        snapshots = {path: path.read_bytes() if path.is_file() else None for path in tracked}
        for i, content in enumerate(snapshots.values()):
            if content is not None:
                (backup / f"original-file-{i}").write_bytes(content)
        if destination.exists():
            destination.rename(old_lesson)
        installed = False
        try:
            pending_lesson.rename(destination)
            installed = True
            evidence_shared["baselineLessonSha256"] = evidence["lessonSha256"]
            write(shared_report_path, json.dumps(evidence_shared, ensure_ascii=False, indent=2) + "\n")
            registered[slug] = {"cover": cover, "report": source_report_ref,
                                "sharedReport": shared_report_path.resolve().relative_to(ROOT.resolve()).as_posix()}
            write(CORPUS / "ready.json", json.dumps(registered, ensure_ascii=False, indent=2) + "\n")
            build_catalog()
        except Exception:
            if installed and destination.exists():
                destination.rename(backup / "failed-lesson")
            if old_lesson.exists():
                old_lesson.rename(destination)
            for i, (path, content) in enumerate(snapshots.items()):
                if content is None:
                    if path.exists():
                        path.rename(backup / f"new-file-{i}")
                else:
                    write(path, content.decode("utf-8"))
            raise
        return
    else:
        if shared_report is not None:
            raise ValueError("Shared report supplied for a legacy site")
        shutil.copytree(work, destination, dirs_exist_ok=True, ignore=ignore_lesson_artifacts)
    registered[slug] = {"cover": cover, "report": source_report_ref}
    write(CORPUS / "ready.json", json.dumps(registered, ensure_ascii=False, indent=2) + "\n")
    build_catalog()


def build_catalog():
    data = read_json(CORPUS / "catalog.json")
    sources = read_json(CORPUS / "sources.json", {})
    ready = read_json(CORPUS / "ready.json", {})
    titles = read_json(CORPUS / "titles-zh.json", {})
    info = read_json(CORPUS / "lesson-info.json", {})
    keyword_names = read_json(CORPUS / "keywords-zh.json")
    shared_dest = SITE / shared_audio.SHARED_DIR
    shared_mode = shared_dest.exists() or any("sharedReport" in row for row in ready.values())
    if shared_mode and (shared_dest.is_symlink() or not shared_dest.is_dir()):
        raise ValueError("The shared audio library is missing or is a symlink")
    used_keywords = {keyword for article in data["articles"] for keyword in article["keywords"]}
    missing_keywords = sorted(used_keywords - set(keyword_names))
    if missing_keywords:
        print(f"Source catalogue has keywords needing Chinese names: {missing_keywords}", file=sys.stderr)
    catalog_slugs = {article["slug"] for article in data["articles"]}
    source_slugs = set(sources)
    missing_sources = sorted(catalog_slugs - source_slugs)
    if missing_sources:
        raise ValueError(f"Source metadata missing for catalogue articles: {missing_sources}")
    data["keywordNames"] = {keyword: keyword_names.get(keyword, keyword) for keyword in sorted(used_keywords)}
    for article in data["articles"]:
        slug = article["slug"]
        pdf_url = sources[slug].get("pdfUrl")
        parsed_pdf_url = urlsplit(pdf_url or "")
        if parsed_pdf_url.scheme != "https" or parsed_pdf_url.hostname != "www.sciencejournalforkids.org" or not parsed_pdf_url.path.lower().endswith(".pdf"):
            raise ValueError(f"Missing or invalid official SJK PDF URL: {slug}")
        article["pdfUrl"] = pdf_url
        article.pop("imageUrl", None)
        current = info.get(slug, {})
        title = current.get("titleCn") or titles.get(slug)
        if title:
            article["titleCn"] = title
        if current.get("summaryCn"):
            article["summaryCn"] = current["summaryCn"]
        if slug in ready:
            entry = f"lessons/{slug}/index.html"
            report = read_json(ROOT / ready[slug]["report"])
            if report.get("slug") != slug or report.get("passed") is not True or not (SITE / entry).is_file():
                raise ValueError(f"Ready lesson has no matching proof or site entry: {slug}")
            if shared_mode:
                shared_ref = ready[slug].get("sharedReport")
                if shared_ref != f"corpus/qa/shared-audio/{slug}.json":
                    raise ValueError(f"Shared lesson has no release report: {slug}")
                shared_report = read_json(ROOT / shared_ref, {})
                published = SITE / "lessons" / slug
                if (shared_report.get("slug") != slug or shared_report.get("passed") is not True
                        or shared_report.get("mode") != "shared-audio" or shared_report.get("checks") != 34
                        or shared_report.get("layoutStatus") not in {"passed", "baseline-overlap-unchanged"}
                        or shared_report.get("baselineLessonSha256") != report.get("lessonSha256")
                        or shared_report.get("lessonSha256") != lesson_digest(published)
                        or shared_report.get("sharedAudioSha256") != shared_audio.site_audio_digest(SITE, published)):
                    raise ValueError(f"Shared lesson has no matching release proof: {slug}")
                if shared_report.get("layoutStatus") == "baseline-overlap-unchanged" and not shared_report.get("baselinePositionSignature"):
                    raise ValueError(f"Shared lesson is missing its baseline layout comparison: {slug}")
            article["lesson"] = entry
            article["cover"] = f"lessons/{slug}/{ready[slug]['cover']}"
    write(SITE / "catalog.js", "window.SCIENCE_CATALOG = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n")
    print(f"Published local catalog: {len(data['articles'])} articles, {len(ready)} verified lessons")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--stage", nargs=2, metavar=("SLUG", "SOURCE_DIR"))
    actions.add_argument("--accept", nargs=2, metavar=("SLUG", "REPORT_JSON"))
    actions.add_argument("--prepare-shared", metavar="SLUG")
    parser.add_argument("--shared-report", type=Path, help="Verified report for the prepared shared-audio candidate")
    args = parser.parse_args()
    if args.shared_report and not args.accept:
        parser.error("--shared-report requires --accept")
    skill = Path(os.environ.get("KIDS_SCIENCE_SKILL", DEFAULT_SKILL))
    if args.prepare_shared:
        prepare_shared_candidate(args.prepare_shared)
    elif args.stage:
        slug, source = args.stage
        print(stage_lesson(slug, Path(source), skill))
    elif args.accept:
        slug, report = args.accept
        accept_lesson(slug, Path(report), args.shared_report)
    else:
        build_catalog()


if __name__ == "__main__":
    main()
