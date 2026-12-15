"""Build the portable catalogue and connect verified skill-built lessons."""

import argparse
from fnmatch import fnmatchcase
from hashlib import file_digest, sha256
import html
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import urlsplit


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


def accept_lesson(slug, report):
    work = CORPUS / "work/lessons" / slug
    if not (work / "index.html").is_file():
        raise ValueError(f"Lesson build has not been staged: {slug}")
    evidence = read_json(report)
    if evidence.get("slug") != slug or evidence.get("passed") is not True:
        raise ValueError(f"No matching passing lesson report: {report}")
    if evidence.get("lessonSha256") != lesson_digest(work):
        raise ValueError(f"Lesson build differs from the verified files: {slug}")
    for name in ("assets/ui", "assets/scenes", "assets/figures", "assets/audio", "data"):
        if not (work / name).is_dir():
            raise ValueError(f"Expected lesson directory is missing: {name}")
    destination = SITE / "lessons" / slug
    shutil.copytree(work, destination, dirs_exist_ok=True, ignore=ignore_lesson_artifacts)
    cover = read_json(work / "data/lesson_data.json")["meta"]["heroCover"]
    registered = read_json(CORPUS / "ready.json", {})
    registered[slug] = {"cover": cover, "report": report.resolve().relative_to(ROOT).as_posix()}
    write(CORPUS / "ready.json", json.dumps(registered, ensure_ascii=False, indent=2) + "\n")


def build_catalog():
    data = read_json(CORPUS / "catalog.json")
    sources = read_json(CORPUS / "sources.json", {})
    ready = read_json(CORPUS / "ready.json", {})
    titles = read_json(CORPUS / "titles-zh.json", {})
    info = read_json(CORPUS / "lesson-info.json", {})
    keyword_names = read_json(CORPUS / "keywords-zh.json")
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
            article["lesson"] = entry
            article["cover"] = f"lessons/{slug}/{ready[slug]['cover']}"
    write(SITE / "catalog.js", "window.SCIENCE_CATALOG = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n")
    print(f"Published local catalog: {len(data['articles'])} articles, {len(ready)} verified lessons")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", nargs=2, metavar=("SLUG", "SOURCE_DIR"))
    parser.add_argument("--accept", nargs=2, metavar=("SLUG", "REPORT_JSON"))
    args = parser.parse_args()
    skill = Path(os.environ.get("KIDS_SCIENCE_SKILL", DEFAULT_SKILL))
    if args.stage:
        slug, source = args.stage
        print(stage_lesson(slug, Path(source), skill))
    elif args.accept:
        slug, report = args.accept
        accept_lesson(slug, Path(report))
        build_catalog()
    else:
        build_catalog()


if __name__ == "__main__":
    main()
