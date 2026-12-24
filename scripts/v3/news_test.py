import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy
from PIL import Image

from scripts.v3 import news


def stories(count, words=30):
    body = " ".join(["word"] * words) + "."
    return [(SimpleNamespace(id=str(n), title=f"Story {n} happened", synopsis=f"{n} {body}", paragraphs=[f"More {n} {body}", f"Extra {n} {body}", f"Last {n} {body}"],
                             canonical=f"https://globalnewsflix.com/a/{n}/s", credit="Agency"), Image.new("RGB", (640, 360)))
            for n in range(count)]


class Voice:
    """Speaks at the narrator's measured pace, about 2.7 words a second."""
    def create(self, text, **_):
        return numpy.zeros(int(len(text.split()) / 2.7 * 100)), 100


def narrate(kind, items):
    """render() with the encoders replaced, so only story choice and timing are exercised."""
    length = {}
    with tempfile.TemporaryDirectory() as folder, \
            mock.patch.object(news, "encode", side_effect=lambda k, b, wav, *a: length[wav.name] + 0.5), \
            mock.patch.object(news, "encode_sequence", side_effect=lambda i, s, w, seconds, *a: seconds), \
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
    def test_short_and_video_each_fill_their_time_with_several_stories(self):
        for kind, least, most in (("short", 120, 179), ("video", 220, 300)):
            seconds, used, thumb = narrate(kind, stories(news.STORIES[kind]))
            self.assertGreaterEqual(len(used), 4, kind)
            self.assertTrue(least <= seconds <= most, f"{kind} {seconds}")
            self.assertEqual(thumb.call_count, 1)

    def test_few_stories_are_told_in_more_detail_and_none_is_lost(self):
        for kind in ("short", "video"):
            few = stories(3, words=20)
            self.assertGreater(news.sentence_count(kind, few), news.SENTENCES[kind])
            seconds, used, _ = narrate(kind, few)
            self.assertEqual(len(used), 3)
            self.assertLessEqual(seconds, 179 if kind == "short" else 300)
        self.assertEqual(news.sentence_count("short", stories(8)), news.SENTENCES["short"])

    def test_a_long_story_does_not_end_the_round_up(self):
        items = stories(3, words=8)
        items[1][0].synopsis = "long " * 44
        items[1][0].paragraphs = []
        with mock.patch.dict(news.LIMIT, short=34.0):
            _, used, _ = narrate("short", [items[0], items[1], items[2]])
        self.assertEqual([u["id"] for u in used], ["0", "2"])

    def test_video_runs_every_unused_story_before_repeating(self):
        items = stories(7)
        url = lambda n: items[n][0].canonical
        order = news.running_order(items, {url(0), url(1), url(3)}, {url(0)})
        self.assertEqual([i[0].id for i in order], ["2", "4", "5", "6", "1", "3", "0"])

    def test_small_edition_still_gets_a_different_lead(self):
        items = stories(2)
        both = {i[0].canonical for i in items}
        self.assertEqual([i[0].id for i in news.running_order(items, both, {items[0][0].canonical})], ["1", "0"])

    def test_a_small_edition_keeps_two_stories_for_tomorrow(self):
        """South Africa told all its stories on 20 Dec 2026 and had one left on the 21st, so nothing went up."""
        for total in range(1, 12):
            items = stories(total)
            for n, (story, _) in enumerate(items):
                story.fresh_until = f"2026-12-22T{(n * 7) % 24:02}:00:00+00:00"
            today, held = news.keep_for_tomorrow(items)
            self.assertEqual(len(held), 2 if total in news.SCARCE else 0)
            self.assertEqual(sorted(s.id for s, _ in today + held), sorted(s.id for s, _ in items))
            self.assertEqual(today[0][0].id, "0")
            if total >= news.MIN_STORIES:
                self.assertGreaterEqual(len(today), news.MIN_STORIES)

    def test_a_story_lost_to_the_translation_check_is_reported(self):
        story = SimpleNamespace(id="1", canonical="https://globalnewsflix.com/a/1/s", title="Titre", image="x")
        found = lambda *a, language=None, exclude=(), **k: iter([] if language or "1" in exclude else [story])
        with mock.patch.object(news, "iter_stories", side_effect=found), \
                mock.patch.object(news, "english_story", return_value=None), mock.patch("builtins.print") as log:
            self.assertEqual(news.pick_stories("MC", None, 18, []), [])
        self.assertIn("1 failed the translation check", log.call_args_list[-1].args[0])

    def test_translated_stories_already_posted_are_counted(self):
        story = SimpleNamespace(id="1", canonical="https://globalnewsflix.com/a/1/s", title="Titel", image="x")
        found = lambda *a, language=None, exclude=(), **k: iter([] if language or "1" in exclude else [story])
        used = {"urls": [story.canonical], "titles": []}
        with mock.patch.object(news, "iter_stories", side_effect=found), mock.patch("builtins.print") as log:
            self.assertEqual(news.pick_stories("DK", None, 18, [], used), [])
        self.assertIn("1 already on the channel", log.call_args_list[-1].args[0])


if __name__ == "__main__":
    unittest.main()
