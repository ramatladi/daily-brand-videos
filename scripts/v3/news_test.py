import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy
from PIL import Image

from scripts.edition_video.source import Story
from scripts.v3 import news, quality


def stories(count, words=30):
    body = lambda n, part: " ".join(f"{part}{chr(97 + n)}{chr(97 + i // 26)}{chr(97 + i % 26)}o" for i in range(words)) + "."
    return [(SimpleNamespace(id=str(n), title=f"Story {n} happened", synopsis=f"Story {n} {body(n, 'a')}", paragraphs=[f"More {n} {body(n, 'b')}", f"Extra {n} {body(n, 'c')}", f"Last {n} {body(n, 'd')}"],
                             canonical=f"https://globalnewsflix.com/a/{n}/s", credit="Agency", image="i"), Image.new("RGB", (640, 360)))
            for n in range(count)]


def article(title, synopsis, paragraphs):
    return SimpleNamespace(id="x", title=title, synopsis=synopsis, paragraphs=paragraphs, canonical="https://globalnewsflix.com/a/x/s", credit="Agency"), \
        Image.new("RGB", (640, 360))


class Voice:
    """Speaks at the narrator's measured pace, about 2.7 words a second."""
    def create(self, text, **_):
        return numpy.zeros(int(len(text.split()) / 2.7 * 100)), 100


def narrate(kind, items):
    """render() with the encoders replaced, so only story choice and timing are exercised."""
    length = {}
    with tempfile.TemporaryDirectory() as folder, \
            mock.patch.object(news, "encode", side_effect=lambda k, b, wav, *a: length[wav.name] + 0.5), \
            mock.patch.object(news, "encode_sequence", side_effect=lambda i, s, w, seconds, *a, **k: seconds), \
            mock.patch.object(news, "plan_shots", return_value=[]), mock.patch.object(news, "thumbnail") as thumb, \
            mock.patch.object(news, "bug_overlay", return_value=Image.new("RGBA", (2, 2))), \
            mock.patch.object(news, "ident_card", return_value=Image.new("RGB", (2, 2))), \
            mock.patch.object(news.subprocess, "run"), \
            mock.patch.dict("sys.modules", soundfile=SimpleNamespace(
                write=lambda path, audio, rate: length.__setitem__(path.name, len(audio) / rate))), \
            mock.patch.object(news, "seconds_of", side_effect=lambda path: sum(length.values()) + 0.5 * len(length)):
        _, seconds, used = news.render(kind, "ZA", items, Path(folder), Voice())
    return seconds, used, thumb


