"""Prepare local SJK PDF text for side-by-side editorial review.

Run with no slugs to refresh the full index, or pass slugs to recheck only
those files. A compatible PyMuPDF installation is required. This reads only
the existing cache. The JSON is a draft with source coordinates, and should
be compared with the rendered PDF before it is used in a lesson.
"""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from statistics import median
from tempfile import NamedTemporaryFile
from unicodedata import category, name

import pymupdf


ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus"
OUTPUT = CORPUS / "extracted"
PDF_PATH = Path("corpus/cache/pdf")
SCHEMA_VERSION = 1
EXTRACTOR = f"1.2-pymupdf-{pymupdf.VersionBind}"
CORE = ("abstract", "introduction", "methods", "results", "discussion", "conclusion")
HEADINGS = {name: name for name in CORE} | {
    "materials and methods": "methods",
    "conclusions": "conclusion",
    "results and discussion": "results-and-discussion",
    "discussion and conclusion": "discussion-and-conclusion",
}
SUPPLEMENT = {"glossary of key terms", "glossary", "check your understanding", "references"}
CAPTION = re.compile(r"^(?:(?:fig(?:ure)?\.?|table)\s+\d+[a-z]?\s*[:.]|please see\s*$)", re.I)
LIST = re.compile(r"^(?:\d+[.)]\s|[•●◦▪‣]\s*)")
IN_WORD_HYPHENS = "-\u00ad\u2010\u2011"
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
        pending = Path(out.name)
        try:
            json.dump(data, out, ensure_ascii=False, indent=2)
            out.write("\n")
            out.close()
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def normalized(text):
    return " ".join(text.split()).casefold()


def family(font):
    return font.split("-")[0]


def page_record(page):
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES & ~pymupdf.TEXT_USE_CID_FOR_UNKNOWN_UNICODE
    layers = page.get_text("dict", flags=flags)
    regions = []
    for block in layers["blocks"]:
        for position, line in enumerate(block["lines"], 1):
            text = "".join(span["text"] for span in line["spans"])
            if not text.strip():
                continue
            span = max(line["spans"], key=lambda item: len(item["text"].strip()))
            regions.append({
                "id": f"p{page.number + 1}-b{block['number']}-l{position}",
                "block": block["number"],
                "bbox": [round(value, 3) for value in line["bbox"]],
                "baseline": round(span["origin"][1], 3),
                "direction": [round(value, 4) for value in line["dir"]],
                "font": span["font"],
                "fontSize": round(span["size"], 2),
                "text": text,
                "role": "unclassified",
            })
    mark_graphical_lists(page, regions)
    return {
        "page": page.number + 1,
        "widthPt": layers["width"],
        "heightPt": layers["height"],
        "rotation": page.rotation,
        "regions": regions,
    }


def horizontal(region):
    dx, dy = region["direction"]
    return dx > 0.999 and abs(dy) < 0.02


def column(region):
    # Both generations of the SJK US Letter layout use these body margins.
    # Allow for visible list indents and rounding in differently placed text.
    x0, _, x1, _ = region["bbox"]
    if 28 <= x0 <= 59 and x1 <= 310:
        return 0
    if 303 <= x0 <= 335 and x1 <= 588:
        return 1
    return None


def mark_graphical_lists(page, regions):
    # Older layouts draw a filled dot next to the first text line of an item.
    indented = [region for region in regions if column(region) is not None
                and is_indented(region, column(region)) and region["bbox"][1] > 70]
    if not indented:
        return
    for drawing in page.get_cdrawings():
        x0, y0, x1, y1 = drawing["rect"]
        if (drawing["type"] != "f" or not (3 <= x1 - x0 <= 6.5 and 3 <= y1 - y0 <= 6.5)
                or tuple(item[0] for item in drawing["items"]) != ("c", "c", "c", "c")):
            continue
        midpoint = (y0 + y1) / 2
        for region in indented:
            if 1 <= region["bbox"][0] - x1 <= 8 and 0 <= region["baseline"] - midpoint <= 7:
                region["listMarkerBbox"] = [round(value, 3) for value in drawing["rect"]]


def list_start(region):
    return "listMarkerBbox" in region or bool(LIST.match(region["text"].lstrip()))


def body_profile(pages):
    weights = Counter()
    for page in pages:
        for region in page["regions"]:
            x0, y0, x1, y1 = region["bbox"]
            if (column(region) is not None and horizontal(region)
                    and y0 > 70 and y1 < 751 and x1 - x0 > 105
                    and 8 <= region["fontSize"] <= 13 and len(region["text"].split()) >= 5):
                style = (family(region["font"]), round(region["fontSize"], 1))
                weights[style] += len(region["text"])
    return weights.most_common(1)[0][0] if weights else None


