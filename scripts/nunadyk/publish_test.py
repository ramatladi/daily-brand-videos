import io
import unittest
import urllib.error
from unittest import mock

from . import publish


def refusal(code):
    return urllib.error.HTTPError("https://example.org", code, "refused", {}, io.BytesIO())


class FetchTests(unittest.TestCase):
    def fetch(self, *answers):
        with mock.patch.object(publish.urllib.request, "urlopen", side_effect=answers) as opened, \
                mock.patch.object(publish.time, "sleep"):
            try:
                return publish.fetch("https://example.org"), opened.call_count
            except OSError as error:
                return error, opened.call_count

    def test_a_passing_server_fault_is_tried_again(self):
        self.assertEqual(self.fetch(refusal(503), io.BytesIO(b"{}")), (b"{}", 2))

    def test_a_missing_day_is_not_tried_again(self):
        error, calls = self.fetch(refusal(404))
        self.assertEqual((error.code, calls), (404, 1))

    def test_a_lasting_fault_still_fails(self):
        error, calls = self.fetch(*[refusal(503)] * 4)
        self.assertEqual((error.code, calls), (503, 4))


if __name__ == "__main__":
    unittest.main()
