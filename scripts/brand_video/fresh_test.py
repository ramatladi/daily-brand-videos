import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from . import guides
from .commerce import themed_cut, unposted_cut
from .commerce_test import SOURCE
from .demos_catalog import CATALOG, ROTATION, unposted_demos
from .editorial import verify_brand_editorial
from .fresh import NothingNew, fresh_items
from .journals_test import image_bytes

DAY = "2026-12-22"
ALL = {brand: [cut["title"] for name in names for cut in CATALOG[name][2]] for brand, names in ROTATION.items()}
SHORTS = {brand: [CATALOG[name][2][1]["title"] for name in names] for brand, names in ROTATION.items()}


def items(brand, kinds, titles, *, demo=None, guide=None):
    demo = demo or (lambda offering, folder: ({k: f"{offering}-{k}" for k in ("video", "short")},
                                              {k: "take" for k in ("video", "short")}))
    calls = []

    def plan(taken, wanted):
        calls.append((list(taken["urls"]), wanted))
        if guide:
            raise guide
        return {"source": {"url": f"https://x/{len(calls)}"}, "video": f"guide{len(calls)}-video", "short": f"guide{len(calls)}-short"}

    found = fresh_items(brand, DAY, kinds, {"urls": [], "titles": titles}, Path("x"), demo_source=demo, guide_plan=plan,
                        guide_capture=lambda *_: "pages")
    return {kind: value[0] for kind, value in found.items()}, calls


class FreshTests(unittest.TestCase):
    def test_a_finished_rotation_uses_a_guide_instead_of_a_repeat(self):
        """Nuna Gaming, 15-21 Dec 2026: both demos posted, so every slot rendered a repeat and stayed empty."""
        self.assertEqual([], unposted_demos("nunagaming", DAY, ALL["nunagaming"]))
        found, calls = items("nunagaming", ["short"], [t + " #shorts" for t in ALL["nunagaming"]])
        self.assertEqual({"short": "guide1-short"}, found)
        self.assertEqual(1, len(calls))

    def test_a_short_and_a_video_without_demos_share_one_guide(self):
        """22 Dec 2026: the first repaired run spent two guides on one morning."""
        found, calls = items("nunagaming", ["short", "video"], ALL["nunagaming"])
        self.assertEqual({"short": "guide1-short", "video": "guide1-video"}, found)
        self.assertEqual(1, len(calls))

    def test_each_kind_is_judged_on_its_own(self):
        """Contifield, 21 Dec 2026: the video was new but its Short was a repeat."""
        found, calls = items("contifield", ["short", "video"], SHORTS["contifield"])
        self.assertTrue(found["short"].startswith("guide1"))
        self.assertIn(found["video"].removesuffix("-video"), ROTATION["contifield"])
        self.assertEqual(("short",), calls[0][1])

    def test_a_new_demo_is_used_for_both_kinds_first(self):
        found, calls = items("frontier36", ["short", "video"], [])
        self.assertEqual(found["short"].removesuffix("-short"), found["video"].removesuffix("-video"))
        self.assertEqual([], calls)

    def test_a_broken_demo_falls_back_and_two_guides_never_repeat(self):
        def broken(offering, folder):
            raise RuntimeError("the page changed")
        found, calls = items("contifield", ["short", "video"], SHORTS["contifield"], demo=broken)
        self.assertEqual({"short": "guide2-short", "video": "guide1-video"}, found)   # the broken demo's kind is settled first
        self.assertEqual(["https://x/1"], calls[1][0])

    def test_nothing_left_is_a_failure_not_a_repeat(self):
        with self.assertRaisesRegex(NothingNew, "nothing new to publish"):
            items("nunagaming", ["short"], ALL["nunagaming"], guide=ValueError("no guide"))


def guide_page(url, body, published="2026-12-20"):
    return f'''<html><head><link rel="canonical" href="{url}"><meta name="description" content="Learn the first round of the game.">
      <meta property="og:image" content="/og/marsh-leap.png">
      <meta property="article:published_time" content="{published}"></head><body><nav><a href="/terms">Terms</a></nav><main><article>
      <h1>Marsh Leap, one lily pad at a time</h1>{body}
      <h2>Your first jump</h2><p>Press the space bar when the frog is lined up with the next lily pad. Watch the ripples before you move again.</p>
      <h2>Why the current matters</h2><p>The water carries every pad slowly towards the right side of the board. Aim a little ahead of the pad you want.</p>
      <h2>A calmer way to score</h2><p>Stay on a wide pad until two safe jumps open up in front. That pause costs less than a splash.</p>
    </article></main></body></html>'''.encode()


