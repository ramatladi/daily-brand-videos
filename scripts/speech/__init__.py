"""Natural pronunciation for every channel's narrator (Sello, 1 Jan 2027: words, acronyms, abbreviations, years, numbers and
non-English words "as they are actually pronounced in real life").

    from speech import Kokoro          # instead of: from kokoro_onnx import Kokoro

Same class, same calls. `create(text, ...)` first writes numbers, money, dates and abbreviations out as people say them
(write_out.py), then finds each word's sounds: 1. words.txt, the reviewed list of names, foreign words and acronyms;
2. the pronouncing dictionary this voice was trained with (misaki, Apache 2.0, LICENSE-misaki.txt); 3. the sound rules of the
word's own language; 4. espeak. Only the sound changes: captions, titles and descriptions keep the written text.

To hear what a line becomes:  python3 -m speech "In 2026 the WHO paid R2.5bn"
To fix a word: add one line to words.txt (its header explains the symbols) and run  python3 -m unittest speech.test_speech
This folder is the same in `videosyndication` and `daily-brand-videos/scripts`: change it here, then copy it there.
"""
import functools
import gzip
import json
import os
import re
import sys
import unicodedata

from .write_out import write_out

HERE = os.path.dirname(os.path.abspath(__file__))
VOWELS = frozenset('AIOQWYaiuæɑɒɔəɛɜɪʊʌᵻɐ')
FLAP = frozenset('AIOWYiuæɑəɛɪɹʊʌ')
PLAIN_LETTERS = str.maketrans({'ø': 'o', 'Ø': 'O', 'ł': 'l', 'Ł': 'L', 'đ': 'd', 'Đ': 'D', 'ı': 'i', 'æ': 'ae', 'Æ': 'Ae', 'œ': 'oe', 'Œ': 'Oe', 'ß': 'ss', 'ð': 'd', 'Ð': 'D', 'þ': 'th', 'Þ': 'Th', 'ʻ': ''})
OPEN, CLOSE = '\ue000', '\ue001'      # round a pronunciation already found
# capitals that are emphasis or a name of one syllable, not letters to spell
SHOUTED = set(('a an the and or not no yes new now free all best live more most only never ever must stop go how why what when where this that these those you your my our we he she '
               'is are was be to in on at of for from with by but if so do does did can will just very top big hot win won day man men car jet sun sea war oil gas tax law act art ice air fire '
               'news sale deal plan next last first one two ten old bad good key red black white blue green gold star sky fox dell sony nike visa zara lego uber ford opel fiat seat mini gap shell total ikea '
               'max pro plus ultra air open part full test').split())
LETTERS_ONLY = {'IT', 'US', 'AI', 'UK', 'EU', 'UN', 'WHO', 'PM', 'AM', 'TV', 'PC', 'ID', 'VIP', 'CEO', 'GP', 'MP', 'HR', 'PR', 'ER', 'ICU', 'AD', 'BC', 'IV', 'II', 'OK', 'AP', 'LA', 'DC', 'SA', 'NO2', 'HIV', 'DIY', 'FAQ', 'ETA',
                'IDF', 'UAE', 'SAPS', 'IAM', 'APA', 'ABC', 'IBM', 'ACT', 'MAC', 'AFL', 'IRS', 'ICC', 'ICJ', 'IPO', 'ITV', 'USA', 'URL', 'USB', 'AHA', 'BHA', 'PHA', 'EIA', 'IEA', 'IOC', 'ASAP', 'AUS', 'OCD', 'ADHD', 'MIT', 'EV', 'EVS', 'ESA', 'HSE', 'HSC'}


def bare(word):
    """Lower case, without accents: how words.txt is matched."""
    word = unicodedata.normalize('NFKD', word.translate(PLAIN_LETTERS))
    return ''.join(c for c in word if not unicodedata.combining(c)).replace('’', "'").lower()


@functools.lru_cache(None)
def names():
    """(exact, loose, pattern) from words.txt."""
    exact, loose = {}, {}
    with open(os.path.join(HERE, 'words.txt'), encoding='utf-8') as f:
        rows = f.readlines()
    for line in rows:
        if line.strip() and line[0] != '#':
            word, sound = line.rstrip('\n').split('\t')
            if word[0] == '=': exact[word[1:]] = sound
            else: loose[bare(word)] = sound
    keys = sorted({bare(k) for k in exact} | set(loose), key=len, reverse=True)
    return exact, loose, re.compile(r'(?<![\w' + OPEN + r'])(' + '|'.join(map(re.escape, keys)) + r")(?![\w])(?!\.\w)")


