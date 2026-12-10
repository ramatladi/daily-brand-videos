import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from .editorial import (READ_FULL_REPORT, REPORT_WORD_BUDGET, Scene, facts_from, make_metadata, plan_story, source_fingerprint,
                        verify_plan, with_briefing, words)
from .render import copy_for, read_daily_review, select_issue, video_chapters, write_captions
from .source import EDITION_NAMES, Story, edition_url


HEADLINE = "Bay rail expansion wins state funding after council vote"
LEAD = (
    "The Bay rail expansion won state funding on Tuesday when the transport council "
    "approved a three-year construction plan."
)
PARAGRAPHS = [
    LEAD,
    "The approved plan includes two stations serving districts that have never had passenger rail service.",
    "Transport officials said contractors must publish noise and traffic plans before excavation begins in residential areas.",
    "The regional agency previously shared design costs with the city and separately agreed to fund maintenance of the line.",
    "Public safety inspections will begin next spring according to the timetable published by the transport council on Tuesday.",
    "A spokesperson said the operator will offer reduced fares for students during the initial year of service.",
]
STORY = Story(
    "a1b2c3d4e5f60708", "US", "en", HEADLINE, LEAD, PARAGRAPHS,
    "https://globalnewsflix.com/media/bay-rail.jpg", "Photo: Bay Press",
    "https://globalnewsflix.com/a/a1b2c3d4e5f60708/bay-rail-expansion",
    ["https://example.org/council/vote"],
)
ISSUE_DATE = date(2026, 12, 10)
ISSUE_TIME = datetime(2026, 12, 9, 22, 30, tzinfo=timezone.utc)


def approved_script(story):
    return {"version": 1, "date": ISSUE_DATE.isoformat(), "edition": story.country, "article_id": story.id,
            "review_status": "approved", "source_content_sha256": source_fingerprint(story),
            "title": HEADLINE, "synopsis": LEAD, "paragraphs": PARAGRAPHS}


def write_review(root, record):
    folder = root / ISSUE_DATE.isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{record['edition']}.json").write_text(json.dumps(record), encoding="utf-8")