def provenance(lines):
    grouped = {}
    for page, region in lines:
        grouped.setdefault(page, []).append(region["id"])
    return [{"page": page, "regionIds": ids} for page, ids in grouped.items()]


def flag(flags, code, page=None, regions=(), *, level="review", **details):
    issue = {"code": code, "level": level, **details}
    if page is not None:
        issue["page"] = page
    if regions:
        issue["regionIds"] = [region["id"] for region in regions]
    flags.append(issue)


def classify_page(page, style, flags):
    found = []
    duplicate_lines = []
    seen = {}
    first_in_block = {}
    page_number = page["page"]
    for region in page["regions"]:
        first_in_block.setdefault(region["block"], region)
        text = region["text"].strip()
        x0, y0, x1, y1 = region["bbox"]
        if y1 <= 68 or y0 >= 752:
            region["role"] = "margin"
            continue
        prior = seen.setdefault(text, [])
        if any(abs(x0 - p["bbox"][0]) <= 1.25 and abs(y0 - p["bbox"][1]) <= 1.25
               and abs(x1 - p["bbox"][2]) <= 1.25 for p in prior):
            region["role"] = "duplicate_glyph_layer"
            duplicate_lines.append(region)
            continue
        prior.append(region)
        label = normalized(text).strip(":")
        size = region["fontSize"]
        if label in HEADINGS and size >= 16 and horizontal(region):
            found.append((region, HEADINGS[label]))
            region["role"] = "section_heading"
        elif label in SUPPLEMENT and size >= 12 and horizontal(region):
            found.append((region, "supplement"))
            region["role"] = "supplement_heading"
        elif CAPTION.match(first_in_block[region["block"]]["text"].lstrip()):
            region["role"] = "figure_or_table_text"
        elif (style is not None and family(region["font"]) == style[0]
              and abs(size - style[1]) <= 0.65):
            region["role"] = "possible_body"
        else:
            region["role"] = "other_text"
    if duplicate_lines:
        flag(flags, "overprinted_text", page_number, duplicate_lines, level="note")
    return sorted(found, key=lambda item: (item[0]["bbox"][1], item[0]["bbox"][0]))


def lane_groups(regions, style):
    """Preserve PDF paragraph blocks, splitting unusually spaced lines and lists."""
    gap_samples = [current["baseline"] - previous["baseline"]
                   for previous, current in zip(regions, regions[1:])
                   if previous["block"] == current["block"]
                   and 0.8 * style[1] <= current["baseline"] - previous["baseline"] <= 1.52 * style[1]]
    line_gap = median(gap_samples) if gap_samples else 1.23 * style[1]
    groups = []
    for region in regions:
        if groups:
            previous = groups[-1][-1]
            gap = region["baseline"] - previous["baseline"]
            if (previous["block"] == region["block"] and 0 < gap <= line_gap + 2.8
                    and not list_start(region)):
                groups[-1].append(region)
                continue
        groups.append([region])
    return groups


def is_terminal(text):
    return text.rstrip("\"'”’)]}").endswith((".", "!", "?", "…"))


def is_indented(region, lane):
    return region["bbox"][0] >= (36 if lane == 0 else 312) + 6


def standalone_label(regions):
    text = regions[0]["text"].strip()
    if len(regions) != 1 or len(text) > 72 or is_terminal(text) or list_start(regions[0]):
        return False
    title_words = [word for word in text.split() if len(word) > 2]
    return len(title_words) > 0 and all(word[0].isupper() for word in title_words)


def collect_band(page, regions, section, style, flags):
    if not regions:
        return
    number = page["page"]
    lanes = ([], [])
    pending = []
    # A short last line of a wide figure callout can fit inside a body column.
    # Keep the entire uncertain block together for the reviewer.
    unplaced_blocks = {region["block"] for region in regions
                       if not horizontal(region) or column(region) is None}
    for region in regions:
        lane = None if region["block"] in unplaced_blocks else column(region)
        if lane is None:
            region["role"] = "unplaced_body_style"
            if sum(char.isalpha() for char in region["text"]) >= 6:
                pending.append(region)
            continue
        region["role"] = "body"
        lanes[lane].append(region)
    if pending:
        flag(flags, "unplaced_body_style", number, pending, section=section["id"])
    for lane, items in enumerate(lanes):
        items.sort(key=lambda region: (region["baseline"], region["bbox"][0]))
        for previous, current in zip(items, items[1:]):
            if current["baseline"] - previous["baseline"] < style[1] * 0.45:
                flag(flags, "overlapping_body_lines", number, [previous, current], section=section["id"])
        for regions_in_paragraph in lane_groups(items, style):
            section["fragments"].append((number, lane, regions_in_paragraph))