class GuideTests(unittest.TestCase):
    def test_game_guide_with_its_own_screenshots(self):
        url = "https://nunagaming.com/articles/how-to-play-marsh-leap/"
        shots = '<img src="/og/marsh-leap.png" alt="Marsh Leap card">' + "".join(f'<figure><img src="/articles/images/marsh-{n}.webp" alt="Round {n}"></figure>' for n in (1, 2))

        def reader(address, *, media=False):
            if media:
                return image_bytes()
            return guide_page(url, shots) if address == url else f'<a href="{url}">Guide</a>'.encode()

        plan = guides.select_guide("nunagaming", DAY, reader=reader)
        verify_brand_editorial(plan)
        self.assertEqual(["https://nunagaming.com/articles/images/marsh-1.webp", "https://nunagaming.com/articles/images/marsh-2.webp"],
                         plan["source"]["images"])   # the share card is not a screenshot
        self.assertNotIn("journal", str(plan["video"]).lower().replace("show_original_journal_picture", ""))
        with tempfile.TemporaryDirectory() as folder:
            recording, scenes, still = guides.capture_guide(plan, folder, kind="video", reader=reader)
            self.assertIsNone(recording)
            self.assertEqual(len(plan["video"]["beats"]), len(scenes))
            self.assertEqual(2, len(set(scenes)))
        with self.assertRaisesRegex(ValueError, "1 links already used"):
            guides.select_guide("nunagaming", DAY, used_urls=[url], reader=reader)
        with self.assertRaisesRegex(ValueError, "title already on the channel"):
            guides.select_guide("nunagaming", DAY, used_titles=[plan["video"]["title"]], reader=reader)

    def test_a_guide_without_pictures_shows_the_pages_it_links_to(self):
        url = "https://frontier36.com/guides/shrink-a-video"
        body = '<p><a href="/video-compressor">Tool</a> <a href="/guides/another">x</a> <a href="https://other.example/a">y</a></p>'
        reader = lambda address, media=False: guide_page(url, body, "") if address == url else f'<a href="{url}">Guide</a>'.encode()
        plan = guides.select_guide("frontier36", DAY, reader=reader)
        self.assertEqual({"": "https://frontier36.com/video-compressor"}, plan["source"]["pages"])
        verify_brand_editorial(plan)

    def test_a_weekly_article_shows_the_page_each_section_is_about(self):
        """First preview, 22 Dec 2026: Poland's calendar was on screen while the narration explained South Australia."""
        pages = {"": "/pl", "South Australia": "/au/sa", "South Africa": "/za"}
        beats = [{"heading": "What the article covers"}, {"heading": "South Australia"}, {"heading": "South Africa"}]
        self.assertEqual(["/au/sa", "/au/sa", "/za"], guides.beat_pages(pages, beats, True))
        url = "https://contifield.com/this-week/2026-w52/holidays"
        reader = lambda address, media=False: guide_page(url, '<p><a href="/pl">Poland</a></p>') if address == url else f'<a href="{url}">x</a>'.encode()
        with self.assertRaisesRegex(ValueError, "three substantive"):   # no section links to a page of its own
            guides.select_guide("contifield", DAY, reader=reader)

    def test_contifield_how_to_guides_come_first_and_are_told_in_full(self):
        """Dry run, 26 Dec 2026: three long lines per section dropped 'Divide both by 75 to reach 2:3', the answer."""
        url, weekly = "https://contifield.com/guides/simplify-ratios", "https://contifield.com/this-week/2026-w52/holidays"
        steps = ["Divide both sides by 10 to get 45:60.", "Divide both by 15.", "Stop there, because nothing above 1 divides both 3 and 4.",
                 "Type both numbers into the tool, which goes straight to the answer."]
        section = lambda name, lines: f'<h2>{name}</h2><p><a href="/tools/ratio-simplifier">The tool</a> will simplify ratios to check your answer.</p><ol>' + "".join(f"<li>{line}</li>" for line in lines) + "</ol>"
        page = (f'<html><head><link rel="canonical" href="{url}"><meta name="description" content="Simplify a ratio with one rule and a short example.">'
                f'</head><body><article><h1>How to Simplify Ratios</h1><p><time datetime="2026-12-20">20 December 2026</time></p>'
                + section("When it has decimals", steps[:1]) + section("Flour and water, step by step", steps) + section("Share an amount", steps[2:]) + "</article></body></html>").encode()
        listings = {"https://contifield.com/guides": f'<a href="/guides/simplify-ratios">x</a>', "https://contifield.com/this-week": f'<a href="{weekly}">x</a>'}
        reader = lambda address, media=False: page if address == url else listings.get(address, "").encode()
        self.assertEqual([url, weekly], guides.discover(guides.GUIDES["contifield"], reader))
        plan = guides.select_guide("contifield", DAY, demand=lambda title, text: "how to simplify ratios", reader=reader)
        verify_brand_editorial(plan)
        for told in (plan["short"]["beats"][1]["narration"], plan["video"]["beats"][2]["narration"]):
            for step in steps:
                self.assertIn(step, told)
        self.assertIn("https://contifield.com/guides", str(plan["video"]))

    def test_a_guide_video_uses_the_tool_in_step_with_the_words(self):
        """First render, 26 Dec 2026: the tool's page only scrolled, so nobody saw a value typed or a result."""
        from .guide_actions import PACE, RESULT, RUN, SCRIPTS, TOOL, schedule, script_for
        told = "Take the ratio. Type 450 and 600 into the tool, which goes straight to 3:4."
        script = [("", TOOL, "/tools/ratio-simplifier"), ("Type 450", RUN), ("not said", RUN), ("which goes", RESULT, "3:4")]
        times = [at for at, _ in schedule(script, told)]
        self.assertEqual([0.0, 3 / PACE, 3 / PACE, 10 / PACE], times)   # a cue nobody says follows the one before it
        address = "https://contifield.com/guides/"
        for slug, sections in SCRIPTS.items():
            for heading, own in sections.items():
                self.assertIs(own, script_for(address + slug, heading, "/tools/x"))
                self.assertEqual("", own[0][0], f"{slug}: {heading} must open its page first")
        new = script_for(address + "a-new-guide", "Any section", "/tools/sha256-file-checksum")
        self.assertEqual([TOOL, "/tools/sha256-file-checksum"], list(new[0][1:]))
        self.assertIn(("", RUN), new)   # a guide without its own script still shows its tool working
        self.assertIsNone(script_for(address + "a-new-guide", "Any section", "/countries"))
        self.assertTrue(guides.tool_guide("contifield", address + "simplify-ratios"))
        self.assertFalse(guides.tool_guide("contifield", "https://contifield.com/this-week/2026-w52/fuel"))
        self.assertFalse(guides.tool_guide("frontier36", "https://frontier36.com/guides/shrink-a-video"))

    def test_future_guides_wait(self):
        url = "https://contifield.com/this-week/2026-w53/holidays"
        body = '<p><a href="/public-holidays">All holidays</a></p>'
        reader = lambda address, media=False: guide_page(url, body, "2026-12-28") if address == url else f'<a href="{url}">x</a>'.encode()
        with self.assertRaisesRegex(ValueError, "dated after"):
            guides.select_guide("contifield", DAY, reader=reader)


class CommerceTitleTests(unittest.TestCase):
    def test_a_decoder_short_explains_the_next_spec_when_its_title_is_posted(self):
        """TenthCommerce, 21 Dec 2026 evening: a new product, but 'Core Ultra processor, Explained in a Minute' again."""
        from scripts.v3.history import normal_title
        first = themed_cut("decoder", SOURCE, "short", {})
        second = unposted_cut("decoder", SOURCE, "short", {}, {normal_title(first["title"])})
        self.assertNotEqual(normal_title(first["title"]), normal_title(second["title"]))
        everything = {normal_title(themed_cut("decoder", SOURCE, "short", {"first_term": n})["title"]) for n in range(3)}
        self.assertIsNone(unposted_cut("decoder", SOURCE, "short", {}, everything))


if __name__ == "__main__":
    unittest.main()
