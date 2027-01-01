"""Write text the way people say it: years, money, scores, dates, times, units, codes, web addresses, abbreviations.

Only the voice uses the result; captions, titles and descriptions keep the written form. American English words.
"""
import re

ONES = ('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen '
        'nineteen').split()
TENS = 'x x twenty thirty forty fifty sixty seventy eighty ninety'.split()
ORDINAL = {'one': 'first', 'two': 'second', 'three': 'third', 'five': 'fifth', 'eight': 'eighth', 'nine': 'ninth', 'twelve': 'twelfth'}
MONTHS = 'January February March April May June July August September October November December'.split()
MONTH = '(?:' + '|'.join(MONTHS) + ')'
SHORT_MONTH = {m[:3]: m for m in MONTHS} | {'Sept': 'September'}


def cardinal(n):
    n = int(n)
    if n < 20: return ONES[n]
    if n < 100: return TENS[n // 10] + ('-' + ONES[n % 10] if n % 10 else '')
    if n < 1000: return ONES[n // 100] + ' hundred' + (' ' + cardinal(n % 100) if n % 100 else '')
    for size, name in ((10**12, 'trillion'), (10**9, 'billion'), (10**6, 'million'), (1000, 'thousand')):
        if n >= size:
            return cardinal(n // size) + ' ' + name + (' ' + cardinal(n % size) if n % size else '')


def ordinal(n):
    head, sep, last = re.match(r'(.*?)([ -]?)([a-z]+)$', cardinal(n)).groups()
    return head + sep + (ORDINAL.get(last) or (last[:-1] + 'ieth' if last.endswith('y') else last + 'th'))


def digits(s):
    return ' '.join(ONES[int(c)] for c in s if c.isdigit())


def year(n):
    n = int(n)
    if n < 1000 or n > 2999: return cardinal(n)
    if n % 1000 < 10: return cardinal(n)                                     # 2000, 2007
    if n % 100 == 0: return cardinal(n // 100) + ' hundred'
    return cardinal(n // 100) + (' oh ' + ONES[n % 100] if n % 100 < 10 else ' ' + cardinal(n % 100))


def plural(words):
    return words[:-1] + 'ies' if words.endswith('y') else words + ('es' if words.endswith('x') else 's')


def number(s):
    """'1,234.50' or '0.5' as it is said."""
    s = s.replace(',', '').replace(' ', '')
    whole, _, part = s.partition('.')
    return cardinal(whole or 0) + (' point ' + digits(part) if part else '')


NUM = r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
BIG = {'k': 'thousand', 'm': 'million', 'mn': 'million', 'mln': 'million', 'bn': 'billion', 'b': 'billion', 'tn': 'trillion', 'trn': 'trillion',
       't': 'trillion', 'million': 'million', 'billion': 'billion', 'trillion': 'trillion', 'thousand': 'thousand'}
MONEY = {'US$': ('U.S. dollar', 'cent'), 'A$': ('Australian dollar', 'cent'), 'AU$': ('Australian dollar', 'cent'), 'C$': ('Canadian dollar', 'cent'),
         'CA$': ('Canadian dollar', 'cent'), 'NZ$': ('New Zealand dollar', 'cent'), 'HK$': ('Hong Kong dollar', 'cent'), 'S$': ('Singapore dollar', 'cent'),
         'R$': ('real', 'centavo'), '$': ('dollar', 'cent'), '£': ('pound', 'penny'), '€': ('euro', 'cent'), '¥': ('yen', ''), '₹': ('rupee', 'paisa'),
         '₩': ('won', ''), '₽': ('ruble', 'kopeck'), '₦': ('naira', 'kobo'), '₪': ('shekel', 'agora'), '฿': ('baht', 'satang'), '₺': ('lira', 'kurush'),
         'R': ('rand', 'cent'), 'ZAR': ('rand', 'cent'), 'USD': ('U.S. dollar', 'cent'), 'EUR': ('euro', 'cent'), 'GBP': ('pound', 'penny'),
         'AED': ('dirham', 'fils'), 'CHF': ('Swiss franc', 'rappen'), 'SEK': ('Swedish krona', ''), 'NOK': ('Norwegian krone', ''), 'DKK': ('Danish krone', '')}
SAME = {'rand', 'yen', 'won', 'baht', 'naira', 'fils', 'rappen', 'kobo', 'satang', 'kurush'}
MANY = {'real': 'reais', 'penny': 'pence', 'paisa': 'paise', 'Swedish krona': 'Swedish kronor', 'Norwegian krone': 'Norwegian kroner', 'Danish krone': 'Danish kroner'}
# "$5 million deal" is a five million dollar deal, not a five million dollars deal
DEAL = (r'(?=\s+(?:(?!to|in|for|and|from|on|as|of|a|an|the|at|by|with|is|was|were|after|worth)[A-Za-z][\w-]*\s+)?(?:deal|fine|loan|project|package|investment|fund|plan|contract|budget|programme?|grant|settlement|lawsuit|stake|bailout|bill|note|prize|'
        r'bond|aid|rescue|acquisition|takeover|factory|plant|mansion|home|bonus|gift|donation|scheme|claim|upgrade|facility|penalty|reward|jackpot|order)\b)')


def unit_name(name, n):
    return name if n == 1 or name in SAME else MANY.get(name) or name + 's'


def money(m):
    sign, amount, big, rest = m['sign'], m['amount'].replace(',', ''), m['big'], m['rest'] or ''
    name, small = MONEY[sign]
    adjective = bool(rest) or m['deal'] is not None
    if big:
        return f"{number(amount)} {BIG[big.lower()]} {name if adjective else unit_name(name, 2)}{rest}"
    whole, _, part = amount.partition('.')
    out = [] if whole in ('', '0') and part else [f"{cardinal(whole)} {name if adjective else unit_name(name, int(whole))}"]
    if part and int(part):
        if len(part) > 2 or not small: return f'{number(amount)} {unit_name(name, 2)}{rest}'
        cents = int(part.ljust(2, '0'))
        out.append(f'{cardinal(cents)} {unit_name(small, cents)}' if not out or sign != '$' else cardinal(cents) if cents > 9 else f'and {cardinal(cents)} {unit_name(small, cents)}')
    return ' '.join(out) + rest


UNITS = {'km/h': 'kilometers an hour', 'kmh': 'kilometers an hour', 'kph': 'kilometers an hour', 'mph': 'miles an hour', 'm/s': 'meters a second',
         'km²': 'square kilometers', 'km2': 'square kilometers', 'm²': 'square meters', 'm2': 'square meters', 'm³': 'cubic meters', 'sq km': 'square kilometers',
         'sq ft': 'square feet', 'sq m': 'square meters', 'km': 'kilometers', 'cm': 'centimeters', 'mm': 'millimeters', 'kg': 'kilograms', 'mg': 'milligrams',
         'µg': 'micrograms', 'μg': 'micrograms', 'mcg': 'micrograms', 'g': 'grams', 'ml': 'milliliters', 'mL': 'milliliters', 'L': 'liters', 'l': 'liters', 'ha': 'hectares', 'ft': 'feet',
         'lb': 'pounds', 'lbs': 'pounds', 'oz': 'ounces', 'mi': 'miles', 'yd': 'yards', 'kWh': 'kilowatt hours', 'MWh': 'megawatt hours', 'GWh': 'gigawatt hours',
         'TWh': 'terawatt hours', 'kW': 'kilowatts', 'MW': 'megawatts', 'GW': 'gigawatts', 'mAh': 'milliamp hours', 'Hz': 'hertz', 'kHz': 'kilohertz',
         'MHz': 'megahertz', 'GHz': 'gigahertz', 'kB': 'kilobytes', 'KB': 'kilobytes', 'MB': 'megabytes', 'GB': 'gigabytes', 'TB': 'terabytes', 'PB': 'petabytes',
         'Mbps': 'megabits a second', 'Gbps': 'gigabits a second', 'nm': 'nanometers', 'µm': 'micrometers', 'μm': 'micrometers', 'hp': 'horsepower', 'dB': 'decibels', 'kcal': 'kilocalories',
         'kPa': 'kilopascals', 'psi': 'P.S.I.', 'rpm': 'R.P.M.', 'fps': 'frames a second', 'ms': 'milliseconds', 'hrs': 'hours', 'hr': 'hours', 'mins': 'minutes', 'min': 'minutes',
         'secs': 'seconds', 'sec': 'seconds', '°C': 'degrees Celsius', '°F': 'degrees Fahrenheit', '° C': 'degrees Celsius', '° F': 'degrees Fahrenheit', '°': 'degrees', '%': 'percent',
         'ly': 'light years', 'V': 'volts', 'W': 'watts', 'pp': 'percentage points', 'bps': 'basis points', 'x': 'times', '×': 'times'}
ONE = {'feet': 'foot', 'hertz': 'hertz', 'horsepower': 'horsepower', 'percent': 'percent', 'P.S.I.': 'P.S.I.', 'R.P.M.': 'R.P.M.', 'times': 'times'}


AFTER = set('of and or to in per a an the off away from at by on each every long high deep tall wide late later ago earlier more less worth north south east west above below under over is are was were with for as than but while after before '
            'when if that which who out up down inland offshore apart across upstream downstream faster slower heavier lighter longer shorter stronger higher lower thick left right only since during'.split())


def describes(m):
    """2.5kg bust, 50ml bottle: the unit describes the next word, so it stays singular."""
    following = re.match(r'[ -]([a-z]{3,})\b', m.string[m.end():])
    return bool(following) and following[1] not in AFTER and not UNITS[m[3]].startswith('degrees') and UNITS[m[3]] not in ('percent', 'times', 'percentage points', 'basis points')


def singular(unit):
    if unit in ONE: return ONE[unit]
    head, _, tail = unit.partition(' a') if ' a second' in unit or ' an hour' in unit else (unit, '', '')
    if unit.startswith('degrees'): return unit.replace('degrees', 'degree')
    return re.sub(r's$', '', head) + (' a' + tail if tail else '')


TITLES = {'Dr': 'Doctor', 'Mr': 'Mister', 'Mrs': 'Missus', 'Ms': 'Miz', 'Prof': 'Professor', 'Gen': 'General', 'Sen': 'Senator', 'Rep': 'Representative', 'Gov': 'Governor',
          'Lt': 'Lieutenant', 'Col': 'Colonel', 'Capt': 'Captain', 'Sgt': 'Sergeant', 'Rev': 'Reverend', 'Hon': 'Honorable', 'Adv': 'Advocate', 'Cpl': 'Corporal', 'Maj': 'Major', 'Cllr': 'Councillor'}
PLAIN = [(r'\be\.g\.,?', 'for example,'), (r'\bi\.e\.,?', 'that is,'), (r'\betc\.(?=\s+[a-z]|[,;)])', 'et cetera'), (r'\betc\.?', 'et cetera.'), (r'\bet al\.', 'and others'),
         (r'\bvs?\.(?=\s)|\bvs\b', 'versus'), (r'\bapprox\.', 'approximately'), (r'\best\.\s(?=\d)', 'established '), (r'\bincl\.', 'including'), (r'\bdept\.', 'department'),
         (r'\bgovt\b\.?', 'government'), (r'\bNo\.\s?(?=\d)', 'number '), (r'\bNos\.\s?(?=\d)', 'numbers '), (r'#(?=\d)', 'number '), (r'\bp\.\s?(?=\d)', 'page '), (r'\bpp\.\s?(?=\d)', 'pages '),
         (r'\b(Inc|Corp|Ltd|Co|Bros)\b\.?(?=\s+[a-z]|[,;:)])', lambda m: {'Inc': 'Incorporated', 'Corp': 'Corporation', 'Ltd': 'Limited', 'Co': 'Company', 'Bros': 'Brothers'}[m[1]]),
         (r'\b(Inc|Corp|Ltd|Bros)\b\.?', lambda m: {'Inc': 'Incorporated', 'Corp': 'Corporation', 'Ltd': 'Limited', 'Bros': 'Brothers'}[m[1]] + ('.' if m[0].endswith('.') and m.end() == len(m.string) else '')),
         (r'\(Pty\)', 'P.T.Y.'), (r'\bJr\b\.?', 'Junior'), (r'\bSr\b\.(?=\s|,|$)', 'Senior'), (r'\bMt\.?\s(?=[A-Z])', 'Mount '), (r'\bFt\.\s(?=[A-Z])', 'Fort '),
         (r'\bSt\.?\s(?=[A-Z])', 'Saint '), (r'(?<=[a-z]\s)St\b\.?', 'Street'), (r'\bAve\b\.?', 'Avenue'), (r'\bBlvd\b\.?', 'Boulevard'), (r'(?<=[a-z]\s)Rd\b\.?', 'Road'),
         (r'\bw/o\b', 'without'), (r'\bw/(?=\s|\w)', 'with '), (r'\bP\.?S\.\s', 'P.S. '), (r'\ba\.k\.a\.?|\baka\b', 'A.K.A.'), (r'\band/or\b', 'and or'), (r'\b24/7\b', 'twenty-four seven'), (r'\b9/11\b', 'nine eleven'),
         (r'\b50[/-]50\b', 'fifty-fifty'), (r'\bWi-?[Ff]i\b', 'Wi-Fi'), (r'\bhe/she\b', 'he or she')]
ROMAN = {'II': 2, 'III': 3, 'IV': 4, 'V': 5, 'VI': 6, 'VII': 7, 'VIII': 8, 'IX': 9, 'X': 10, 'XI': 11, 'XII': 12, 'XIII': 13, 'XIV': 14, 'XV': 15, 'XVI': 16, 'XX': 20, 'XXIII': 23, 'I': 1}
RULER = (r'(?:King|Queen|Pope|Prince|Emperor|Tsar|Czar)?\s?(?:Charles|Elizabeth|Henry|George|William|Edward|Louis|James|Richard|John Paul|Benedict|Francis|Pius|Leo|Philip|Felipe|Carl Gustaf|Gustaf|'
         r'Harald|Frederik|Christian|Margrethe|Albert|Rainier|Nicholas|Alexander|Catherine|Napoleon|Ramesses|Ramses|Amenhotep|Mohammed|Abdullah|Haakon|Juan Carlos|Letsie|Mswati)')
THING = (r'(?:War|Part|Chapter|Phase|Type|Stage|Super Bowl|Volume|Vol|Level|Tier|Class|Act|Book|Title|Article|Section|Episode|Rocky|Auto|Diablo|Fantasy|Souls|Age|Empires|Civilization|Mark|Apollo|Saturn|'
         r'Falcon|Kombat|Generation|Gen|Schedule|Category|Grade|Factor|Vatican|Group|Theft Auto|[A-Z][a-z]+)')
# a year needs these after it to be a plain count: "2000 people"
COUNTED = (r'(?=\s+(?:people|jobs|workers|troops|soldiers|homes|houses|households|votes|seats|points|times|calories|steps|words|pages|students|pupils|patients|deaths|cases|tons|tonnes|miles|meters|metres|'
           r'kilometers|kilometres|feet|acres|hectares|square|cubic|degrees|watts|megawatts|volts|dollars|rand|euros|pounds|hours|minutes|seconds|years|days|men|women|children|residents|employees|staff|'
           r'passengers|vehicles|cars|trucks|megabytes|meals|trees|species|stores|schools|books|songs|guests|fans|members|milliliters|milligrams|grams|kilograms|liters|others|more|or more)\b)')
SCORE = re.compile(r'\b(?:beat|beats|beating|beaten|win|wins|winning|won|lost|lose|loses|losing|defeat\w*|draw|drew|drawn|victory|scored?|leads?|led|ahead|aggregate|final|match|goals?|trail\w*|down|tie[ds]?|set|'
                   r'thrash\w*|edged?|stun\w*|half-time|halftime|full-time|penalt\w+|extra time|knocked)\b', re.I)
VOTE = re.compile(r'\b(?:vot\w+|ruling|ruled|court|justices|judges|council|committee|odds|ratio|scale|majority)\b', re.I)
TLD = {'com': 'dot com', 'org': 'dot org', 'net': 'dot net', 'gov': 'dot gov', 'edu': 'dot E.D.U.', 'io': 'dot I.O.', 'ai': 'dot A.I.', 'tv': 'dot T.V.', 'co.za': 'dot co dot Z.A.', 'co.uk': 'dot co dot U.K.',
       'org.za': 'dot org dot Z.A.', 'gov.za': 'dot gov dot Z.A.', 'ac.za': 'dot A.C. dot Z.A.', 'joburg': 'dot Joburg', 'capetown': 'dot Cape Town', 'durban': 'dot Durban', 'app': 'dot app', 'dev': 'dot dev',
       'shop': 'dot shop', 'info': 'dot info', 'africa': 'dot Africa', 'me': 'dot me', 'uk': 'dot U.K.', 'eu': 'dot E.U.', 'de': 'dot D.E.', 'fr': 'dot F.R.'}


def web(m):
    host, tld, path = m['host'], m['tld'], m['path'] or ''
    end = ''
    if path and path[-1] in '.,;:!?)': path, end = path[:-1], path[-1]
    say = lambda s: re.sub(r'[._]', ' dot ', s).replace('-', ' dash ')
    return (say(m['user']) + ' at ' if m['user'] else '') + say(host) + ' ' + TLD[tld.lower()] + ''.join(' slash ' + say(p) for p in path.split('/') if p) + end


def code(letters, n):
    """The number in a model, flight, road or form name: A320 is A three twenty, 737 seven thirty-seven, MH370 M.H. three seventy."""
    if len(n) == 3 and n[1:] != '00': return ONES[int(n[0])] + (' ' + cardinal(n[1:]) if n[1] != '0' else ' oh ' + ONES[int(n[2])])
    if len(n) == 4 and n[2:] != '00' and n[0] != '0': return cardinal(n[:2]) + (' ' + cardinal(n[2:]) if n[2] != '0' else ' oh ' + ONES[int(n[3])])
    return digits(n) if n[0] == '0' or len(n) > 4 else cardinal(n)


def clock(h, m, half):
    h, m = int(h), int(m)
    half = {'a': ' A.M.', 'p': ' P.M.'}.get((half or ' ')[0].lower(), '')
    if h == 0 and not half: h, half = 12, ' A.M.'
    elif h > 12: h, half = h - 12, ' P.M.'
    return cardinal(h) + ('' if m == 0 and half else " o'clock" if m == 0 else ' oh ' + ONES[m] if m < 10 else ' ' + cardinal(m)) + half


def write_out(text):
    s = ' '.join(text.replace('\u00a0', ' ').replace('\u202f', ' ').replace('’', "'").replace('‘', "'").replace('−', '-').split())
    s = re.sub(r'[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200d*_`™®©]', '', s)
    sub = lambda pattern, to, flags=0: re.sub(pattern, to, s, flags=flags)
    s = sub(r'(?:https?://)?(?:www\.)?(?:(?P<user>[\w.+-]+)@)?(?P<host>[A-Za-z0-9][A-Za-z0-9-]*(?:\.[A-Za-z0-9-]+)*?)\.(?P<tld>' + '|'.join(sorted(map(re.escape, TLD), key=len, reverse=True)) + r')\b(?P<path>/[^\s]*)?(?![\w@])', web, re.I)
    s = sub(r"\b(?:[A-Z] ){2,}[A-Z](?:'?s)?\b(?! [A-Z]\b)|\b(?:I T|U S|U K|P C|A I|E U|Q A|H R|U X|U I|M L|C I|C D|D B|V P|I D|I P|T V|B I|O S)s?\b(?!')",
            lambda m: ''.join(c + '.' for c in re.sub("[^A-Z]", '', m[0])) + ('s' if m[0].endswith('s') else ''))   # "A P Is", "I T" in older scripts
    s = sub(r'(?<!\w)@(?=\w)', 'at ')
    for a, b in PLAIN:
        s = re.sub(a, b, s)
    s = sub(r'\b(Lt|Maj|Brig)\.?\s(Gen|Col|Cmdr)\b\.?', lambda m: {'Lt': 'Lieutenant', 'Maj': 'Major', 'Brig': 'Brigadier'}[m[1]] + ' ' + {'Gen': 'General', 'Col': 'Colonel', 'Cmdr': 'Commander'}[m[2]])
    s = sub(r'\b(Gen|Col|Capt|Sgt|Gov|Sen|Maj|Cpl)\s(?=[A-Z][a-z]+)', lambda m: TITLES[m[1]] + ' ')
    s = sub(r'\b(' + '|'.join(TITLES) + r')\.(?=\s+[A-Z])', lambda m: TITLES[m[1]])
    s = sub(r'\b(Dr|Mr|Mrs|Ms|Prof|Adv|Cllr)(?=\s+[A-Z])', lambda m: TITLES[m[1]])
    s = sub(r'\b(' + '|'.join(SHORT_MONTH) + r')\b\.?(?=\s+\d)|(?<=\d\s)(' + '|'.join(SHORT_MONTH) + r')\b\.?', lambda m: SHORT_MONTH[m[1] or m[2]])
    s = sub(rf'\b({RULER})\s(X{{0,2}}(?:IX|IV|V?I{{0,3}}))\b(?=\W|$)(?!\.)', lambda m: f'{m[1]} the {ordinal(ROMAN[m[2]])}' if m[2] in ROMAN else m[0])
    s = sub(rf'\b({THING})\s(XVI|XIV|XV|XIII|XII|XI|XXIII|XX|VIII|VII|VI|IX|IV|III|II|(?<=War )I|(?<=Part )I)\b', lambda m: f'{m[1]} {cardinal(ROMAN[m[2]])}')
    # dates
    s = sub(r'\b((?:19|20)\d\d)-(\d\d)-(\d\d)\b', lambda m: f'{MONTHS[int(m[2]) - 1]} {ordinal(m[3])}, {year(m[1])}' if 0 < int(m[2]) < 13 and 0 < int(m[3]) < 32 else m[0])
    s = sub(rf'(?:\bthe\s)?\b(\d{{1,2}})(?:st|nd|rd|th)?\s(?:of\s)?({MONTH})\b', lambda m: f'the {ordinal(m[1])} of {m[2]}' if 0 < int(m[1]) < 32 else m[0])
    s = sub(rf'\b({MONTH})\s(\d{{1,2}})\s?[-–]\s?(\d{{1,2}})\b(?!\d)', lambda m: f'{m[1]} {ordinal(m[2])} to {ordinal(m[3])}')
    s = sub(rf'\b({MONTH})\s(\d{{1,2}})(?:st|nd|rd|th)?\b(?![:,]?\d|%)', lambda m: f'{m[1]} {ordinal(m[2])}' if 0 < int(m[2]) < 32 else m[0])
    # money
    signs = '|'.join(re.escape(k) for k in sorted(MONEY, key=len, reverse=True) if k != 'R')
    s = sub(rf'(?<![\w])(?:(?P<sign>{signs})\s?|(?P<rand>R)\s?(?=\d)(?!\d{{1,2}}\s(?:highway|road|freeway|route|motorway)))(?P<amount>{NUM})(?:\s?(?P<big>million|billion|trillion|thousand|mln|trn|bn|mn|tn|[kKmMbBtT])(?![a-zA-Z]))?'
            rf'(?P<rest>-(?:a|an|per)-\w+|-\w+)?(?P<deal>{DEAL})?',
            lambda m: money({**m.groupdict(), 'sign': m['sign'] or 'R', 'rest': (m['rest'] or '').replace('-', ' ')}))
    s = sub(rf'({NUM})\s?(million|billion|trillion|bn|m|k)?\s?(USD|EUR|GBP|ZAR|AED|CHF|SEK|NOK|DKK)\b', lambda m: number(m[1]) + (' ' + BIG[m[2]] if m[2] else '') + ' ' + unit_name(MONEY[m[3]][0], 2))
    s = sub(r'\b(\d+)c\b', lambda m: cardinal(m[1]) + ' cents')
    # codes: CVE numbers, versions, phones, flights, aircraft
    s = sub(r'\bCVE-(\d{4})-(\d+)\b', lambda m: f'C.V.E. {year(m[1])}, {digits(m[2])}')
    s = sub(r'\+\d[\d ()-]{7,}\d', lambda m: 'plus ' + ', '.join(digits(g) for g in re.findall(r'\d+', m[0])))
    s = sub(r'\b0\d\d[ -]\d{3}[ -]\d{4}\b|\b\d{3}-\d{3}-\d{4}\b|\b(?:08\d\d)[ -]\d{2,3}[ -]\d{3,4}\b', lambda m: ', '.join(digits(g) for g in re.findall(r'\d+', m[0])))
    s = sub(r'\b[vV](?:ersion\s)?(\d+(?:\.\d+)+)\b', lambda m: 'version ' + ' point '.join(cardinal(p) for p in m[1].split('.')))
    s = sub(r'\b\d+(?:\.\d+){3}\b', lambda m: ' dot '.join(code('', p) for p in m[0].split('.')))
    s = sub(r'\b\d+(?:\.\d+){2}\b', lambda m: ' point '.join(cardinal(p) for p in m[0].split('.')))
    s = sub(r'(?<!Porsche )\b911\b(?![,.]\d)|(?i:(?<=call )|(?<=dial )|(?<=phone )|(?<=ring )|(?<=dialled )|(?<=dialed )|(?<=called ))(?:999|112|111|988|10111|10177|1[01]1|000)\b', lambda m: digits(m[0]))
    # times
    s = sub(r'\b([01]?\d|2[0-3])[:h]([0-5]\d)(?::[0-5]\d)?(?:\s?([ap]\.?m\b\.?))?', lambda m: clock(m[1], m[2], m[3]) + ('.' if (m[3] or '').endswith('.') and m.end() == len(m.string) else ''), re.I)
    s = sub(r'\b(1[0-2]|[1-9])(?:\.([0-5]\d))?\s?([ap])\.?m\b\.?(?=(\s+[A-Z]|$)?)', lambda m: clock(m[1], m[2] or 0, m[3]) + ('.' if m[0].endswith('.') and m[4] is not None else ''), re.I)
    # years and decades
    s = sub(r"(?<![\w$])'(\d0)s\b", lambda m: plural(cardinal(m[1])))
    s = sub(r"\b(1[1-9]|20)(\d0)'?s\b", lambda m: cardinal(m[1]) + (' hundreds' if m[1] != '20' else '') if m[2] == '00' and m[1] != '20' else 'two thousands' if m[2] == '00' else cardinal(m[1]) + ' ' + plural(cardinal(m[2])))
    s = sub(r"\b([2-9]0)s\b", lambda m: plural(cardinal(m[1])))
    s = sub(r'\b((?:19|20)\d\d)\s?[-–/]\s?((?:19|20)\d\d)\b', lambda m: f'{year(m[1])} to {year(m[2])}')
    s = sub(r'\b((?:19|20)\d\d)[-–/](\d\d)\b(?!-)', lambda m: f'{year(m[1])}, {cardinal(m[2]) if m[2][0] != "0" else "oh " + ONES[int(m[2][1])]}')
    s = sub(r'\b(FY|CY|Q[1-4]|H[12])\s?[-\']?((?:19|20)\d\d)\b', lambda m: f'{m[1]} {year(m[2])}')
    s = sub(r'\bH([12])\b(?=\s(?:19|20)\d\d|\s(?:nineteen|twenty)\b)', lambda m: f'the {ordinal(m[1])} half of')
    s = sub(r'\bQ([1-4])\s(?=twenty\b|nineteen\b)', lambda m: f'the {ordinal(m[1])} quarter of ')
    s = sub(r'\bthe the\b', 'the')
    s = sub(r'\bQ([1-4])\b', lambda m: f'the {ordinal(m[1])} quarter' if not re.search(r'(?:the|our|its|in) $', m.string[:m.start()]) else f'{"" if re.search(r"(?:the|our|its) $", m.string[:m.start()]) else "the "}{ordinal(m[1])} quarter')
    s = sub(rf'\b((?:19|20)\d\d)\b(?![,.]\d|[%°]|\s?(?:{"|".join(re.escape(u) for u in UNITS if u not in ("x", "V", "W", "L", "l", "g", "ly", "pp"))})\b)(?!{COUNTED[3:-1]})', lambda m: year(m[1]))
    s = sub(rf'\b((?:in|since|by|from|until|till|before|after|around|circa|of|year|between|and|{MONTH}|early|late|to)\s)(1[0-8]\d\d)\b(?![,.]\d)(?!{COUNTED[3:-1]})', lambda m: m[1] + year(m[2]), re.I)
    s = sub(r'\((1[0-8]\d\d)\)', lambda m: f'({year(m[1])})')
    # ordinals, fractions, ratios
    s = sub(r'\b(\d{1,3}(?:,\d{3})*|\d+)(?:st|nd|rd|th)\b', lambda m: ordinal(m[1].replace(',', '')))
    s = sub(r'(?:(\d+)\s)?\b([1-9])/([2-9]|10)\b(?!/)(\s(?:stars?|rating))?', lambda m: (cardinal(m[1]) + ' and ' if m[1] else '') + (f'{cardinal(m[2])} out of {cardinal(m[3])}{m[4]}' if m[4] else
            ({'2': 'half' if m[2] == '1' else 'halves', '4': 'quarter' if m[2] == '1' else 'quarters'}.get(m[3]) or ordinal(m[3]) + ('s' if m[2] != '1' else '')).join(['a ' if m[1] and m[2] == '1' else cardinal(m[2]) + ' ', ''])))
    s = sub(r'(\d+)?\s?([½¼¾⅓⅔])', lambda m: (cardinal(m[1]) + ' and ' if m[1] else '') + {'½': 'a half', '¼': 'a quarter', '¾': 'three quarters', '⅓': 'a third', '⅔': 'two thirds'}[m[2]])
    s = sub(r'\b(\d+)\s?/\s?(\d+)\b', lambda m: f'{cardinal(m[1])} out of {cardinal(m[2])}')
    s = sub(r'\b(\d+):(\d+)\b', lambda m: f'{cardinal(m[1])} to {cardinal(m[2])}')
    # scores and ranges
    units = '|'.join(re.escape(u) for u in sorted(UNITS, key=len, reverse=True))

    def pair(m):
        a, b, whole = m[1], m[2], m.string
        tail = whole[m.end():m.end() + 30]
        sentence = whole[max(whole.rfind('. ', 0, m.start()), 0):m.end() + 60]
        small = lambda x: 'nil' if x == '0' and max(int(a.replace(',', '').split('.')[0]), int(b.replace(',', '').split('.')[0])) < 12 else number(x)
        if VOTE.search(sentence) and '.' not in a + b: return f'{number(a)} to {number(b)}'
        if SCORE.search(sentence) and '.' not in a + b and min(len(a), len(b)) > 1 and max(len(a), len(b)) == 3: return f"{code('', a) if len(a) == 3 else number(a)} to {code('', b) if len(b) == 3 else number(b)}"
        if SCORE.search(sentence) and '.' not in a + b and not re.match(rf'\s?(?:{units})(?!\w)|\s(?:years?|days?|weeks?|months?|minutes?|hours?|people)\b|-', tail): return f'{small(a)} {small(b)}'
        return f'{number(a)} to {number(b)}'
    s = sub(rf'(?<![\w.,-])({NUM})\s?[-–—]\s?({NUM})\s?({units})(?![\w²³/])', lambda m: f'{number(m[1])} to {number(m[2])} {UNITS[m[3]]}')
    s = sub(rf'(?<![\w.,-])({NUM})\s?[-–—]\s?({NUM})(?![\d-])', pair)
    s = sub(r'\b(2|4|5|6|8)K\b', lambda m: f'{cardinal(m[1])} K')
    s = sub(r'\b401\(k\)', 'four oh one K')
    s = sub(r"\b(\d)'(\d{1,2})\b\"?", lambda m: f'{cardinal(m[1])} foot {cardinal(m[2])}')
    s = sub(r'\b(\d{1,3}(?:,\d{3})+)\s?m\b', lambda m: number(m[1]) + ' meters')
    s = sub(r'\b(H\d{1,2})(N\d{1,2})\b', r'\1 \2')
    s = sub(r"\b([A-Z]{1,3})-?(\d{1,3})(?:'s|s)\b", lambda m: f'{m[1]} {plural(code(m[1], m[2]))}')
    # size and distance: 100m in athletics, otherwise 100 million
    s = sub(rf'\b({NUM})\s?m\b(?=\s(?:race|final|record|sprint|freestyle|hurdles|dash|champion|title|gold|relay|butterfly|backstroke|from|away|high|long|deep|tall|wide|below|above|under|away|across|apart|north|south|east|west|tower)\b)',
            lambda m: number(m[1]) + (' meters' if re.match(r'\s(?:from|away|high|long|deep|tall|wide|below|above|across|apart|north|south|east|west|under)', m.string[m.end():]) else ' meter'))
    s = sub(rf"(\b(?:men's|women's)\s)({NUM})m\b", lambda m: f'{m[1]}{number(m[2])} meter')
    s = sub(rf'\b({NUM})\s?(mln|trn|bn|mn|tn|m|k|K)\b', lambda m: number(m[1]) + ' ' + ('K' if m[2] == 'K' and re.match(r'\s(?:run|race|video|resolution|TV|screen)', m.string[m.end():]) else BIG[m[2].lower()]))
    s = sub(rf"(?<![\w.])(-)?({NUM})\s?-?({units})(?![\w²³/])", lambda m: ('minus ' if m[1] else '') + number(m[2]) + ' ' + (singular(UNITS[m[3]]) if m[2] == '1' or describes(m) else UNITS[m[3]])
            + (' of' if 'bytes' in UNITS[m[3]] + 's' and re.match(r'\s(?:RAM|memory|storage|data|SSD)\b', m.string[m.end():]) else ''))
    # names with a number in them
    s = sub(r'\b(iOS|macOS|Windows|Android|iPhone|Galaxy|Chapter|Level|Grade|Form|Gen|Room|Route|Interstate|Highway)\s(\d{1,2})\b', lambda m: f'{m[1]} {cardinal(m[2])}')
    s = sub(r'\b(Boeing|Airbus|Flight|flight|Porsche|Route|Highway|Peugeot|Ferrari|Act|Form|Room|Section|Area)\s([A-Z]{0,3})-?(\d{3,4})\b', lambda m: f'{m[1]} {" ".join(m[2])}{" " if m[2] else ""}{code("", m[3])}')
    s = sub(r'\b([A-Z]{1,5})-?(\d{1,5})([A-Za-z]{0,2})\b', lambda m: f'{m[1]} {code(m[1], m[2])}{" " + m[3].upper() if m[3] else ""}')
    s = sub(r'\b([A-Z][a-z]+)-?(\d{1,4})\b', lambda m: f'{m[1]} {cardinal(m[2])}')
    s = sub(r'\b7[0-8]7(?=\s(?:MAX|Max|Dreamliner|jet|jets|aircraft|plane|freighter)\b)', lambda m: code('', m[0]))
    s = sub(r'\b(\d+)([A-Z]{1,2})\b', lambda m: f'{cardinal(m[1])} {" ".join(m[2])}')
    s = sub(r'\b(\d+)-(?=[A-Za-z])', lambda m: cardinal(m[1]) + ' ')
    s = sub(rf'(?<![\w.])-({NUM})', lambda m: 'minus ' + number(m[1]))
    s = sub(r'(?<![\d.,])0\d+\b', lambda m: digits(m[0]))
    s = sub(NUM, lambda m: number(m[0]))
    s = sub(r'\.(?=(?:zero|one|two|three|four|five|six|seven|eight|nine)\b)', ' point ')
    for a, b in ((r'\s?%', ' percent'), (r'\s?&\s?', ' and '), (r'(?<=\w)\+(?=\s|$|[,.])', ' plus'), (r'\s?\+\s?', ' plus '), (r'\s=\s', ' equals '), (r'\s?×\s?', ' times '), (r'~\s?', 'about '),
                 (r'\s>\s', ' greater than '), (r'\s<\s', ' less than '), (r'\s?→\s?', ' to '), (r'#(?=\w)', 'hashtag '), (r'\s@\s', ' at '), (r'(?<=\w)/(?=\w)', ' slash '), (r'\[|\]|\{|\}|\||\\|\^|<|>', ' '),
                 (r'\s[-–—]{1,2}\s|(?<=\w)—(?=\w)', ' — '), (r'…|\.{3}', '…')):
        s = re.sub(a, b, s)
    return re.sub(r'(?<=[A-Z])\.\.(?!\.)', '.', ' '.join(s.split()))