@functools.lru_cache(None)
def dictionary(british):
    with gzip.open(os.path.join(HERE, 'gb.json.gz' if british else 'us.json.gz'), 'rt', encoding='utf-8') as f:
        found = json.load(f)
    grown = {}
    for word, sound in found.items():
        if len(word) > 1:
            if word == word.lower(): grown[word.capitalize()] = sound
            elif word == word.capitalize(): grown[word.lower()] = sound
    return {**grown, **found}


def to_british(sound):
    """words.txt is written in American sounds."""
    sound = sound.replace('O', 'Q').replace('ɾ', 't').replace('ᵻ', 'ɪ')
    sound = re.sub(r'ɜɹ', 'ɜː', sound)
    sound = re.sub(r'([ɑɔ])ɹ(?![AIQWYaiuæɑɒɔəɛɜɪʊʌˈˌ])', r'\1ː', sound)
    sound = re.sub(r'(ə)ɹ(?![AIQWYaiuæɑɒɔəɛɜɪʊʌˈˌ])', r'\1', sound)
    return re.sub(r'([ˈˌ])([iuɑɔ])(?!ː)', r'\1\2ː', sound)


# --- words nobody listed ------------------------------------------------------------------------------------------------
ESPEAK = {'a^ɪ': 'I', 'a^ʊ': 'W', 'd^ʒ': 'ʤ', 'e^ɪ': 'A', 't^ʃ': 'ʧ', 'ɔ^ɪ': 'Y', 'o^ʊ': 'O', 'ə^ʊ': 'Q', 'ə^l': 'ᵊl', 'ɔ^ø': 'Y', 'ɔ^y': 'Y', 'ʔˌn̩': 'tᵊn', 'ʔn̩': 'tᵊn', 'ʔ': 't',
          'ɚ': 'əɹ', 'ɐ': 'ə', 'ɬ': 'l', 'n̩': 'ᵊn', 'l̩': 'ᵊl', 'm̩': 'əm', 'ʲ': '', '^': ''}
# the nearest English sound for a sound English does not have, as newsreaders do
FOREIGN = {'ɑ̃': 'ɑn', 'ɛ̃': 'æn', 'ɔ̃': 'ɔn', 'œ̃': 'ʌn', 'ɐ̃': 'ʌn', 'ĩ': 'in', 'ũ': 'un', 'õ': 'On', 'ẽ': 'An', 'ɔʏ': 'Y', 'ʏ': 'ʊ', 'yː': 'u', 'y': 'u', 'øː': 'ɜɹ', 'ø': 'ɜɹ', 'œ': 'ɜɹ', 'ʁ': 'ɹ', 'ʀ': 'ɹ', 'r': 'ɹ', 'ɾ': 'ɹ',
           'x': 'h', 'χ': 'h', 'ç': 'ʃ', 'ħ': 'h', 'ɣ': 'ɡ', 'β': 'b', 'ʋ': 'v', 'ɲ': 'nj', 'ʎ': 'lj', 'ʝ': 'j', 'ɕ': 'ʃ', 'ʑ': 'ʒ', 'ʂ': 'ʃ', 'ʐ': 'ʒ', 'ʈ': 't', 'ɖ': 'd', 'ɳ': 'n', 'ɫ': 'l', 'ɭ': 'l', 'ɨ': 'ɪ', 'ɯ': 'u', 'ɤ': 'ʌ',
           'aː': 'ɑ', 'a': 'ɑ', 'ɒ': 'ɔ', 'eː': 'A', 'oː': 'O', 'ɐ': 'ə', 'ɵ': 'ʊ', 'ʉ': 'u', 'ɘ': 'ə', 'ɱ': 'm', 'ʦ': 'ts', 'ʣ': 'dz', 'ʰ': '', 'ʷ': 'w', 'ː': '', 'ʲ': '', '̃': '', '̩': '', '̯': '', 'ʔ': '', '̪': '', '̥': '', '.': '', '-': ''}
