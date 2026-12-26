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


class ThumbnailTests(unittest.TestCase):
    def run_quietly(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return publish.thumbnails(*args), out.getvalue()

    def test_only_a_channel_youtube_calls_unverified_is_skipped(self):
        for state, takes in (("allowed", True), ("longUploadsUnspecified", True), ("eligible", False), ("disallowed", False)):
            self.assertEqual(takes, publish.takes_thumbnails({"status": {"longUploadsStatus": state}}), state)
        self.assertTrue(publish.takes_thumbnails({"id": "x"}))   # nothing said: try, as before

    def test_an_unverified_channel_spends_no_quota_and_says_so(self):
        api = mock.Mock()
        states, log = self.run_quietly(api, "ZA", [("short", "a", Path("a.jpg")), ("video", "b", Path("b.jpg"))], False)
        self.assertEqual({"short": "needs phone verification", "video": "needs phone verification"}, states)
        self.assertEqual([], api.mock_calls)
        self.assertIn('V3_THUMBNAILS {"channel": "ZA"', log)

    def test_a_short_waits_for_processing_and_a_video_does_not(self):
        order = []
        with mock.patch.object(publish, "processed", side_effect=lambda api, video: order.append("wait " + video) or video == "a"), \
                mock.patch.object(publish, "set_thumbnail", side_effect=lambda api, video, path: order.append("set " + video) or "set"):
            states, _ = self.run_quietly(None, "GB", [("short", "a", None), ("video", "b", None)], True)
            late, _ = self.run_quietly(None, "GB", [("short", "c", None)], True)
        self.assertEqual({"short": "set", "video": "set"}, states)
        self.assertEqual({"short": "not processed in time"}, late)
        self.assertEqual(["wait a", "set a", "set b", "wait c"], order)

    def test_a_refusal_is_told_apart_from_a_fault_and_never_raises(self):
        with tempfile.TemporaryDirectory() as folder:
            photo = Path(folder) / "t.jpg"
            photo.write_bytes(b"x")
            for error, state in (("The authenticated user doesn't have permissions to upload and set custom video thumbnails.", "refused"),
                                 ("500", "failed")):
                api = mock.Mock()
                api.thumbnails().set().execute.side_effect = RuntimeError(error)
                with mock.patch.dict("sys.modules", {"googleapiclient": mock.Mock(), "googleapiclient.http": mock.Mock()}):
                    states, _ = self.run_quietly(api, "GB", [("video", "b", photo)], True)
                self.assertEqual({"video": state}, states)


if __name__ == "__main__":
    unittest.main()
