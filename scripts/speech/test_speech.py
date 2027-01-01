"""python3 -m unittest speech.test_speech   (or scripts.speech.test_speech)"""
import importlib.util
import unittest

from . import bantu, dictionary, names, sounds
from .write_out import write_out

SYMBOLS = set('AIOWYbdfhijklmnpstuvwzæðŋɑɔəɛɜɡɪɹɾʃʊʌʒʤʧˈˌθᵊᵻɐ ')


class WriteOutTest(unittest.TestCase):
    CASES = {
        'In 2026, 2007, 2000 and 1905': 'In twenty twenty-six, two thousand seven, two thousand and nineteen oh five',
        'the 1990s and the 2020s': 'the nineteen nineties and the twenty twenties',
        'the 2025-26 season': 'the twenty twenty-five, twenty-six season',
        'from 2019-2024': 'from twenty nineteen to twenty twenty-four',
        '2000 people': 'two thousand people', '2,500 people': 'two thousand five hundred people',
        '$1.5bn': 'one point five billion dollars', 'a $5 million deal': 'a five million dollar deal', 'R250m': 'two hundred fifty million rand',
        'R1,299.99': 'one thousand two hundred ninety-nine rand ninety-nine cents', '£3m': 'three million pounds', '$0.99': 'ninety-nine cents',
        'a fine of €1': 'a fine of one euro', '3.5%': 'three point five percent',
        'They won 2-1': 'They won two one', 'a 5-4 ruling': 'a five to four ruling', '10-15 minutes': 'ten to fifteen minutes', '100-200km': 'one hundred to two hundred kilometers',
        'at 10:30am': 'at ten thirty A.M.', 'at 6 p.m.': 'at six P.M.', 'at 14:00': 'at two P.M.', 'at 12:05': 'at twelve oh five',
        'on 31 Dec 2026.': 'on the thirty-first of December twenty twenty-six.', 'January 1, 2027': 'January first, twenty twenty-seven',
        'World War II': 'World War two', 'King Charles III': 'King Charles the third', 'Pope Leo XIV': 'Pope Leo the fourteenth',
        'Dr. Smith vs. Mr. Jones': 'Doctor Smith versus Mister Jones', 'No. 5': 'number five', 'St. Louis': 'Saint Louis',
        '25°C': 'twenty-five degrees Celsius', '40km/h': 'forty kilometers an hour', '50ml': 'fifty milliliters', '1 kg': 'one kilogram',
        '16GB RAM': 'sixteen gigabytes of RAM', '5G and 4K': 'five G and four K', 'the 100m final': 'the one hundred meter final', '100m people': 'one hundred million people',
        'an F-16 and an A320': 'an F sixteen and an A three twenty', 'flight MH370': 'flight M H three seventy', 'COVID-19': 'COVID nineteen',
        'CVE-2026-1234': 'C.V.E. twenty twenty-six, one two three four', 'in front of 60,000 fans, at 10,021.37': 'in front of sixty thousand fans, at ten thousand twenty-one point three seven',
        'from 16:00 to 22:00 on Monday': 'from four P.M. to ten P.M. on Monday', 'Call 911.': 'Call nine one one.', 'owning A P Is and I T systems': 'owning A.P.I.s and I.T. systems',
        'a 2.5kg bag and 2.5kg of it': 'a two point five kilogram bag and two point five kilograms of it', 'a $5.5bn LNG deal': 'a five point five billion dollar LNG deal',
        'They won 112-108': 'They won one twelve to one oh eight', 'Lt Gen Nhlanhla Mkhwanazi': 'Lieutenant General Nhlanhla Mkhwanazi',
        '24/7': 'twenty-four seven', '9/11': 'nine eleven', '1/2': 'one half',
        'in Q3 2026': 'in the third quarter of twenty twenty-six', 'covalenta.com': 'covalenta dot com', 'dermatology.capetown': 'dermatology dot Cape Town',
        'a 30-year-old man': 'a thirty year-old man', 'the 21st': 'the twenty-first', 'Call 010 002 3353': 'Call zero one zero, zero zero two, three three five three',
    }

    def test_written_forms(self):
        for written, said in self.CASES.items():
            self.assertEqual(said, write_out(written), written)

    def test_plain_sentences_are_left_alone(self):
        for line in ("She said it isn't over, and they'll be back.", 'Is it the end? Not yet!', 'A cat sat on the mat; I saw it.'):
            self.assertEqual(line, write_out(line))

    def test_words_written_out_already_stay(self):
        """Scripts of Only Nerds, Covalenta and Veritas spell numbers and letters out themselves."""
        self.assertEqual('twelve oh two, S.Q.L. and A.W.S.', write_out('twelve oh two, S.Q.L. and A.W.S.'))