SCRIPTS = (('pl', 'łżźśćńąę'), ('tr', 'ğşıİ'), ('hu', 'őű'), ('ro', 'ășțţ'), ('cs', 'ěřůťď'), ('hr', 'čšžđ'), ('vi', 'ơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ'), ('pt-br', 'ãõ'), ('es', 'ñ'), ('is', 'ðþ'),
           ('nb', 'øå'), ('de', 'äöüß'), ('fr-fr', 'èêçàùœîôûëï'), ('fr-fr', 'é'), ('es', 'áíóú'))
LANGUAGE = {'DE': 'de', 'AT': 'de', 'CH': 'de', 'FR': 'fr-fr', 'MC': 'fr-fr', 'LU': 'de', 'NL': 'nl', 'BE': 'nl', 'DK': 'da', 'NO': 'nb', 'SE': 'sv', 'IS': 'is', 'ES': 'es', 'MX': 'es-419', 'PT': 'pt', 'BR': 'pt-br', 'IT': 'it', 'PL': 'pl', 'TR': 'tr'}
CLUSTER = re.compile(r"^[mn][bcdfghjklpstvwxyz]|^(?:tsh|tl|kg|hl|dl|ph[aeiou]|th[aeou]\w*(?:elo|ile|ani|eka|ulu)$)", re.I)
BANTU = re.compile(r"^(?:(?:ntsh|ngqu|ngq|ngc|tshw|tsh|mph|nkh|mkh|nhl|ndl|tlh|kgw|kgo|khw|ndw|ngw|nkw|mthw|mth|thw|phw|hlw|dlw|nzw|ndw|nts|mbh|ntl|hl|dl|tl|kg|kh|ph|th|sh|ch|tj|ts|bh|gq|ny|ng|nk|nd|nt|nz|nj|mb|mp|mf|mv|mk|ml|mn|ms|mz|mt|md|mg|mh|mj|nw|nq|nc|nx|ns|ngx|kw|gw|lw|sw|tw|zw|[bcdfghjklmnpqrstvwxyz])?[aeiou])+$", re.I)
BANTU_SOUND = {'ntsh': 'nʧ', 'tshw': 'tsw', 'tsh': 'ʧ', 'mph': 'mp', 'nkh': 'ŋk', 'mkh': 'mk', 'nhl': 'nʃl', 'ndl': 'ndl', 'tlh': 'tl', 'kg': 'k', 'kh': 'k', 'ph': 'p', 'th': 't', 'mth': 'mt', 'mthw': 'mtw', 'thw': 'tw', 'phw': 'pw', 'khw': 'kw', 'hlw': 'ʃlw', 'sh': 'ʃ', 'ch': 'ʧ', 'tj': 'ʧ', 'bh': 'b', 'hl': 'ʃl', 'gq': 'k', 'ngq': 'ŋɡ',
               'ngc': 'ŋɡ', 'nc': 'ŋk', 'nq': 'ŋk', 'nx': 'ŋk', 'ny': 'nj', 'ng': 'ŋɡ', 'nk': 'ŋk', 'nj': 'nʤ', 'c': 'k', 'q': 'k', 'x': 'k', 'r': 'ɹ', 'j': 'ʤ', 'g': 'ɡ', 'y': 'j', 'a': 'ɑ', 'e': 'ɛ', 'i': 'i', 'o': 'O', 'u': 'u'}


def bantu(word):
    """Zulu, Xhosa, Sotho and related names: every vowel is said, the last but one is long, and Mk-, Nk-, Mb- begin with a hum."""
    word, parts = bare(word), []
    while word:
        size = next(n for n in (4, 3, 2, 1) if word[:n] in BANTU_SOUND or n == 1)
        parts.append(BANTU_SOUND.get(word[:size], word[:size])); word = word[size:]
    spots = [i for i, p in enumerate(parts) if p in ('ɑ', 'ɛ', 'i', 'O', 'u')]
    if parts[spots[-1]] == 'ɛ': parts[spots[-1]] = 'A'
    if parts[spots[-1]] == 'ɑ' and len(spots) > 2: parts[spots[-1]] = 'ə'
    stress = spots[-2] if len(spots) > 1 else spots[0]
    parts[stress] = 'ˈ' + parts[stress]
    if len(spots) > 3: parts[spots[-4]] = 'ˌ' + parts[spots[-4]]
    sound = ''.join(parts)
    return 'ə' + sound if re.match(r'[mnŋ][^ɑɛiOuAəˈˌj]', sound) else sound