def layout_sections(pages, style, flags):
    sections = []
    active = None
    supplement_started = False
    counts = Counter()
    for page in pages:
        page_number = page["page"]
        if not page["regions"]:
            flag(flags, "no_text_layer", page_number)
        marks = classify_page(page, style, flags)
        candidates = [region for region in page["regions"] if region["role"] == "possible_body"]
        if supplement_started:
            for region in candidates:
                region["role"] = "supplement"
            if any(marker != "supplement" for _, marker in marks):
                flag(flags, "section_after_supplement", page_number)
            continue
        for anchor, marker in marks:
            top, bottom = anchor["bbox"][1], anchor["bbox"][3]
            before = [region for region in candidates if region["baseline"] <= top]
            if active is None:
                for region in before:
                    region["role"] = "front_matter"
            else:
                collect_band(page, before, active, style, flags)
            touching = [region for region in candidates if top < region["baseline"] < bottom]
            if touching and (active is not None or marker != "supplement"):
                flag(flags, "text_across_heading", page_number, touching, heading=marker)
                for region in touching:
                    region["role"] = "unplaced_body_style"
            candidates = [region for region in candidates if region["baseline"] >= bottom]
            if marker == "supplement":
                for region in candidates:
                    region["role"] = "supplement"
                supplement_started = True
                break
            if anchor["bbox"][0] > 72:
                flag(flags, "section_heading_outside_left_margin", page_number, [anchor], heading=marker)
            counts[marker] += 1
            active = {
                "id": marker if counts[marker] == 1 else f"{marker}-{counts[marker]}",
                "heading": anchor["text"],
                "headingProvenance": provenance([(page_number, anchor)]),
                "fragments": [],
            }
            sections.append(active)
        if active is not None and not supplement_started:
            collect_band(page, candidates, active, style, flags)
    if tuple(section["id"] for section in sections) != CORE:
        flag(flags, "nonstandard_section_order", expected=list(CORE), found=[s["id"] for s in sections])
    if not supplement_started:
        flag(flags, "missing_supplement_boundary")
    return sections


def starts_lower(text):
    return text.lstrip("\"'‘“([{ ")[:1].islower()


def paragraph_groups(section, flags):
    groups = []
    previous_location = None
    for page, lane, regions in section.pop("fragments"):
        first = regions[0]["text"].strip()
        label = standalone_label(regions)
        is_list = list_start(regions[0])
        if groups and (page, lane) != previous_location:
            preceding = groups[-1]
            last_page, last_region = preceding["lines"][-1]
            ending = last_region["text"].strip()
            full_line = last_region["bbox"][2] >= (295 if previous_location[1] == 0 else 569)
            can_continue = not (is_list or label or preceding["label"] or is_terminal(ending))
            if can_continue and (starts_lower(first) or (full_line and not ending.endswith(":") and not is_indented(regions[0], lane))):
                preceding["lines"].extend((page, region) for region in regions)
                if not starts_lower(first):
                    flag(flags, "uncertain_column_or_page_join", last_page, [last_region], section=section["id"])
                previous_location = (page, lane)
                continue
            if starts_lower(first) and not is_indented(regions[0], lane) and not is_list:
                flag(flags, "possible_split_paragraph", page, [regions[0]], section=section["id"])
        groups.append({"label": label, "list": is_list, "lines": [(page, region) for region in regions]})
        previous_location = (page, lane)
    return groups


def paragraph_text(lines, flags, section):
    pieces = []
    previous = None
    for page, region in lines:
        text = region["text"].strip()
        if previous:
            previous_page, previous_region = previous
            ending = previous_region["text"].strip()
            ends_with_word_hyphen = len(ending) > 1 and ending[-2].isalnum() and ending[-1] in IN_WORD_HYPHENS
            if ends_with_word_hyphen and text[:1].isalpha():
                flag(flags, "line_end_hyphen", previous_page, [previous_region], section=section)
                if text.split()[0] in {"and", "or"}:
                    pieces.append(" ")
            else:
                pieces.append(" ")
        if any(character == "\ufffd" or category(character) == "Co" or name(character, "").startswith("CYRILLIC")
               for character in text):
            flag(flags, "uncertain_text_mapping", page, [region], section=section)
        pieces.append(text)
        previous = (page, region)
    return "".join(pieces)


