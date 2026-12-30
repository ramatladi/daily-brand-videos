import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.v3 import publish
from scripts.v3.publish import shortfall


class ShortfallTests(unittest.TestCase):
    def test_only_repeats_is_an_error_a_partial_run_a_warning_and_a_full_run_silent(self):
        both = {"short": {}, "video": {}}
        self.assertEqual("error", shortfall(both, {}, {"short": "'A' repeats x", "video": "'B' repeats y"})[0])
        level, message = shortfall(both, {"video": "u"}, {"short": "'A' repeats x"})
        self.assertEqual("warning", level)
        self.assertIn("'A' repeats x", message)
        self.assertIsNone(shortfall(both, {"video": "u", "short": "u"}, {}))

    def test_a_quiet_news_day_says_why(self):
        self.assertEqual(("warning", "Nothing uploaded: 1 illustrated story(ies), too few for a round-up"),
                         shortfall({"skipped": "1 illustrated story(ies), too few for a round-up"}, {}, {}))


class UploadTagTests(unittest.TestCase):
    def test_no_tag_carries_a_comma_and_the_marker_stays_last(self):
        """Glacier Models, 29 Dec 2026: the marker was lost, so the slot's second run uploaded another pair."""
        marker = "brand-v3-glaciermodels-20261229-morning-short"
        tags = publish.upload_tags(["line 2 me", "Glacier Models", "Line 2 to the studio, KTX to Busan", "glacier models", " , ", marker])
        self.assertEqual(["line 2 me", "Glacier Models", "Line 2 to the studio KTX to Busan", marker], tags)
        self.assertEqual(tags, publish.upload_tags(tags))


class ThumbnailTests(unittest.TestCase):
    def run_quietly(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return publish.thumbnails(*args), out.getvalue()

    def test_the_long_upload_status_is_only_a_hint(self):
        hint = lambda state: publish.feature_hint({"status": {"longUploadsStatus": state}})
        self.assertIn("phone verification", hint("eligible"))
        self.assertIn("feature restriction", hint("disallowed"))
        self.assertNotIn("phone", hint("disallowed"))
        self.assertIn("no signal", hint("allowed"))
        self.assertIn("no signal", publish.feature_hint({"id": "x"}))

    def test_a_real_refusal_is_recorded_and_the_second_try_saved(self):
        with mock.patch.object(publish, "set_thumbnail", return_value="refused") as tried, mock.patch.object(publish, "processed") as waited:
            states, log = self.run_quietly(None, "ZA", [("short", "a", None), ("video", "b", None)], "a hint")
        self.assertEqual({"video": "refused", "short": "skipped after refusal"}, states)
        self.assertEqual(1, tried.call_count)
        waited.assert_not_called()
        self.assertIn('"hint": "a hint"', log)

    def test_a_short_waits_for_processing_and_a_video_does_not(self):
        order = []
        with mock.patch.object(publish, "processed", side_effect=lambda api, video: order.append("wait " + video) or video == "a"), \
                mock.patch.object(publish, "set_thumbnail", side_effect=lambda api, video, path: order.append("set " + video) or "set"):
            states, _ = self.run_quietly(None, "GB", [("short", "a", None), ("video", "b", None)])
            late, _ = self.run_quietly(None, "GB", [("short", "c", None)])
        self.assertEqual({"short": "set", "video": "set"}, states)
        self.assertEqual({"short": "not processed in time"}, late)
        self.assertEqual(["set b", "wait a", "set a", "wait c"], order)

    def test_a_refusal_is_told_apart_from_a_fault_and_never_raises(self):
        with tempfile.TemporaryDirectory() as folder:
            photo = Path(folder) / "t.jpg"
            photo.write_bytes(b"x")
            for error, state in (("The authenticated user doesn't have permissions to upload and set custom video thumbnails.", "refused"),
                                 ("500", "failed")):
                api = mock.Mock()
                api.thumbnails().set().execute.side_effect = RuntimeError(error)
                with mock.patch.dict("sys.modules", {"googleapiclient": mock.Mock(), "googleapiclient.http": mock.Mock()}):
                    states, _ = self.run_quietly(api, "GB", [("video", "b", photo)])
                self.assertEqual({"video": state}, states)


if __name__ == "__main__":
    unittest.main()