def espeak(text, language):
    import phonemizer
    from kokoro_onnx.tokenizer import Tokenizer
    global _ready
    if not _ready:
        Tokenizer(); _ready = True                     # points phonemizer at the espeak that ships with kokoro_onnx
    sound = phonemizer.phonemize(text, language, with_stress=True, tie='^', preserve_punctuation=False).strip()
    return re.sub(r'\([a-z-]+\)', '', sound)           # espeak marks a change of language


_ready = False


def english(word, british):
    sound = espeak(word, 'en-gb' if british else 'en-us')
    for a, b in ESPEAK.items():
        sound = sound.replace(a, b)
    if british:
        return sound.replace('O', 'Q').replace('r', 'ɹ').replace('x', 'k').replace('e', 'ɛ')
    sound = sound.replace('ɜːɹ', 'ɜɹ').replace('ɜː', 'ɜɹ').replace('ɪə', 'iə').replace('ː', '').replace('o', 'ɔ').replace('e', 'A')
    return sound.replace('r', 'ɹ').replace('x', 'k').replace('ç', 'k').replace('̃', '').replace('a', 'æ').replace('ɹɹ', 'ɹ')


def foreign(word, language, british):
    try:
        sound = espeak(word, language)
    except RuntimeError:                               # this espeak has no such language
        return english(bare(word), british)
    for a in ('a^ɪ', 'a^ʊ', 'd^ʒ', 'e^ɪ', 't^ʃ', 'ɔ^ɪ', 'o^ʊ', 'ɔ^ø', 'ɔ^y', 'ɔ^ʏ'):
        sound = sound.replace(a, ESPEAK.get(a, 'Y'))
    sound = sound.replace('^', '').replace('aɪ', 'I').replace('aʊ', 'W').replace('ɛɪ', 'I')
    for a in sorted(FOREIGN, key=len, reverse=True):
        sound = sound.replace(a, FOREIGN[a])
    sound = re.sub(r'[ˈˌ]*$', '', re.sub(r'\s+', '', sound)).replace('tʃ', 'ʧ').replace('dʒ', 'ʤ')
    sound = re.sub(r'(?<!ɹ)ɜ(?!ɹ)', 'əɹ', re.sub(r'ʊə(?=[^ɹ]|$)', 'ʊɹ', sound)).replace('ɹɹ', 'ɹ')
    if language == 'fr-fr' and 'ˈ' not in sound:
        last = max((i for i, c in enumerate(sound) if c in VOWELS or c == 'e' or c == 'o'), default=None)
        if last is not None: sound = sound[:last] + 'ˈ' + sound[last:]
    sound = re.sub(r'e(?=$)', 'A', sound).replace('e', 'ɛ').replace('o', 'O').replace('g', 'ɡ')
    return to_british(sound) if british else sound


def language_of(word, home):
    low = word.lower()
    for language, letters in SCRIPTS:
        if any(c in low for c in letters):
            return LANGUAGE.get(home) if language in ('de', 'fr-fr', 'es') and LANGUAGE.get(home) in ('de', 'sv', 'nb', 'da', 'nl', 'fr-fr', 'pt', 'pt-br', 'it', 'es') and not low.count('ñ') else language
    return None


# --- one word in its sentence ---------------------------------------------------------------------------------------------
AS_VERB = set("to will would can could should may might must shall did do does don't doesn't didn't won't can't cannot couldn't wouldn't shouldn't i you we they who let's please not never".split())
AS_NOUN = set("a an the this that these those his her its their our my your of in for with on at by from per each every another no any some new old big latest first last next official world national public".split())


