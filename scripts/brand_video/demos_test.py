import array
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import wave

from PIL import Image

from .contifield_extra import EXTRA_CAPTURES
from .demos import DemoError, run_offering, wav_evidence
from .demos_catalog import CATALOG, ROTATION, select_demo
from .editorial import verify_brand_editorial
from .preview import SAFE_AREA, framing_card, render_cut
from scripts.edition_video.publish import MEDIA_DURATION_LIMITS
from scripts.edition_video.render import SIZES


class DemoPlanTest(unittest.TestCase):
    def test_rotation_visits_only_each_brands_verified_offerings(self):
        for brand, offerings in ROTATION.items():
            plans = [select_demo(brand, f"2026-12-{10 + n}") for n in range(len(offerings))]
            self.assertEqual(tuple(p["offering"] for p in plans), offerings)
            for plan in plans:
                verify_brand_editorial(plan)
                self.assertFalse(plan["qa"]["capture_verified"])
                self.assertIsNone(plan["source"]["image"])
                self.assertNotEqual(plan["video"]["beats"], plan["short"]["beats"])
                for name in ("video", "short"):
                    self.assertLessEqual(len(plan[name]["title"]), 100)
                    self.assertIn(plan["source"]["url"], plan[name]["description"].splitlines())

    def test_does_not_publish_truncated_primary_or_secondary_links(self):
        for broken in ("https://contifield.com/prayer-times/calcul...", "https://contifield.com/prayer-times/…"):
            plan = select_demo("contifield", "2026-12-10", offering="prayer-calculator")
            plan["video"]["description"] += "\n\nFollow the incomplete link\n" + broken
            with self.assertRaisesRegex(ValueError, "complete offering link"):
                verify_brand_editorial(plan)
        plan = select_demo("contifield", "2026-12-10", offering="prayer-calculator")
        plan["short"]["description"] = plan["short"]["description"].replace("\nhttps://", " https://")
        with self.assertRaisesRegex(ValueError, "complete offering link"):
            verify_brand_editorial(plan)

    def test_reject_cross_brand_offering(self):
        with self.assertRaises(ValueError):
            select_demo("nunagaming", "2026-12-10", offering="audio-studio")

    def test_contifield_file_offerings_use_their_capture_adapters(self):
        day = date(2026, 12, 10)
        page, proof = object(), object()
        for offering in ("jsonl-to-csv", "json-flatten", "csv-delimiter-converter"):
            with self.subTest(offering=offering):
                plan = select_demo("contifield", day, offering=offering)
                self.assertEqual(plan["source"]["url"], f"https://contifield.com/tools/{offering}")
                result = {"verified_download": offering}
                capture = Mock(return_value=result)
                with patch.dict(EXTRA_CAPTURES, {offering: capture}):
                    self.assertIs(run_offering(page, proof, plan), result)
                capture.assert_called_once_with(page, proof, day)

    def test_changing_one_plans_beats_does_not_contaminate_the_next(self):
        plan = select_demo("nunagaming", "2026-12-10")
        plan["video"]["beats"][0]["narration"] = "external change"
        next_plan = select_demo("nunagaming", "2026-12-10")
        self.assertNotEqual(next_plan["video"]["beats"][0]["narration"], "external change")


class AudioEvidenceTest(unittest.TestCase):
    def test_silent_wav_cannot_pass_as_generated_speech(self):
        with TemporaryDirectory() as folder:
            sample = Path(folder) / "example.wav"
            with wave.open(str(sample), "wb") as stream:
                stream.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                stream.writeframes(b"\0" * 16000)
            with self.assertRaisesRegex(DemoError, "silent"):
                wav_evidence(sample)

    def test_wav_with_usable_samples_returns_evidence(self):
        with TemporaryDirectory() as folder:
            sample = Path(folder) / "example.wav"
            with wave.open(str(sample), "wb") as stream:
                stream.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                stream.writeframes(array.array("h", [1000, -1000] * 4000).tobytes())
            self.assertEqual(wav_evidence(sample), {"output_format": "WAV", "sample_rate": 8000, "audio_seconds": 1.0})


