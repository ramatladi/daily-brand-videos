import unittest
from unittest import mock

from . import demand as module
from .demand import Demand, SearchBoxUnavailable, headline, lead_with
from .editorial import editorial_cut
from .fresh import NothingNew
from .fresh_test import DAY, SHORTS, items  # noqa: F401  (shared fakes)
from .fresh import fresh_items

BOX = {
    "gregorian to ethiopian": ["gregorian to ethiopian calendar", "gregorian to ethiopian", "gregorian to ethiopian calendar converter"],
    "when to say i love you": ["when to say i love you", "when to say i love you in a relationship", "when to say i love you first"],
    "night walks": ["night walks", "night walks asmr", "night walks in tokyo"],
    "how to": ["how to basic", "how to train your dragon", "how to tie a tie"],
}


def box(query):
    return BOX.get(query, [])


class DemandTests(unittest.TestCase):
    def test_a_title_people_type_qualifies(self):
        self.assertEqual("gregorian to ethiopian", Demand(box)("Gregorian to Ethiopian in Three Steps | Contifield"))
        self.assertEqual("when to say i love you", Demand(box)("When to say I love you: timing, nerves and hearing it back"))

    def test_words_the_video_does_not_cover_do_not_count(self):
        """'calendar' is only an answer when the item is about the calendar."""
        calendar_only = lambda q: ["gregorian to ethiopian calendar"] * 3 if q == "gregorian to ethiopian" else []
        self.assertIsNone(Demand(calendar_only)("Gregorian to Ethiopian in Three Steps"))
        self.assertEqual("gregorian to ethiopian calendar",
                         Demand(calendar_only)("Gregorian to Ethiopian in Three Steps", "Ethiopian calendar"))

    def test_a_broad_beginning_is_not_a_match(self):
        self.assertIsNone(Demand(box)("Night walks and city lights with somebody new"))
        self.assertIsNone(Demand(box)("How to host a rooftop picnic for forty"))

    def test_a_different_question_is_not_answered(self):
        """25 Dec 2026 preview: an article on when Asr begins was about to be titled "How to Do the Asr Prayer"."""
        echo = lambda q: ["how to do the asr prayer", "asr prayer how many rakats", "how to pray asr prayer"]
        self.assertIsNone(Demand(echo)("One shadow or two: where the Asr prayer begins"))

    def test_a_game_name_alone_is_not_a_search_for_the_game(self):
        title = "Harbor City: driving deliveries and building a fortune in 3D"
        self.assertIsNone(Demand(lambda q: ["harbor city"] * 3, brand="Nuna Gaming")(title))
        self.assertIsNone(Demand(lambda q: ["how to play ball"] * 3, brand="Nuna Gaming")("How to play Ball Balance: rules, controls and tips"))
        self.assertEqual("harbor city game", Demand(lambda q: ["harbor city game"] * 3, brand="Nuna Gaming")(title))

    def test_wi_fi_and_wifi_are_one_word(self):
        echo = lambda q: ["how to make a wifi qr code", "how to make a wifi qr code on iphone", "how to get wifi qr code"]
        self.assertEqual("how to make a wifi qr code", Demand(echo)("How to make a Wi-Fi QR code"))
        self.assertIsNone(Demand(echo)("How to make a QR code menu"))

    def test_a_list_is_not_a_phrase(self):
        echo = lambda q: ["chair rail", "chair rail molding", "chair rail ideas"]
        self.assertIsNone(Demand(echo)("Chair, rail and mirror: getting on with stylists"))

    def test_one_week_does_not_answer_the_whole_year(self):
        echo = lambda q: ["public holidays in 2026", "public holidays 2026 south africa", "public holidays this week"]
        self.assertEqual("public holidays this week", Demand(echo)("Public holidays this week: 9–15 November 2026"))

    def test_the_brand_is_not_a_search(self):
        echo = lambda q: ["nuna gaming orbit snap", "nuna gaming", "nuna gaming games"]
        self.assertIsNone(Demand(echo, brand="Nuna Gaming")("Play Orbit Snap on Nuna Gaming"))

    def test_an_unreadable_search_box_stops_the_run(self):
        with mock.patch.object(module.urllib.request, "urlopen", side_effect=OSError("blocked")), \
                mock.patch.object(module.time, "sleep"), self.assertRaises(SearchBoxUnavailable):
            Demand()("Gregorian to Ethiopian")

    def test_the_short_is_named_after_the_search(self):
        def cut(title):
            return editorial_cut("mutualchapter", title, "s", "https://mutualchapter.com/dating-tips/x/", "a", "b",
                                 [{"narration": "x"}, {"narration": "y", "heading": "Look after your hair"}], ["t"], details=("d",))
        plan = {"source": {"title": "When to say I love you: timing and nerves"}, "video": cut("When to say I love you: timing and nerves"),
                "short": {**cut("When to say I love you"), "auto_title": True}}
        lead_with(plan, "when to say i love you", "MutualChapter")
        self.assertEqual("When to Say I Love You | MutualChapter", plan["short"]["title"])
        self.assertEqual("when to say i love you", plan["video"]["tags"][0])
        plan["source"]["title"] = "Irons, lacquer and long show days: skin and hair care for Poland's working models"
        plan["short"]["auto_title"] = True
        lead_with(plan, "skin and hair care in winter", "MutualChapter")
        self.assertEqual("Skin and hair care for Poland's working models | MutualChapter", plan["short"]["title"])
        self.assertEqual("Convert SRT to VTT", headline("convert srt to vtt", "How to convert SRT files to VTT"))

    def test_demos_nobody_searches_for_are_not_used(self):
        demand = Demand(lambda query: [])

        def none(taken, wanted):
            raise ValueError("no guide with a real search")

        with self.assertRaises(NothingNew):
            fresh_items("nunagaming", DAY, ["short"], {"urls": [], "titles": []}, module_path(), guide_plan=none, demand=demand,
                        demo_source=lambda *_: self.fail("a refused demo was captured"), guide_capture=lambda *_: None)
        self.assertTrue(demand.refused)


def module_path():
    from pathlib import Path
    return Path("x")


if __name__ == "__main__":
    unittest.main()