def part(word, before, after, past):
    """A guess at how a word with two pronunciations is used: VERB, NOUN, VBD (past) or None."""
    w, b, a = word.lower(), before.lower(), after.lower()
    if w == 'read':
        return 'VBD' if past or b in ('have', 'has', 'had', 'was', 'were', 'been', 'is', 'are', 'he', 'she', 'it', 'be', "i've", "you've") else None
    if w == 'used':
        return 'VBD' if a == 'to' and b not in ('is', 'are', 'was', 'were', 'be', 'been', 'being', 'get', 'gets', 'got', 'getting') else None
    if w == 'live':
        if b in AS_VERB or a in ('in', 'near', 'alone', 'longer', 'there', 'here', 'together', 'with') and b not in ('is', 'are', 'was', 'be', 'streamed', 'broadcast', 'go', 'goes', 'watch', 'shown', 'the', 'a'): return 'VERB'
        return None
    if w in ('content', 'contents'):
        return None if b in ('is', 'are', 'was', 'were', 'be', 'feel', 'feels', 'felt', 'not', 'perfectly') else 'NOUN'
    if w == 'close' and (b == '' and a in ('the', 'your', 'it', 'all', 'a', 'any')): return 'VERB'
    if b in AS_VERB: return 'VERB'
    if b in AS_NOUN: return 'NOUN'
    return None


def spell(letters, british):
    """U, S -> you ess, with the weight on the last letter."""
    book = dictionary(british)
    sounds = [book[c].replace('ˈ', '').replace('ˌ', '') for c in letters.upper() if c.isalpha() and c.isascii()]
    sounds = [re.sub(r'([AIOQWYaiuæɑɒɔəɛɜɪʊʌ])', r'ˌ\1' if 0 < i < len(sounds) - 1 and len(sounds) < 4 else r'ˈ\1' if i == len(sounds) - 1 else r'ˌ\1' if i == 0 else r'\1', s, count=1) for i, s in enumerate(sounds)]
    return ''.join(sounds)


def ending(sound, kind, british):
    last = sound[-1:]
    if kind == 's':
        return sound + ('s' if last in 'ptkfθ' else ('ɪz' if british else 'ᵻz') if last in 'szʃʒʧʤ' else 'z')
    if kind == 'ed':
        if last == 't' and not british and sound[-2:-1] in FLAP: return sound[:-1] + 'ɾᵻd'
        return sound + ('t' if last in 'pkfθʃsʧ' else ('ɪd' if british else 'ᵻd') if last in 'td' else 'd')
    if last == 't' and not british and sound[-2:-1] in FLAP: return sound[:-1] + 'ɾɪŋ'
    return sound + 'ɪŋ'


BRITISH = (('metre', 'meter'), ('litre', 'liter'), ('centre', 'center'), ('theatre', 'theater'), ('isation', 'ization'), ('ise', 'ize'), ('ising', 'izing'), ('yse', 'yze'), ('our', 'or'), ('ogue', 'og'), ('elling', 'eling'), ('elled', 'eled'), ('defence', 'defense'))


def look(word, tag, british, last):
    book = dictionary(british)
    found = book.get(word) or book.get(word.lower())
    if isinstance(found, dict):
        found = (found.get('None') if last else None) or found.get(tag) or (found.get('VBN') if tag == 'VBD' else None) or found['DEFAULT']
    return found


def known(word, tag, british, last):
    """A dictionary word or a regular form of one."""
    if sound := look(word, tag, british, last): return sound
    low = word.lower()
    for written, usual in BRITISH:                                                                     # colour, metres, organise
        if written in low and (sound := look(low.replace(written, usual), tag, british, last) or known(low.replace(written, usual), tag, british, last)): return sound
    for cut, add, kind in ((2, '', "'s"), (1, '', 's'), (2, '', 'es'), (3, 'y', 'ies'), (1, '', 'd'), (2, '', 'ed'), (3, 'y', 'ied'), (3, '', 'ing'), (3, 'e', 'ing'), (4, '', 'ing')):
        end = {(1, 's'): 's', (1, 'd'): 'ed'}.get((cut, kind), kind)
        if not low.endswith(end) or low.endswith('ss') or len(low) - cut < (1 if kind == "'s" else 2 if kind == 'ies' else 3): continue
        if (cut, kind) == (4, 'ing') and low[-4:-3] != low[-5:-4]: continue
        if sound := look(word[:-cut] + add, tag, british, False):
            return ending(sound, {"'s": 's', 's': 's', 'es': 's', 'ies': 's', 'd': 'ed', 'ed': 'ed', 'ied': 'ed', 'ing': 'ing'}[kind], british)
    return None


