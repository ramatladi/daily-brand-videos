"""Draft an English script from a verified article using a local M2M100 model.

The optional CPU runtime uses ctranslate2 and sentencepiece. With no --model-dir,
huggingface_hub downloads a pinned MIT-licensed CTranslate2 conversion. Inference
runs locally without an API key. A generated draft requires editorial approval
before it may be used for a public upload.
"""

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .editorial import source_fingerprint
from .source import EDITION_NAMES, get_story, get_story_by_id


MODEL_REPO = "mydubber-org/m2m100-418M-ct2-int8"
MODEL_REVISION = "71ff251591f41fa743595db5577a144460d77296"
MODEL_SHA256 = "590e9c7e229e84de8affe7b15487660a286d3d76e44a4ca10e33099b198d9a76"
MODEL_FILES = ("config.json", "model.bin", "shared_vocabulary.json", "sentencepiece.bpe.model", "LICENSE")
LANGUAGE_CODES = {"ar": "ar", "da": "da", "de": "de", "fr": "fr", "he": "he", "iw": "he",
                  "is": "is", "lb": "lb", "nl": "nl", "no": "no", "nb": "no", "nn": "no", "zh": "zh",
                  "yue": "zh"}
NUMBERS = re.compile(r"[-−]?\d+(?:[.,٫٬\u00a0\u202f]\d+)*\s*[%٪]?")
DECIMAL_COMMA = {"da", "de", "fr", "is", "lb", "nb", "nl", "nn", "no"}
MAX_TOKENS = 512


def local_translation(model_directory):
    import ctranslate2
    import sentencepiece

    directory = Path(model_directory)
    if not all((directory / item).is_file() for item in MODEL_FILES):
        raise ValueError("The pinned M2M100 CTranslate2 model files are incomplete")
    with (directory / "model.bin").open("rb") as weights:
        if hashlib.file_digest(weights, "sha256").hexdigest() != MODEL_SHA256:
            raise ValueError("The local M2M100 weights do not match the pinned checksum")
    tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(directory / "sentencepiece.bpe.model"))
    translator = ctranslate2.Translator(str(directory), device="cpu", compute_type="int8", intra_threads=2)

    def translate(language, segments):
        inputs = [[f"__{language}__", *tokenizer.encode(segment, out_type=str), "</s>"] for segment in segments]
        if any(len(tokens) >= MAX_TOKENS for tokens in inputs):
            raise ValueError("A source segment is too long to translate without risking lost text")
        results = translator.translate_batch(inputs, target_prefix=[["__en__"] for _ in inputs], beam_size=4,
                                             max_input_length=MAX_TOKENS, max_decoding_length=MAX_TOKENS)
        outputs = []
        for result in results:
            tokens = result.hypotheses[0]
            if not tokens or tokens[0] != "__en__" or len(tokens) >= MAX_TOKENS:
                raise ValueError("Machine translation returned an incomplete segment")
            outputs.append(tokenizer.decode(tokens[1:]).strip())
        return outputs

    return translate


def numeric_facts(text, language):
    decimal_mark, grouping_mark = (",", ".") if language in DECIMAL_COMMA else (".", ",")
    facts = Counter()
    for raw in NUMBERS.findall(text):
        value = "".join(str(unicodedata.decimal(char)) if char.isdecimal() else char for char in raw.strip())
        value = value.replace("−", "-").replace("٪", "%")
        is_percent = value.endswith("%")
        number = value.rstrip("%").replace(grouping_mark, "").replace("٬", "")
        number = number.replace(decimal_mark, ".").replace("٫", ".").replace("\u00a0", "").replace("\u202f", "")
        try:
            facts[(Decimal(number), is_percent)] += 1
        except InvalidOperation:
            facts[(value, is_percent)] += 1
    return facts


def translated_draft(story, translator):
    primary_language = story.language.lower().split("-")[0]
    if primary_language == "en":
        raise ValueError("This edition article is already in English")
    language = LANGUAGE_CODES.get(primary_language)
    if not language:
        raise ValueError(f"No verified translation model for source language {story.language}")
    original = [story.title, story.synopsis, *story.paragraphs]
    result = translator(language, original)
    if len(result) != len(original) or any(not text.strip() for text in result):
        raise ValueError("Machine translation did not return all source text segments")
    issues = [index for index, (src, dst) in enumerate(zip(original, result))
              if numeric_facts(src, primary_language) != numeric_facts(dst, "en")]
    return {"article_id": story.id, "edition": story.country, "article_url": story.canonical,
            "source_language": story.language, "source_content_sha256": source_fingerprint(story),
            "title": result[0], "synopsis": result[1], "paragraphs": result[2:],
            "machine_translation": {"model": MODEL_REPO, "revision": MODEL_REVISION,
                                    "numeric_check_segments": issues},
            "review_status": "required"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition", choices=EDITION_NAMES)
    parser.add_argument("--article-id", help="Keep a draft tied to the exact current article")
    parser.add_argument("--model-dir", type=Path, help="Use an existing copy of the pinned model")
    args = parser.parse_args()
    story = get_story_by_id(args.edition, args.article_id) if args.article_id else get_story(args.edition)
    if not story:
        raise ValueError(f"No current illustrated article in {args.edition}")
    if story.language.lower().split("-")[0] == "en":
        raise ValueError("This edition article is already in English")
    directory = args.model_dir
    if directory is None:
        from huggingface_hub import snapshot_download

        directory = snapshot_download(repo_id=MODEL_REPO, revision=MODEL_REVISION,
                                      allow_patterns=MODEL_FILES, token=False)
    print(json.dumps(translated_draft(story, local_translation(directory)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
