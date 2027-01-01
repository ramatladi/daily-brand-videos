import unittest
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

from . import commerce
from .commerce import (FEATURED, SLOTS, THEMES, decodable, extract_facts, product_url, review_plan, role_of,
                       theme_for, themed_cut, walk_of)
from .editorial import verify_brand_editorial
from .preview import source_for

A = FEATURED
B = "https://tenthcommerce.com/p/dell-pro-14-plus-pb14250-intel-core-ultra-7-268v-notebook-bto217-pb14250-emea/"
BAG = "https://tenthcommerce.com/p/dell-pro-14-16-plus-ecoloop-backpack-cp5626-460-bffv/"
DOCK = "https://tenthcommerce.com/p/dell-pro-thunderbolt-5-smart-dock-sd25tb5-210-brfn/"


def source(url, title):
    facts = extract_facts(title, "", "")
    return {"url": url, "title": title, "facts": facts, "mpn": None, "compares": [], "pairings": []}


SOURCE = source(A, "Dell Pro 16 Plus Notebook, Intel Core Ultra 5 238V, 32GB LPDDR5X RAM, 512GB SSD")
RIVAL = {**source(B, "Dell Pro 14 Plus Notebook, Intel Core Ultra 7 268V, 32GB LPDDR5X RAM, 1TB SSD"), "label": "step up"}
PAIRS = [{"url": BAG, "title": "Dell Pro 14-16 Plus Ecoloop Backpack CP5626"},
         {"url": DOCK, "title": "Dell Pro Thunderbolt 5 Smart Dock SD25TB5"}]
EXTRAS = {"review": {"pairings": PAIRS[:1]}, "compare": {"rival": RIVAL}, "pairings": {"pairings": PAIRS}, "decoder": {}}


class ShelfTests(unittest.TestCase):
    """30 Dec 2026: the evening Short found no product in nine seconds, and the log did not say why."""

    def look(self, order, cache, unusable):
        read = []
        for url in commerce.worth_reading(order, cache):
            read.append(url)
            cache[url] = None if url in unusable else {"url": url}
        return read

    def test_listings_without_specifications_do_not_use_up_the_places(self):
        order = [f"p{n}" for n in range(60)]
        read = self.look(order, {}, set(order[:24]))
        self.assertIn("p24", read)
        self.assertEqual(48, len(read))

    def test_the_search_still_ends(self):
        order = [f"p{n}" for n in range(200)]
        cache = {}
        self.assertEqual(40, len(self.look(order, cache, set(order))))
        self.assertEqual([], self.look(order, cache, set(order)))

    def department(self, *answers):
        page = MagicMock(url="https://tenthcommerce.com/d/desktops/")
        page.goto.side_effect = answers
        page.locator.return_value.evaluate_all.return_value = [A, "https://tenthcommerce.com/about/"]
        with patch.object(commerce.time, "sleep"), patch("builtins.print") as said:
            return commerce.department_links(page, "/d/desktops/"), page.goto.call_count, said

    def test_a_department_that_fails_once_is_read_again(self):
        links, calls, said = self.department(TimeoutError("slow"), None)
        self.assertEqual(([A], 2), (links, calls))
        said.assert_not_called()

    def test_a_department_that_stays_closed_is_reported(self):
        links, calls, said = self.department(TimeoutError("slow"), TimeoutError("slow"))
        self.assertEqual(([], 2), (links, calls))
        self.assertIn("::warning::TenthCommerce department /d/desktops/", said.call_args.args[0])

    def test_every_page_of_a_department_is_read(self):
        pages = {"/d/desktops/": [A, commerce.SITE + "/d/desktops/?page=2"],
                 "/d/desktops/?page=2": [A.replace("/p/", "/p/second-"), commerce.SITE + "/d/desktops/?page=1"]}
        page = MagicMock(url="https://tenthcommerce.com/d/desktops/")
        opened = []
        page.goto.side_effect = lambda url, **_: opened.append(url.removeprefix(commerce.SITE))
        page.locator.return_value.evaluate_all.side_effect = lambda _: pages[opened[-1]]
        self.assertEqual([A, A.replace("/p/", "/p/second-")], commerce.department_links(page, "/d/desktops/"))
        self.assertEqual(list(pages), opened)