class NewsTests(unittest.TestCase):
    def test_a_video_fills_its_time_with_several_stories(self):
        seconds, used, thumb = narrate("video", stories(news.STORIES["video"]))
        self.assertGreaterEqual(len(used), 4)
        self.assertTrue(220 <= seconds <= 300, seconds)
        self.assertEqual(thumb.call_count, 1)

    def test_a_short_covers_several_stories_and_each_ends_on_its_pay_off(self):
        story = article("Ferry service to Waiheke Island resumes on Monday", "Sailings stopped after a storm damaged the main wharf last week.", [
            "Engineers replaced eleven timber piles and tested the ramp on Friday. Commuters used a barge from Half Moon Bay in the meantime. "
            "He said the work was finished early. Auckland Transport will add two evening sailings until the end of January."])
        seconds, used, _ = narrate("short", [story, *stories(5, words=12)])
        self.assertGreaterEqual(len(used), 4)
        self.assertLessEqual(seconds, 179)
        script = used[0]["script"]
        self.assertTrue(script.startswith("Ferry service to Waiheke Island resumes on Monday."), script)
        self.assertNotIn("He said", script)   # its "he" was never introduced
        self.assertTrue(script.endswith("Auckland Transport will add two evening sailings until the end of January."), script)   # the pay-off

    def test_nobody_speaks_before_being_introduced(self):
        """A preview ended on "Bailey said he hoped Fisher could stay on the park"; the Short had never said who Bailey is."""
        story, _ = article("Fisher's Test-winning spell delights former coach", "Matt Fisher took 4-48 on the final day in Adelaide.", [
            "Former high school coach Stu Lamont spoke to Bailey after stumps and praised the bowler's patience through many injuries. "
            "Bailey said he hoped Fisher could play in the Melbourne and Sydney Tests. The series resumes on Boxing Day and will finish in January."])
        self.assertNotIn("Bailey said", news.short_script(story).split("spoke to Bailey")[0])
        story.paragraphs = ["A crowd of thousands saw the last wickets fall before tea on a cracked and turning surface at the famous old ground. " * 1
                            + "Selectors, officials and former captains from several countries watched from the members' stand throughout that long afternoon session. "
                            + "Reporters asked Bailey about the bowler's fitness, contract, family, coaching staff, travel plans and winter county offers. "
                            + "Bailey said he hoped Fisher could play in the Melbourne and Sydney Tests until the tour ends."]
        self.assertNotIn("Bailey said", news.short_script(story))   # the sentence that introduces him does not fit, so neither does his
        story.paragraphs = [story.paragraphs[0].partition("county offers. ")[2]]
        self.assertNotIn("Bailey", news.short_script(story))

    def test_a_quotation_names_its_speaker(self):
        story, _ = article("Tribe misses England training with illness", "The batter is a doubt for the second Test in Pretoria.", [
            "\"We had six ill the last time we played here and it was very hard work.\" \"He will be assessed tonight,\" the team doctor said on Thursday."])
        script = news.short_script(story)
        self.assertNotIn("six ill", script)
        self.assertIn("the team doctor said", script)

    def test_nothing_plays_before_the_story(self):
        """The first sound and picture used to be a logo card and "This is Global Newsflix ..."."""
        for kind in ("short", "video"):
            with mock.patch.object(Voice, "create", autospec=True, side_effect=Voice.create) as voice:
                _, used, _ = narrate(kind, stories(3))
            self.assertEqual("Story 0 happened.", voice.call_args_list[0].args[1])

    def test_few_stories_are_told_in_more_detail_and_none_is_lost(self):
        few = stories(3, words=20)
        self.assertGreater(news.sentence_count("video", few), news.SENTENCES["video"])
        seconds, used, _ = narrate("video", few)
        self.assertEqual(len(used), 3)
        self.assertLessEqual(seconds, 300)

    def test_a_long_story_does_not_end_the_round_up(self):
        items = stories(3, words=8)
        items[1][0].synopsis = "long " * 44
        items[1][0].paragraphs = ["longer " * 44 + "."]
        with mock.patch.dict(news.LIMIT, video=50.0):
            _, used, _ = narrate("video", [items[0], items[1], items[2]])
        self.assertEqual([u["id"] for u in used], ["0", "2"])

    def test_both_uploads_are_round_ups_and_no_story_is_in_both(self):
        for total in range(1, 19):
            plan = news.allocate("ZA", stories(total), ["short", "video"])
            short, video = [[s.id for s, _ in plan[kind]] for kind in ("short", "video")]
            self.assertFalse(set(short) & set(video))
            self.assertTrue(all(len(own) != 1 for own in (short, video)), total)
            self.assertEqual(total if total > 1 else 0, len(short) + len(video))
        items = stories(6)
        items[4][0].title = "Beitbridge border post clears its Christmas queue"
        self.assertEqual("4", news.allocate("ZA", items, ["short", "video"])["short"][0][0].id)
        self.assertEqual(6, len(news.allocate("ZA", items, ["video"])["video"]))

    def test_a_thin_edition_is_filled_from_the_other_editions_in_english(self):
        """Germany's stories are in German. Nothing is translated: English stories about Germany come first, then world news."""
        site = {"GB": [("a1", "Berlin zoo reopens its aquarium")], "WW": [("b1", "Volcano erupts in Iceland"), ("b2", "Berlin mayor resigns")]}
        feed = lambda other, *a, language=None, **k: iter([(i, f"https://globalnewsflix.com/a/{i}/{t.lower().replace(' ', '-')}") for i, t in site.get(other, [])])
        page = lambda url, i, other, *a: SimpleNamespace(id=i, title=next(t for n, t in site[other] if n == i), synopsis="It happened on Friday.",
                                                         paragraphs=["Officials met."], canonical=url, language="en", image="i")
        with mock.patch.object(news, "edition_feed", side_effect=feed), mock.patch.object(news, "_download_story", side_effect=page), \
                mock.patch.object(news, "substantial", return_value=True), mock.patch.object(news, "iter_stories", side_effect=lambda *a, **k: iter([])), \
                mock.patch.object(news, "load_photo", return_value=object()), mock.patch.object(news, "english_story") as translate, \
                mock.patch.object(news.quality, "story_faults", return_value=[]), mock.patch("builtins.print"):
            found = [s.id for s, _ in news.pick_stories("DE", datetime(2026, 12, 25, tzinfo=news.TIMEZONE), 18, [])]
        self.assertEqual({"a1", "b2"}, set(found[:2]))
        self.assertEqual("b1", found[2])
        translate.assert_not_called()

    def test_sentences_do_not_end_at_abbreviations(self):
        self.assertEqual(["A fire in St. Gallen injured nine people.", "The U.S. Senate votes at 5 p.m. on Friday.", "Dr. Smith agreed."],
                         news.sentences("A fire in St. Gallen injured nine people. The U.S. Senate votes at 5 p.m. on Friday. Dr. Smith agreed."))
        self.assertEqual(["It closed at 5 p.m.", "Police left."], news.sentences("It closed at 5 p.m. Police left."))

    def test_titles_are_whole_and_name_one_story(self):
        used = [{"id": "1", "title": "Mashatile wishes South Africans a peaceful Christmas, cites 33.7% unemployment", "url": "https://globalnewsflix.com/a/1/s",
                 "credit": "Photo: A", "script": "x"}] * 3
        for edition in ("ZA", "AE", "WW"):
            title = news.metadata(edition, datetime(2026, 12, 25), "video", used)["title"]
            self.assertLessEqual(len(title), 100)
            self.assertEqual([], quality.title_faults(title))
            self.assertTrue(title.startswith(used[0]["title"]))

    def test_an_uncertain_story_is_held_with_its_reason(self):
        good, bad = stories(2)
        bad[0].title = "Jerusalem won 75:82 and ⁇ ins a perfect balance"
        found = lambda *a, language=None, exclude=(), **k: iter([s for s, _ in (good, bad) if s.id not in exclude] if language else [])
        news.HELD.clear()
        with mock.patch.object(news, "iter_stories", side_effect=found), mock.patch.object(news, "elsewhere", side_effect=lambda *a, **k: iter([])), \
                mock.patch.object(news, "load_photo", return_value=object()), \
                mock.patch("builtins.print") as log:
            self.assertEqual(["0"], [s.id for s, _ in news.pick_stories("ZA", None, 11, [])])
        self.assertIn("broken character U+2047", news.HELD[0]["reasons"][0])
        self.assertIn("V3_HOLD", " ".join(str(c.args[0]) for c in log.call_args_list))

    def test_other_editions_give_stories_about_the_country_and_never_their_own_local_news(self):
        from datetime import datetime, timezone
        pages = {"WW": [("w1", "Dutch court bans smart glasses"), ("w2", "Actor dies aged 96")], "GB": [("g1", "UK sea swims cancelled"), ("g2", "Actor wins award")]}
        feed = lambda code, *a, **k: iter([(i, f"https://globalnewsflix.com/a/{i}/{title.lower().replace(' ', '-')}") for i, title in pages.get(code, [])])
        titles = {i: title for rows in pages.values() for i, title in rows}
        page = lambda url, i, code, *a: Story(i, code, "en", titles[i], "Summary.", ["Body."], "i", "c", url, [])
        now = datetime(2026, 12, 25, tzinfo=timezone.utc)
        with mock.patch.object(news, "edition_feed", side_effect=feed), mock.patch.object(news, "_download_story", side_effect=page), \
                mock.patch.object(news, "substantial", return_value=True):
            got = lambda *a: sorted(s.id for s in news.elsewhere("NL", None, now, set(), *a))
            self.assertEqual(["w1"], got())
            self.assertEqual(["w1", "w2"], got("global"))
            self.assertEqual(["g2"], got("others"))

    def test_a_local_machine_translation_is_never_narrated(self):
        story = SimpleNamespace(id="9", title="La BCE retient des oiseaux", canonical="u", language="fr")
        news.HELD.clear()
        with mock.patch("scripts.edition_video.translate.llm_translation", return_value=None), mock.patch.object(news, "_TRANSLATOR", None), \
                mock.patch("builtins.print"):
            self.assertIsNone(news.english_story(story))
        self.assertIn("approved English script", news.HELD[0]["reasons"][0])

    def test_a_translation_needs_a_clean_second_reading(self):
        story = Story("9", "DE", "de", "Urteil im Mautprozess gegen Max Muster erwartet", "Das Gericht entscheidet am Freitag.", ["Der Prozess dauerte ein Jahr."],
                      "i", "c", "u", [])
        for title, reading, passes in (("Verdict due in Max Muster toll trial", [], True), ("Judgment in the murder trial against Max Muster", [], False),
                                       ("Verdict due in Max Muster toll trial", ["second reading: wrong day"], False)):
            translator = lambda language, texts, title=title: [title, "The court rules on Friday.", "The trial lasted one year."]
            translator.second_reading = lambda *a, reading=reading: reading
            news.HELD.clear()
            with mock.patch.object(news, "_TRANSLATOR", translator), mock.patch("builtins.print"):
                self.assertEqual(passes, news.english_story(story) is not None, title)
            self.assertEqual(passes, not news.HELD)

    def test_captions_are_timed_from_the_voice(self):
        text = news.vtt([(0.0, 1.5, "One."), (61.62, 63.0, "Two.")])
        self.assertIn("00:00:00.000 --> 00:00:01.500\nOne.", text)
        self.assertIn("00:01:01.620 --> 00:01:03.000\nTwo.", text)

    def test_stories_already_posted_are_counted(self):
        story = SimpleNamespace(id="1", canonical="https://globalnewsflix.com/a/1/s", title="Title", image="x")
        used = {"urls": [story.canonical], "titles": []}
        with mock.patch.object(news, "iter_stories", side_effect=lambda *a, exclude=(), **k: iter([] if "1" in exclude else [story])), \
                mock.patch.object(news, "elsewhere", side_effect=lambda *a, **k: iter([])), mock.patch("builtins.print") as log:
            self.assertEqual(news.pick_stories("DK", None, 18, [], used), [])
        self.assertIn("1 already on the channel", log.call_args_list[-1].args[0])


if __name__ == "__main__":
    unittest.main()