class SoundsTest(unittest.TestCase):
    def same(self, text, sound, **more):
        self.assertEqual(sound, sounds(text, **more), text)

    def test_letters_or_a_word(self):
        self.same('NASA', 'nˈæsə')
        self.same('AIDS', 'ˈAdz')
        self.assertNotIn('hˌu', sounds('the WHO said'))
        self.assertIn('hˌu', sounds('the man who said'))
        self.assertIn('jˌuˈɛs', sounds('in the US today'))
        self.assertIn('ˌʌs', sounds('he told us today'))
        self.assertTrue(sounds('two CEOs').endswith('Oz'))
        self.assertIn('ˈæŋk' not in sounds('HPCSA, SABC and ANC') and 'ɛnsˈi', sounds('HPCSA, SABC and ANC'))
        self.assertIn('stˈɛm', sounds('the stem of a plant'))

    def test_a_headline_in_capitals_is_read_not_spelled(self):
        line = sounds('BREAKING NEWS: THE US AND NATO AGREE ON A NEW DEAL')
        for word in ('nˈuz', 'jˌuˈɛs', 'nˈAtO', 'dˈil'):
            self.assertIn(word, line)

    def test_names_and_foreign_words(self):
        for name, sound in {'Ramaphosa': 'ɹˌɑməpˈOsə', 'Mbeki': 'əmbˈɛki', 'Gqeberha': 'kɛbˈɛhə', 'Élysée': 'AlizˈA', 'Elysee': 'AlizˈA', 'São Paulo': 'sˌW pˈWlO', 'Taoiseach': 'tˈiʃək',
                            'Xi Jinping': 'ʃˈi ʤˌɪnpˈɪŋ', 'jalapeño': 'hˌɑləpˈAnjO', 'Phuket': 'pukˈɛt', "Ramaphosa's": 'ɹˌɑməpˈOsəz'}.items():
            self.same(name, sound)

    def test_african_names_nobody_listed(self):
        self.assertEqual('əŋkˌOsinˈɑti', bantu('Nkosinathi'))
        self.assertEqual('ʧˈɛpO', bantu('Tshepo'))
        self.assertTrue(sounds('Mthethwa').startswith('əmt'))

    @unittest.skipUnless(importlib.util.find_spec('phonemizer') and importlib.util.find_spec('kokoro_onnx'), 'needs the voice installed')
    def test_unlisted_accented_names_use_their_own_language(self):
        self.assertIn('ˈ', sounds('Besançon'))
        self.assertNotIn('k', sounds('Besançon'))
        self.assertTrue(sounds('Łukasz').startswith('w'))

    def test_one_spelling_two_sounds(self):
        self.assertIn('ɹˈɛd', sounds('I read it yesterday'))
        self.assertIn('ɹˈid', sounds('You can read it'))
        self.assertIn('lˈɪv', sounds('People live in Soweto'))
        self.assertIn('lˈIv', sounds('Watch it live on TV'))
        self.assertIn('jˈust', sounds('We used to go'))
        self.assertIn('jˈus', sounds('the use of it'))

    def test_every_listed_sound_exists_in_the_voice(self):
        exact, loose, _ = names()
        for word, sound in {**exact, **loose}.items():
            self.assertFalse(set(sound) - SYMBOLS, word)
            self.assertIn('ˈ', sound, word)

    def test_american_and_british_both_speak(self):
        text = 'In 2026 the WHO met President Ramaphosa at the Élysée; "great", he said — it cost R2.5bn!'
        for british in (False, True):
            line = sounds(text, british)
            self.assertFalse(any(c in line for c in '0123456789\ue000\ue001'))
            self.assertGreater(len(line), 80)
        self.assertGreater(len(dictionary(True)), 100000)


if __name__ == '__main__':
    unittest.main()