class BrandRenderTest(unittest.TestCase):
    def test_intro_and_closing_stay_inside_each_players_safe_area(self):
        plan = select_demo("contifield", "2026-12-10", offering="prayer-calculator")
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "card.png"
            for kind, size in SIZES.items():
                left, top, right, bottom = SAFE_AREA[kind]
                for heading in (plan[kind]["title"], plan[kind]["framing"]["action"]):
                    framing_card(path, size, kind, "Contifield", heading, "contifield.com")
                    with Image.open(path) as card:
                        self.assertEqual(size, card.size)
                        x1, y1, x2, y2 = card.getchannel("A").getbbox()
                        self.assertTrue(left <= x1 < x2 <= right and top <= y1 < y2 <= bottom)

    def test_overlong_narration_is_rejected_before_encoding(self):
        plan = select_demo("contifield", "2026-12-10", offering="prayer-calculator")
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            hero = folder / "still.png"
            Image.new("RGB", (120, 120)).save(hero)
            for kind, limit in MEDIA_DURATION_LIMITS.items():
                cut = plan[kind]
                with patch("scripts.brand_video.preview.command") as encode:
                    with self.assertRaisesRegex(ValueError, f"within {limit} seconds"):
                        render_cut(cut, kind, (None, [None] * len(cut["beats"]), hero), folder / kind,
                                   lambda _line, _path: limit + 1, source_url=plan["source"]["url"])
                    encode.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class RotationSkipsPostedTest(unittest.TestCase):
    def test_finished_cycle_moves_to_an_unposted_offering(self):
        from .demos_catalog import CATALOG, ROTATION
        posted = [cut["title"] for name in ROTATION["contifield"][:6] for cut in CATALOG[name][2]]
        plan = select_demo("contifield", "2026-12-19", used_titles=posted)
        self.assertIn(plan["offering"], ROTATION["contifield"][6:])   # any of the ones not posted yet

    def test_everything_posted_keeps_todays_position(self):
        from .demos_catalog import CATALOG, ROTATION
        posted = [cut["title"] + " #shorts" for name in ROTATION["nunagaming"] for cut in CATALOG[name][2]]
        self.assertEqual(select_demo("nunagaming", "2026-12-18", used_titles=posted)["offering"],
                         select_demo("nunagaming", "2026-12-18")["offering"])

    def test_new_subtitle_offerings_pass_the_editorial_check(self):
        from .contifield_extra import SRT_SOURCE, _srt_cues
        from .editorial import verify_brand_editorial
        for offering in ("srt-to-vtt", "subtitle-time-shift", "vtt-to-srt", "subtitle-earlier", "semicolon-to-comma",
                         "csv-to-tsv"):
            with self.subTest(offering=offering):
                verify_brand_editorial(select_demo("contifield", "2026-12-18", offering=offering))
        self.assertEqual(len(_srt_cues(SRT_SOURCE)), 3)
        vtt = "WEBVTT\n\n" + SRT_SOURCE.replace(",", ".")
        self.assertEqual(_srt_cues(vtt, vtt=True), _srt_cues(SRT_SOURCE))

    def test_nuna_puzzle_titles_answer_real_searches(self):
        """27 Dec 2026 to 1 Jan 2027: both solved puzzles were ready, but their titles matched nothing people type."""
        from scripts.v3.quality import title_faults

        from .demand import Demand
        from .fresh import searched
        # what YouTube's search box offered on 2 Jan 2027 (Guide check workflow)
        offered = {"tower of hanoi": ["tower of hanoi game", "tower of hanoi game tutorial", "tower of hanoi puzzle", "tower of hanoi contest"],
                   "wolf goat cabbage": ["wolf goat cabbage riddle", "wolf goat cabbage puzzle", "wolf goat cabbage game", "wolf goat cabbage"]}
        demand = Demand(lambda query: offered.get(query, []), brand="Nuna Gaming")
        puzzles = ["towers-of-hanoi", "wolf-goat-cabbage"]
        self.assertEqual(puzzles, searched(puzzles, ("short", "video"), demand))
        self.assertIsNone(demand("The goat is the key | Wolf Goat Cabbage on Nuna Gaming"))
        for name in puzzles:
            for made in CATALOG[name][2]:
                self.assertEqual([], title_faults(made["title"]))

    def test_a_game_is_looked_up_before_it_is_opened(self):
        """2 Jan 2027: the shelf shows 20 of 112 games, so the puzzles' links were not on the page and no demo could be recorded."""
        from .nuna_extra import shelf_link
        page, shown = Mock(), []
        page.get_by_role.side_effect = lambda role, name, exact: {
            "searchbox": Mock(fill=shown.append), "link": Mock(wait_for=lambda **_: self.assertEqual(["Towers of Hanoi"], shown), label=name)}[role]
        self.assertEqual("Play Towers of Hanoi", shelf_link(page, "Towers of Hanoi").label)

    def test_nuna_puzzles_record_every_scene_their_plan_needs(self):
        """Neither puzzle was ever posted: the plan's last line needs a "verification" scene that the recording never made."""
        import inspect

        from . import nuna_extra
        for name, capture in nuna_extra.CAPTURES.items():
            code = inspect.getsource(nuna_extra._open_puzzle) + inspect.getsource(capture)
            needed = {beat["evidence"] for made in CATALOG[name][2] for beat in made["beats"]}
            self.assertEqual([], [scene for scene in needed if f'proof.frame("{scene}"' not in code])

    def test_new_nuna_puzzles_pass_the_editorial_check_and_solve(self):
        from .editorial import verify_brand_editorial
        from .nuna_extra import FERRY_PLAN, hanoi_moves, parse_pegs
        for offering in ("towers-of-hanoi", "wolf-goat-cabbage"):
            with self.subTest(offering=offering):
                verify_brand_editorial(select_demo("nunagaming", "2026-12-18", offering=offering))
        pegs = [[4, 3, 2, 1], [], []]
        for source, target in hanoi_moves(4):
            disk = pegs[source - 1].pop()
            self.assertTrue(not pegs[target - 1] or pegs[target - 1][-1] > disk)
            pegs[target - 1].append(disk)
        self.assertEqual((pegs, len(hanoi_moves(4))), ([[], [], [4, 3, 2, 1]], 15))
        self.assertEqual(parse_pegs("Move it. Peg 1 bottom to top 4, 3, 2, 1; Peg 2 bottom to top empty; "
                                    "Peg 3 bottom to top empty. Selected source 0"), [[4, 3, 2, 1], [], []])
        side = [0, 0, 0, 0]
        for key, _label in FERRY_PLAN:
            passenger = int(key)
            self.assertTrue(passenger == 0 or side[passenger] == side[0])
            side[0] = 1 - side[0]
            if passenger:
                side[passenger] = 1 - side[passenger]
            self.assertFalse((side[1] == side[2] != side[0]) or (side[2] == side[3] != side[0]))
        self.assertEqual(side, [1, 1, 1, 1])
