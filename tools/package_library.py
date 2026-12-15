"""Create a portable ZIP from the locally verified website."""

import argparse
from pathlib import Path
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile
import shared_audio


ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, default=SITE)
    parser.add_argument("--output", type=Path, default=ROOT / "科学点读馆_离线网页.zip")
    args = parser.parse_args()
    site = args.site.resolve()
    output = args.output.resolve()
    if not (site / "index.html").is_file() or not output.parent.is_dir():
        raise ValueError("Site entry or output directory is missing")
    if output.is_relative_to(site):
        raise ValueError("Output ZIP must be outside the site")
    if (site / shared_audio.SHARED_DIR).is_dir():
        for lesson in (site / "lessons").iterdir():
            if lesson.is_dir():
                shared_audio.site_audio_digest(site, lesson)
    with tempfile.NamedTemporaryFile(prefix="library-", suffix=".zip", dir=output.parent, delete=False) as file:
        pending = Path(file.name)
    try:
        with ZipFile(pending, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
            for file in sorted(site.rglob("*")):
                rel = file.relative_to(site)
                if any(part.startswith(".") for part in rel.parts):
                    continue
                if file.is_symlink():
                    raise ValueError(f"The portable site cannot include a symlink: {rel}")
                if file.is_file():
                    archive.write(file, (Path("科学点读馆") / rel).as_posix())
            guide = (
                "解压完整压缩包，然后在电脑浏览器里打开这个文件夹中的 index.html。\n"
                "勾选「只看可点读」可浏览已完成的课程。保留同目录的图片和音频文件。\n"
                "课程内容可离线浏览；点击「查看原文」或「下载 PDF」会连接 Science Journal for Kids and Teens 官网，需要网络。\n"
                "PDF 可能直接下载，也可能先在浏览器里打开预览。\n"
            )
            archive.writestr("科学点读馆/打开说明.txt", guide)
        with ZipFile(pending) as archive:
            if "科学点读馆/index.html" not in archive.namelist() or archive.testzip() is not None:
                raise ValueError("Portable ZIP did not pass the archive check")
        pending.replace(output)
    finally:
        pending.unlink(missing_ok=True)
    print(f"{output} ({output.stat().st_size / 1024**2:.1f} MiB)")


if __name__ == "__main__":
    main()