def extract(raw, source):
    with pymupdf.open(stream=raw, filetype="pdf") as document:
        if not document.is_pdf:
            raise ValueError("The cache file could not be recognized as a PDF")
        if document.needs_pass:
            raise ValueError("The cached PDF requires a password")
        if not len(document):
            if b"%%EOF" not in raw[-2048:]:
                raise ValueError("The PDF has no readable pages and appears truncated (missing final EOF marker)")
            raise ValueError("The PDF has no readable pages")
        pages = [page_record(page) for page in document]
        repaired = document.is_repaired
    flags = []
    if repaired:
        flag(flags, "pdf_repaired_by_reader")
    if not source["pdfUrl"]:
        flag(flags, "missing_pdf_url")
    for page in pages:
        if abs(page["widthPt"] - 612) > 2 or abs(page["heightPt"] - 792) > 2 or page["rotation"]:
            flag(flags, "unexpected_page_geometry", page["page"])
    style = body_profile(pages)
    if style is None:
        flag(flags, "no_recognized_body_font")
    sections = layout_sections(pages, style, flags)
    for section in sections:
        groups = paragraph_groups(section, flags)
        section["paragraphs"] = [
            {
                "id": f"{section['id']}-{index}",
                "text": paragraph_text(group["lines"], flags, section["id"]),
                "isList": group["list"],
                "provenance": provenance(group["lines"]),
            }
            for index, group in enumerate(groups)
        ]
        if not section["paragraphs"]:
            flag(flags, "section_has_no_paragraphs", section=section["id"])
    return {
        "status": "needs_layout_review" if any(item["level"] == "review" for item in flags) else "ready_for_editorial_review",
        "coordinateSystem": "unrotated PDF points from the page's top left; bbox is x0,y0,x1,y1",
        "bodyFont": {"family": style[0], "sizePt": style[1]} if style else None,
        "flags": flags,
        "sections": sections,
        "pages": pages,
    }


def process(article, references, force):
    slug = article["slug"]
    relative = PDF_PATH / f"{slug}.pdf"
    source = {
        "slug": slug,
        "title": article["title"],
        "month": article["month"],
        "articleUrl": article["url"],
        "pdfUrl": references.get("pdfUrl"),
        "researchUrl": references.get("researchUrl"),
        "localPdf": relative.as_posix(),
    }
    try:
        raw = (ROOT / relative).read_bytes()
    except FileNotFoundError:
        return {"slug": slug, "status": "pdf_not_cached"}, False
    except OSError as error:
        return {"slug": slug, "status": "extraction_failed", "error": str(error)}, False
    source.update(sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw))
    path = OUTPUT / f"{slug}.json"
    previous = None
    if not force and path.exists():
        try:
            previous = read_json(path)
        except (OSError, ValueError):
            pass
    reused = (isinstance(previous, dict) and previous.get("extractor") == EXTRACTOR
              and previous.get("schemaVersion") == SCHEMA_VERSION and previous.get("source") == source
              and previous.get("status") in {"ready_for_editorial_review", "needs_layout_review"}
              and all(isinstance(previous.get(key), list) for key in ("sections", "pages", "flags")))
    if reused:
        result = previous
    else:
        try:
            result = {
                "schemaVersion": SCHEMA_VERSION,
                "extractor": EXTRACTOR,
                "source": source,
                **extract(raw, source),
            }
        except (ValueError, OSError, RuntimeError) as error:
            return {"slug": slug, "status": "extraction_failed", "error": str(error)}, False
        write_json(path, result)
    return {
        "slug": slug,
        "status": result["status"],
        "file": path.relative_to(ROOT).as_posix(),
        "sha256": source["sha256"],
        "pageCount": len(result["pages"]),
        "sectionCount": len(result["sections"]),
        "paragraphCount": sum(len(section["paragraphs"]) for section in result["sections"]),
        "flags": dict(Counter(item["code"] for item in result["flags"])),
    }, reused


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slugs", nargs="*", help="only refresh these local extracts")
    parser.add_argument("--force", action="store_true", help="redo matching previously extracted files")
    args = parser.parse_args()
    articles = read_json(CORPUS / "catalog.json")["articles"]
    sources = read_json(CORPUS / "sources.json")
    known = {article["slug"]: article for article in articles}
    if len(known) != len(articles) or not all(SLUG.fullmatch(slug) for slug in known):
        parser.error("Invalid or duplicate catalogue slug")
    if unknown := sorted(set(args.slugs) - known.keys()):
        parser.error(f"Unknown catalogue slugs: {', '.join(unknown)}")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    selected = [known[slug] for slug in dict.fromkeys(args.slugs)] if args.slugs else articles
    outcomes = []
    reused_count = 0
    for article in selected:
        outcome, reused = process(article, sources.get(article["slug"], {}), args.force)
        outcomes.append(outcome)
        reused_count += reused
        if args.slugs:
            print(outcome["slug"], outcome["status"], outcome.get("paragraphCount", 0), flush=True)
    counts = dict(Counter(outcome["status"] for outcome in outcomes))
    if not args.slugs:
        write_json(OUTPUT / "index.json", {
            "schemaVersion": SCHEMA_VERSION,
            "extractor": EXTRACTOR,
            "counts": counts,
            "articles": outcomes,
        })
    print(f"SJK PDF extracts: {json.dumps(counts, sort_keys=True)}, reused {reused_count} of {len(outcomes)}", flush=True)
    return 1 if counts.get("extraction_failed") else 0


if __name__ == "__main__":
    raise SystemExit(main())
