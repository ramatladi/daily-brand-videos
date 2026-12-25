"""Draft an English script from a verified article using a local M2M100 model.

The optional CPU runtime uses ctranslate2 and sentencepiece. With no --model-dir,
huggingface_hub downloads a pinned MIT-licensed CTranslate2 conversion. Inference
runs locally without an API key. A generated draft requires editorial approval
before it may be used for a public upload.
"""

import argparse
import hashlib
import itertools
import json
import re
import sys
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
SPACED_NUMBERS = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)+)(?!\d)")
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

    def alternatives(language, segment):
        """The model's other complete translations of one segment, best first."""
        tokens = [f"__{language}__", *tokenizer.encode(segment, out_type=str), "</s>"]
        result = translator.translate_batch([tokens], target_prefix=[["__en__"]], beam_size=8, num_hypotheses=8,
                                            max_input_length=MAX_TOKENS, max_decoding_length=MAX_TOKENS)[0]
        return [tokenizer.decode(found[1:]).strip() for found in result.hypotheses
                if found and found[0] == "__en__" and len(found) < MAX_TOKENS]

    translate.alternatives = alternatives
    return translate


LLM_MODELS = {"anthropic": "claude-haiku-5-5", "openai": "gpt-6-luna"}


def llm_translation():
    """Sello (15 Dec 2026): translate with the Anthropic API first and OpenAI if it fails (his standing provider
    order), instead of the small local model that garbled headlines. Keys come from the repository secrets
    ANTHROPIC_API_KEY / OPENAI_API_KEY; with neither set this returns None and the local model is used."""
    import json
    import os
    from urllib.request import Request, urlopen

    keys = {name: os.environ.get(var, "").strip() for name, var in
            (("anthropic", "ANTHROPIC_API_KEY"), ("openai", "OPENAI_API_KEY"))}
    keys = {name: key for name, key in keys.items() if len(key) >= 20}
    if not keys:
        return None
    instruction = ("Translate each news text in the JSON array from {lang} into natural, accurate British English "
                   "for a news broadcast. Keep every name, number, date, amount and unit exactly. Do not add, drop or "
                   "explain anything. Answer with only a JSON array of strings, the same length and order.")

    def ask(provider, key, prompt):
        if provider == "anthropic":
            request = Request("https://api.anthropic.com/v1/messages", headers={
                "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                data=json.dumps({"model": LLM_MODELS[provider], "max_tokens": 8000,
                                 "messages": [{"role": "user", "content": prompt}]}).encode())
            with urlopen(request, timeout=120) as response:
                return "".join(part.get("text", "") for part in json.load(response)["content"])
        request = Request("https://api.openai.com/v1/chat/completions", headers={
            "authorization": f"Bearer {key}", "content-type": "application/json"},
            data=json.dumps({"model": LLM_MODELS[provider],
                             "messages": [{"role": "user", "content": prompt}]}).encode())
        with urlopen(request, timeout=120) as response:
            return json.load(response)["choices"][0]["message"]["content"]

    def translate(language, segments):
        prompt = instruction.format(lang=language) + "\n\n" + json.dumps(segments, ensure_ascii=False)
        last = None
        for provider, key in keys.items():
            try:
                text = ask(provider, key, prompt).strip()
                text = text[text.index("["): text.rindex("]") + 1]
                out = json.loads(text)
                if isinstance(out, list) and len(out) == len(segments) and all(isinstance(x, str) and x.strip() for x in out):
                    print(f"V3_TRANSLATED by {provider}")
                    return [x.strip() for x in out]
                last = ValueError(f"{provider} returned the wrong number of segments")
            except Exception as error:   # next provider
                last = error
        raise ValueError(f"No provider could translate the story: {last}")

    def second_reading(language, originals, english):
        """Faults a separate reading finds when it compares the English with the original; [] when it finds none.
        The other provider reads when both are set, so a translator does not mark its own work."""
        prompt = (f"You check a news translation from {language} into English before broadcast. For each pair, look for a changed or missing fact: "
                  "who did what to whom, names, places, dates, amounts, currencies, units, negation, guilt or accusation, and words that make no "
                  "sense in the story. Ignore style. Answer with only a JSON array of short strings, one per fault, or [] if every pair is "
                  "right.\n\n" + json.dumps([{"original": a, "english": b} for a, b in zip(originals, english)], ensure_ascii=False))
        last = None
        for provider, key in reversed(list(keys.items())):
            try:
                text = ask(provider, key, prompt).strip()
                out = json.loads(text[text.index("["): text.rindex("]") + 1])
                if isinstance(out, list) and all(isinstance(x, str) for x in out):
                    return [f"second reading: {x.strip()}" for x in out if x.strip()]
                last = ValueError(f"{provider} did not answer with a list")
            except Exception as error:   # next provider
                last = error
        raise ValueError(f"no provider could check it: {last}")

    translate.second_reading = second_reading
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


def english_numbers(source, translated, language):
    """Rewrite a number the model copied in the source's own style ("1.500", "2,5", "1 500") the English way ("1,500", "2.5").
    Only numbers written exactly as in the source are touched, so a wrong number stays wrong and is still refused."""
    if language not in DECIMAL_COMMA:
        return translated
    for raw in sorted({raw.strip() for raw in SPACED_NUMBERS.findall(source)}, key=len, reverse=True):
        digits = re.sub(r"[ \u00a0\u202f]", "", raw)
        whole, _, decimals = digits.partition(",")
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", whole):
            whole = whole.replace(".", "")
        if not whole.isascii() or not whole.isdigit() or (decimals and not decimals.isdigit()):
            continue   # a date, a time or a list, not one plain number
        grouped = whole != digits.partition(",")[0] or bool(re.search(r"\s", raw))
        english = (f"{int(whole):,}" if grouped else whole) + (f".{decimals}" if decimals else "")
        pattern = r"[ \u00a0\u202f]".join(map(re.escape, re.split(r"[ \u00a0\u202f]", raw)))
        translated = re.sub(rf"(?<![\d.,]){pattern}(?![.,]?\d)", english, translated)
    return translated


def same_numbers(source, translated, language):
    if language in DECIMAL_COMMA:   # "1 500" with plain spaces is one number, 1500
        source = SPACED_NUMBERS.sub(lambda found: found[0].replace(" ", "\u00a0"), source)
    return numeric_facts(source, language) == numeric_facts(translated, "en")


def checked_translation(source, translated, language, alternatives):
    """The translation, or the model's next-best one whose numbers all match the source. The check itself never changes:
    with no matching wording the segment is returned as it was and is refused as before (Monaco, 23 Dec 2026)."""
    for text in itertools.chain([translated], alternatives()):
        for candidate in (english_numbers(source, text, language), text):
            if candidate.strip() and same_numbers(source, candidate, language):
                return candidate
    return translated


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
    more = getattr(translator, "alternatives", None)
    result = [checked_translation(src, dst, primary_language, lambda src=src: more(language, src) if more else ())
              for src, dst in zip(original, result)]
    issues = [index for index, (src, dst) in enumerate(zip(original, result))
              if not same_numbers(src, dst, primary_language)]
    for index in issues[:3]:
        print(f"V3_NUMBERS_DIFFER {story.id} segment {index}: {original[index][:160]!r} -> {result[index][:160]!r}", file=sys.stderr)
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