class EditorialTest(unittest.TestCase):
    def test_story_uses_actual_distinct_reporting(self):
        plans = plan_story(LEAD, PARAGRAPHS)
        counts = verify_plan(plans)
        self.assertGreaterEqual(counts["video"] - counts["short"], 25)
        long_narration = [scene.narration for scene in plans["video"]]
        self.assertEqual(long_narration.count(LEAD), 1)
        self.assertNotIn(HEADLINE, long_narration)
        self.assertTrue(set(long_narration) <= set(PARAGRAPHS))
        self.assertGreaterEqual(len({scene.section for scene in plans["video"]}), 3)

    def test_thin_or_boilerplate_copy_is_held(self):
        plans = plan_story(LEAD, [LEAD, "Read more about the complete report on our website."])
        with self.assertRaisesRegex(ValueError, "distinct reporting"):
            verify_plan(plans)
        self.assertEqual(
            facts_from(["Dr. Lane briefed the U.S. Transport Council about planned construction."]),
            ["Dr. Lane briefed the U.S. Transport Council about planned construction."],
        )

    def test_machine_translation_is_a_draft_until_reviewed(self):
        localized = replace(STORY, country="DE", language="de")
        translation = {"article_id": localized.id, "edition": "DE", "title": HEADLINE,
                       "synopsis": LEAD, "paragraphs": PARAGRAPHS,
                       "machine_translation": {"model": "example"}, "review_status": "required"}
        with self.assertRaisesRegex(ValueError, "editorial approval"):
            copy_for(localized, translation)
        translation["review_status"] = "approved"
        translation["source_content_sha256"] = source_fingerprint(localized)
        self.assertEqual(copy_for(localized, translation), (HEADLINE, LEAD, PARAGRAPHS))
        with self.assertRaisesRegex(ValueError, "corrected source article"):
            copy_for(replace(localized, synopsis="The report has a correction."), translation)

    def test_source_fingerprint_changes_when_the_report_is_corrected(self):
        changed = replace(STORY, paragraphs=STORY.paragraphs + ["The council corrected the date."])
        self.assertEqual(source_fingerprint(STORY), source_fingerprint(replace(STORY)))
        self.assertNotEqual(source_fingerprint(STORY), source_fingerprint(changed))

    def test_manual_translation_needs_approval_and_an_exact_fingerprint(self):
        localized = replace(STORY, country="DE", language="de")
        review = approved_script(localized)
        del review["review_status"]
        with self.assertRaisesRegex(ValueError, "editorial approval"):
            copy_for(localized, review)
        review["review_status"] = "approved"
        del review["source_content_sha256"]
        with self.assertRaisesRegex(ValueError, "exact fingerprint"):
            copy_for(localized, review)

    def test_scheduled_translation_uses_the_johannesburg_issue_date(self):
        localized = replace(STORY, country="DE", language="de")
        record = approved_script(localized)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "reviewed-editions"
            write_review(root, record)
            with patch("scripts.edition_video.render.get_story_by_id", return_value=localized) as original, \
                    patch("scripts.edition_video.render.iter_stories") as candidates:
                self.assertEqual((localized, record), select_issue("DE", now=ISSUE_TIME, review_root=root))
        original.assert_called_once_with("DE", localized.id, now=ISSUE_TIME)
        candidates.assert_not_called()

    def test_corrected_review_yields_to_current_english_reporting_in_the_same_edition(self):
        localized = replace(STORY, country="DE", language="de")
        next_english = replace(STORY, country="DE", id="e" * 16, language="en-GB")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "reviewed-editions"
            write_review(root, approved_script(localized))
            with patch("scripts.edition_video.render.get_story_by_id",
                       return_value=replace(localized, synopsis="Corrected report.")), \
                    patch("scripts.edition_video.render.iter_stories", return_value=iter([next_english])) as candidates, \
                    redirect_stderr(io.StringIO()) as output:
                self.assertEqual((next_english, None), select_issue("DE", now=ISSUE_TIME, review_root=root))
        candidates.assert_called_once_with("DE", now=ISSUE_TIME, language="en")
        self.assertIn("corrected source article", output.getvalue())

    def test_resumed_article_cannot_be_replaced_by_a_new_daily_review(self):
        pinned = replace(STORY, country="DE", language="de")
        newer = replace(pinned, id="e" * 16)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "reviewed-editions"
            write_review(root, approved_script(newer))
            with patch("scripts.edition_video.render.get_story_by_id", return_value=pinned) as original, \
                    patch("scripts.edition_video.render.iter_stories") as candidates:
                with self.assertRaisesRegex(ValueError, f"needs an English script for article {pinned.id}"):
                    select_issue("DE", article_id=pinned.id, now=ISSUE_TIME, review_root=root)
        original.assert_called_once_with("DE", pinned.id, now=ISSUE_TIME)
        candidates.assert_not_called()

    def test_review_file_rejects_wrong_version_and_path_escape(self):
        localized = replace(STORY, country="DE", language="de")
        record = approved_script(localized)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "reviewed-editions"
            write_review(root, {**record, "version": 2})
            with self.assertRaisesRegex(ValueError, "version 1"):
                read_daily_review("DE", ISSUE_DATE, root)
            review_path = root / ISSUE_DATE.isoformat() / "DE.json"
            review_path.unlink()
            outside = Path(temp) / "outside.json"
            outside.write_text(json.dumps(record), encoding="utf-8")
            review_path.symlink_to(outside)
            with self.assertRaisesRegex(ValueError, "inside reviewed-editions"):
                read_daily_review("DE", ISSUE_DATE, root)

    def test_metadata_leads_with_the_topic_and_preserves_provenance(self):
        plans = plan_story(LEAD, PARAGRAPHS)
        chapter = {"start_seconds": 0, "title": "What happened"}
        video = make_metadata(STORY, "United States", HEADLINE, plans["video"], "video", [chapter])
        short = make_metadata(STORY, "United States", HEADLINE, plans["short"], "short", [])
        self.assertNotEqual(video["title"], short["title"])
        self.assertNotEqual(video["description"], short["description"])
        for result in (video, short):
            self.assertTrue(result["title"].startswith("Bay rail expansion"))
            self.assertTrue(result["description"].startswith(LEAD))
            self.assertIn(STORY.canonical, result["description"])
            self.assertIn(STORY.credit, result["description"])
            self.assertIn(STORY.sources[0], result["description"])
            self.assertIn(edition_url("US"), result["description"].splitlines())
            self.assertIn("Bay rail expansion", result["tags"])
            self.assertLessEqual(len(result["title"]), 100)
            self.assertLessEqual(len(result["description"].encode("utf-8")), 5000)
        self.assertIn("00:00 What happened", video["description"])
        self.assertNotIn("00:00 What happened", short["description"])

    def test_all_editions_receive_spoken_bookends_and_full_links(self):
        for country, edition in EDITION_NAMES.items():
            with self.subTest(country=country):
                story = replace(STORY, country=country)
                landing = edition_url(country)
                plans = plan_story(LEAD, PARAGRAPHS, edition=edition)
                verify_plan(plans)
                for kind, facts in plans.items():
                    scenes = with_briefing(facts, edition, kind, landing)
                    self.assertIn("briefing from Global Newsflix", scenes[0].narration)
                    self.assertTrue(scenes[0].narration.endswith(LEAD))
                    self.assertEqual(scenes[0].on_screen, LEAD)
                    self.assertEqual(scenes[-1].section, READ_FULL_REPORT)
                    self.assertEqual(scenes[-1].on_screen, landing)
                    self.assertIn("full report", scenes[-1].narration)
                    if kind == "short":
                        self.assertIn("Global Newsflix dot com", scenes[-1].narration)
                        self.assertLessEqual(sum(len(words(scene.narration)) for scene in scenes), REPORT_WORD_BUDGET[kind])
                    metadata = make_metadata(story, edition, HEADLINE, facts, kind, [])
                    self.assertIn(landing, metadata["description"].splitlines())
                    self.assertIn(story.canonical, metadata["description"].splitlines())

    def test_reference_links_are_neither_clipped_nor_displaced_by_an_oversized_link(self):
        source = "https://example.org/news/article?id=be1c&utm_source=report"
        story = replace(STORY, sources=["https://example.org/arti...", "https://example.org/broken link",
                                        "https://example.org/" + "a" * 5000, source])
        facts = plan_story(LEAD, PARAGRAPHS)["video"]
        description = make_metadata(story, "United States", HEADLINE, facts, "video", [])["description"]
        self.assertIn(source, description.splitlines())
        self.assertNotIn("https://example.org/arti...", description)
        self.assertNotIn("https://example.org/broken link", description)
        self.assertLessEqual(len(description.encode("utf-8")), 5000)

    def test_chapters_and_caption_cues_are_tied_to_scene_times(self):
        scenes = [
            (Scene("What happened", LEAD), 0, 12.5),
            (Scene("Key details", PARAGRAPHS[1]), 12.5, 24),
            (Scene("Wider context", PARAGRAPHS[2]), 24, 40),
        ]
        self.assertEqual([entry["start_seconds"] for entry in video_chapters(scenes, 40)], [0, 12, 24])
        with_closing = [*scenes, (Scene(READ_FULL_REPORT, "Read more on Global Newsflix."), 40, 43)]
        self.assertEqual(video_chapters(with_closing, 43), video_chapters(scenes, 40))
        self.assertEqual(video_chapters(scenes, 31), [])
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "captions.srt"
            write_captions(path, scenes)
            text = path.read_text(encoding="utf-8")
        self.assertIn("00:00:00,000 -->", text)
        self.assertIn(" --> 00:00:40,000", text)
        for cue in text.strip().split("\n\n"):
            lines = cue.splitlines()[2:]
            self.assertLessEqual(len(lines), 2)
            self.assertTrue(all(len(line) <= 42 for line in lines))


if __name__ == "__main__":
    unittest.main()
