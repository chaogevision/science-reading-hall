"""Store one generated cover and two scene images in a staged notebook."""

import argparse
from pathlib import Path
import re

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "corpus/work"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    parser.add_argument("cover", type=Path)
    parser.add_argument("scene_1", type=Path)
    parser.add_argument("scene_2", type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9-]+", args.slug):
        parser.error("Expected a verified article slug")
    images = [args.cover, args.scene_1, args.scene_2]
    output_paths = ["ui/hero_cover.png", "scenes/scene_1.jpg", "scenes/scene_2.jpg"]
    base = WORK / "lessons" / args.slug / "assets"
    preview = Image.new("RGB", (960, 610), "#f0eee2")
    for step, (source, relative) in enumerate(zip(images, output_paths, strict=True)):
        target = base / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(source) as original:
            converted = original.convert("RGB")
            converted.thumbnail((1360, 1020))
            converted.save(target, quality=89, optimize=True)
            converted.thumbnail((470, 268))
            placement = (5, 5) if step == 0 else (5 + (step - 1) * 475, 335)
            preview.paste(converted, placement)
    overview = WORK / f"{args.slug}-illustrations.jpg"
    preview.save(overview, quality=88, optimize=True)
    print(overview)


if __name__ == "__main__":
    main()
