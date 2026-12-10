import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from .editorial import Scene, facts_from, make_metadata, plan_story, source_fingerprint, verify_plan
from .render import copy_for, video_chapters, write_captions
from .source import Story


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
            self.assertIn("Bay rail expansion", result["tags"])
            self.assertLessEqual(len(result["title"]), 100)
            self.assertLessEqual(len(result["description"].encode("utf-8")), 5000)
        self.assertIn("00:00 What happened", video["description"])
        self.assertNotIn("00:00 What happened", short["description"])

    def test_chapters_and_caption_cues_are_tied_to_scene_times(self):
        scenes = [
            (Scene("What happened", LEAD), 0, 12.5),
            (Scene("Key details", PARAGRAPHS[1]), 12.5, 24),
            (Scene("Wider context", PARAGRAPHS[2]), 24, 40),
        ]
        self.assertEqual([entry["start_seconds"] for entry in video_chapters(scenes, 40)], [0, 12, 24])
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
