"""Generate reviewable Simplified Chinese catalogue titles on this Mac."""

import json
from pathlib import Path
import re
import shutil
import sys
import zipfile


ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus"
WORK = CORPUS / "work/translation"
MODEL = WORK / "en-zh"
MODEL_FILES = (
    "metadata.json", "sentencepiece.model", "model/config.json", "model/model.bin",
    "model/shared_vocabulary.json",
)


def prepare_model():
    if all((MODEL / name).is_file() for name in MODEL_FILES):
        return
    with zipfile.ZipFile(WORK / "en-zh.argosmodel.part") as package:
        for name in MODEL_FILES:
            target = MODEL / name
            target.parent.mkdir(parents=True, exist_ok=True)
            pending = target.with_suffix(target.suffix + ".part")
            with package.open(f"translate-en_zh-1_9/{name}") as source, pending.open("wb") as stream:
                shutil.copyfileobj(source, stream)
            pending.replace(target)


class Translator:
    def __init__(self):
        sys.path.insert(0, str(WORK / "deps"))
        import ctranslate2
        import sentencepiece

        prepare_model()
        self.spm = sentencepiece.SentencePieceProcessor(model_file=str(MODEL / "sentencepiece.model"))
        self.model = ctranslate2.Translator(str(MODEL / "model"), device="cpu", inter_threads=2, intra_threads=2)

    def many(self, texts):
        sources = self.spm.encode(list(texts), out_type=str)
        results = self.model.translate_batch(sources, max_batch_size=24, beam_size=4, max_decoding_length=122)
        return [self.spm.decode(result.hypotheses[0]).strip() for result in results]


def readable(value):
    value = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", value)
    value = value.strip(' "“”')
    if value.endswith("?"):
        value = value[:-1].rstrip() + "？"
    return value


def main():
    articles = json.loads((CORPUS / "catalog.json").read_text(encoding="utf-8"))["articles"]
    translations = Translator().many(article["title"] for article in articles)
    output = {}
    for article, translation in zip(articles, translations, strict=True):
        title = readable(translation)
        if re.search(r"[\u3400-\u9fff]", title):
            output[article["slug"]] = title
    destination = CORPUS / "titles-zh-candidate.json"
    destination.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Local Chinese title drafts: {len(output)}/{len(articles)}")


if __name__ == "__main__":
    main()