def joined(word, british):
    """smartwatch -> smart + watch: a compound the dictionary does not have."""
    if len(word) < 7 or not word.isascii(): return None
    for i in sorted(range(3, len(word) - 2), key=lambda i: abs(i - len(word) / 2)):
        a, b = look(word[:i], None, british, False), look(word[i:], None, british, False)
        if a and b and min(i, len(word) - i) > 3:
            return a + b.replace('ˈ', 'ˌ')
    return None


def unlisted(word, british, home, capital):
    if word.lower().endswith("'s") and len(word) > 3:
        base = word[:-2]
        return ending(known(base, None, british, False) or unlisted(base, british, home, capital), 's', british)
    language = language_of(word, home)
    if language: return foreign(word, language, british)
    if capital and CLUSTER.match(word) and BANTU.match(word) or home == 'ZA' and capital and BANTU.match(word) and len(word) > 4:
        return to_british(bantu(word)) if british else bantu(word)
    if sound := joined(word, british): return sound
    if capital and home in LANGUAGE and len(word) > 3: return foreign(word, LANGUAGE[home], british)
    return english(word, british)


WORD = re.compile(OPEN + '[^' + CLOSE + ']*' + CLOSE + r"(?:'s)?|(?:[^\W\d_]\.){2,}(?:'?s\b)?|[^\W\d_]+(?:'[^\W\d_]+)*'?|[;:,.!?—…\"“”()]")


def sounds(text, british=False, home=None):
    """The line in the voice's own sound symbols."""
    exact, loose, pattern = names()
    text = re.sub(r'["“”«»„]', '', write_out(text))
    words = re.findall(r"[^\W\d_]{2,}", text)
    shouted = sum(w.isupper() and w not in LETTERS_ONLY and bool(look(w.lower(), None, british, False)) for w in words)
    shouting = shouted > 2 and shouted > 0.5 * len(words)                                          # A HEADLINE IN CAPITALS
    low = ''.join(bare(c) if len(bare(c)) == 1 else c for c in text)                               # same length as text
    out, at = [], 0
    for m in pattern.finditer(low):
        written = text[m.start():m.end()]
        sound = exact.get(written) or (loose.get(m[0]) if not any(bare(k) == m[0] for k in exact) or m[0] in loose else None)
        if not sound: continue
        if m[0].upper() in ACRONYM_TWINS and not written.isupper(): continue                       # "swat a fly", "the stem of a plant"
        out += [text[at:m.start()], OPEN, to_british(sound) if british else sound, CLOSE]; at = m.end()
    text = re.sub(r'(?<=[^\W\d_])[-–](?=[^\W\d_' + OPEN + '])|(?<=' + CLOSE + r')[-–](?=\w)', ' ', ''.join([*out, text[at:]]))
    past = bool(re.search(r'\b(?:yesterday|ago|last (?:week|month|year|night))\b', text, re.I))
    tokens, said, after = WORD.findall(text), [], ''
    for i in range(len(tokens) - 1, -1, -1):
        token = tokens[i]
        if not (token[0].isalpha() or token[0] == OPEN):
            said.append(token); after = ''
            continue
        before = tokens[i - 1] if i and tokens[i - 1][0].isalpha() else ''
        following = tokens[i + 1] if i + 1 < len(tokens) and tokens[i + 1][0].isalpha() else ''
        sound = one(token, before, following, after, past, shouting, british, home)
        said.append(sound); after = sound
    line = ''.join(s if s in ';:,.!?—…”)' else ' ' + s for s in reversed(said)).replace('( ', '(').replace('“ ', '“').strip()
    line = re.sub(r'([,;:—.])\s*([.!?])', r'\2', line)
    return line + '.' if tokens and re.fullmatch(r'(?:[^\W\d_]\.){2,}', tokens[-1]) else line


ACRONYM_TWINS = {'SWAT', 'STEM', 'PIN', 'RAM', 'SIM', 'ZIP', 'COP', 'AIDS', 'SOAR', 'DOGE', 'PASS', 'SETA', 'SITA', 'CAF', 'GAP', 'SCUBA', 'MITRE', 'GUI', 'FIDO', 'LAN', 'ROM', 'RADAR', 'LIDAR', 'MERS', 'SEPA', 'NEBULA'} - {'NEBULA', 'RADAR', 'LIDAR', 'SCUBA'}