class ThemeTests(unittest.TestCase):
    def test_each_day_has_three_different_themes_and_every_theme_rotates_through_every_slot(self):
        for offset in range(8):
            day = date(2026, 12, 13 + offset)
            self.assertEqual(3, len({theme_for(day, slot) for slot in SLOTS}))
        for slot in SLOTS:
            self.assertEqual(set(THEMES), {theme_for(date(2026, 12, 13 + n), slot) for n in range(4)})

    def test_every_theme_passes_the_editorial_check_in_both_formats(self):
        for theme in THEMES:
            for other in THEMES:
                if other == theme:
                    continue
                plan = {"brand": "tenthcommerce", "source": SOURCE,
                        "video": themed_cut(theme, SOURCE, "video", EXTRAS[theme]),
                        "short": themed_cut(other, SOURCE, "short", EXTRAS[other])}
                verify_brand_editorial(plan)

    def test_compare_names_both_devices_and_reads_both_listings(self):
        cut = themed_cut("compare", SOURCE, "video", EXTRAS["compare"])
        spoken = " ".join(b["narration"] for b in cut["beats"])
        self.assertIn("Dell Pro 14 Plus Notebook", spoken)
        self.assertIn("step-up option", spoken)
        self.assertIn("Intel Core Ultra 7 268V", spoken)
        self.assertEqual({A, B}, {b["evidence"]["url"] for b in cut["beats"]})
        self.assertIn(" vs ", cut["title"])

    def test_a_short_makes_one_point_and_fits_half_a_minute(self):
        for theme in THEMES:
            cut = themed_cut(theme, SOURCE, "short", EXTRAS[theme])
            words = len(" ".join(b["narration"] for b in cut["beats"]).split())
            self.assertLessEqual(words, 78, theme)
            self.assertGreaterEqual(words, 34, theme)
            self.assertLessEqual(len(cut["beats"]), 3, theme)

    def test_a_short_comparison_talks_about_the_spec_that_differs(self):
        same = {**SOURCE["facts"][1]}
        rival = {**RIVAL, "facts": [dict(SOURCE["facts"][0]), {**same, "value": "16 GB"}], "label": "spend less"}
        spoken = " ".join(b["narration"] for b in themed_cut("compare", SOURCE, "short", {"rival": rival})["beats"])
        self.assertIn("Look at the memory first", spoken)
        self.assertIn("The second lists 16 GB", spoken)

    def test_pairings_visit_each_paired_listing_and_explain_its_role(self):
        cut = themed_cut("pairings", SOURCE, "video", EXTRAS["pairings"])
        urls = [b["evidence"]["url"] for b in cut["beats"]]
        self.assertIn(BAG, urls)
        self.assertIn(DOCK, urls)
        self.assertEqual(("a dock", role_of("Smart Dock SD25TB5")[1]), role_of("Smart Dock SD25TB5"))
        self.assertIn("a bag or case and a dock", cut["beats"][1]["narration"])

    def test_decoder_explains_specs_present_on_the_listing(self):
        terms = decodable(SOURCE["facts"])
        self.assertEqual(["Processor", "Memory", "Storage"], [t["label"] for t in terms])
        cut = themed_cut("decoder", SOURCE, "short", {})
        self.assertIn("V series", cut["beats"][1]["narration"])

    def test_walk_has_one_stop_per_beat_with_a_hold_long_enough_to_narrate(self):
        cut = themed_cut("pairings", SOURCE, "short", EXTRAS["pairings"])
        stops = walk_of(cut)
        self.assertEqual([b["action"] for b in cut["beats"]], [s["id"] for s in stops])
        self.assertEqual(len(stops), len({s["id"] for s in stops}))
        self.assertTrue(all(s["hold"] >= len(b["narration"].split()) / 2.6 for s, b in zip(stops, cut["beats"])))

    def test_single_source_review_plan_still_works(self):
        plan = review_plan(SOURCE)
        verify_brand_editorial(plan)
        self.assertNotEqual(plan["short"]["title"], plan["video"]["title"])
        self.assertNotIn("we tested", str(plan).lower())


class CommerceTests(unittest.TestCase):
    def test_identity_condition_and_warranty_are_not_technical_specs(self):
        with self.assertRaisesRegex(ValueError, "three substantive"):
            extract_facts("Acer VN2595G AL22A Desktop PC", "New and sealed", "Brand Acer. MPN DT.R4ZEA.004. Standard warranty.")

    def test_visible_spec_definitions_and_product_heading_can_be_combined(self):
        title = "Dell Pro 16 Plus Notebook, Core Ultra 5 236V, 16GB RAM, 512GB SSD"
        facts = extract_facts(title, "", "", [("Processor", "Intel Core Ultra 5 236V"), ("Internal memory type", "LPDDR5X-SDRAM"), ("Storage media", "SSD")])
        self.assertEqual([(fact["value"], fact["evidence"]) for fact in facts], [
            ("Intel Core Ultra 5 236V", "Specifications"), ("16GB RAM", "Product title"), ("512GB SSD", "Product title"),
        ])

    def test_accepts_only_brand_exact_product_routes(self):
        self.assertEqual(product_url(FEATURED + "?campaign=example"), FEATURED)
        self.assertIsNone(product_url("https://tenthcommerce.com.example/p/test/"))
        self.assertIsNone(product_url("https://tenthcommerce.com/cart/"))
        self.assertIsNone(product_url("https://tenthcommerce.com/#products"))

    def test_captures_only_the_requested_formats(self):
        plan = {"video": themed_cut("compare", SOURCE, "video", EXTRAS["compare"]),
                "short": themed_cut("decoder", SOURCE, "short", {})}

        def capture(p, destination, *, kind):
            return {"verified": True, "footage": str(destination / "walk.webm"), "stills": [str(destination / "a.png")],
                    "frames": {b["action"]: {"start": i, "end": i + 1} for i, b in enumerate(p[kind]["beats"])}}

        with (patch("scripts.brand_video.commerce.select_commerce", return_value=plan),
              patch("scripts.brand_video.commerce.capture_commerce", side_effect=capture) as record):
            _, captures, _ = source_for("tenthcommerce", "2026-12-13", "", Path("c"), kinds=("short",))
        self.assertEqual(1, record.call_count)
        self.assertEqual(["short"], list(captures))
        self.assertEqual(len(plan["short"]["beats"]), len(captures["short"][1]))


if __name__ == "__main__":
    unittest.main()