def one(token, before, following, after, past, shouting, british, home):
    if token[0] == OPEN:
        sound, tail = token[1:].split(CLOSE)
        return ending(sound, 's', british) if tail else sound
    if re.match(r'(?:[^\W\d_]\.){2,}', token):                                                      # U.S., A.M.
        letters = re.sub(r"'?s$", '', token)
        sound = spell(letters, british)
        return ending(sound, 's', british) if letters != token else sound
    word = token.rstrip("'") or token
    low, vowel = word.lower(), re.sub('[ˈˌ]', '', after)[:1] in VOWELS if after else None
    if low == 'the': return 'ði' if vowel else 'ðə'
    if word == 'a' or word == 'A' and following and (shouting or not before): return 'ɐ'
    if low == 'an': return 'ɐn'
    if low == 'to': return {None: 'tˌuː' if british else 'tu', False: 'tə', True: 'tʊ'}[vowel]
    if word == 'am': return 'ɐm' if after else 'æm'
    if len(word) == 1 and word.isascii(): return dictionary(british).get(word.upper())
    capitals = re.match(r"([A-Z]{2,})('?s)?$", word)
    if capitals and not shouting:
        letters = capitals[1]
        if letters in LETTERS_ONLY or not (letters.lower() in SHOUTED and not capitals[2]):
            spoken_word = letters not in LETTERS_ONLY and len(letters) > 5 and re.search('[AEIOUY]', letters) and not re.search('[^AEIOUY]{4}|^[^AEIOUY]{3}', letters)
            sound = (known(letters.lower(), None, british, False) or english(letters.lower(), british)) if spoken_word else spell(letters, british)
            return ending(sound, 's', british) if capitals[2] else sound
    elif shouting and capitals and (capitals[1] == 'US' and before == 'THE' or capitals[1] in LETTERS_ONLY - {'IT', 'US', 'WHO', 'AM', 'ACT', 'AD'} or not look(low, None, british, False) and len(word) < 6):
        return spell(capitals[1], british)
    pieces = re.findall(r"[A-Z]{2,}(?![a-z])|[A-Z]?[^\WA-Z\d_]+(?:'[a-z]+)?|[A-Z]", word) if re.search(r'[a-z][A-Z]|[A-Z]{2}[a-z]', word) and not re.match(r"(?:Mc|Mac|O'|D')[A-Z][a-z]+$", word) else []
    if len(pieces) > 1 and not look(word, None, british, False):                                     # TenthCommerce, LinkedIn, GPUs
        return ''.join(one(p, '', '', '', past, False, british, home) for p in pieces)
    tag = part(word, before, following, past)
    if low == 'lead' and following.lower() in ('pipe', 'pipes', 'paint', 'poisoning', 'levels', 'exposure', 'acid', 'bullets'): return 'lˈɛd'
    if word.isupper(): word = word.capitalize()
    return known(word, tag, british, not after) or unlisted(word, british, home, word[:1].isupper())


def lines(text, british=False, home=None):
    try:
        return sounds(text, british, home)
    except Exception as error:                         # a strange character must never cost a video: the old way still speaks
        print(f'speech: fell back to the plain voice for {text[:60]!r}: {type(error).__name__}: {error}', file=sys.stderr)
        return None


def __getattr__(name):
    if name != 'Kokoro': raise AttributeError(name)
    from kokoro_onnx import Kokoro as Voice

    class Kokoro(Voice):
        """kokoro_onnx.Kokoro that reads like a person. `home`: a country code (ZA, DE, ...) whose names are likely in the text."""
        home = os.environ.get('SPEECH_HOME') or None

        def create(self, text, voice, speed=1.0, lang='en-us', is_phonemes=False, **more):
            said = None if is_phonemes or not lang.startswith('en') else lines(text, lang == 'en-gb', self.home)
            return super().create(said or text, voice=voice, speed=speed, lang=lang, is_phonemes=bool(said) or is_phonemes, **more)
    globals()['Kokoro'] = Kokoro
    return Kokoro
