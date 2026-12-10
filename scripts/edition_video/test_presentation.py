import base64
import json
import tempfile
import unittest
from pathlib import Path

from .presentation import (PRESENTATION_LIMIT, build_presentation, presentation_name,
                           read_presentation, restore_presentation, verify_receipts)
from .publish import FORMATS


DAY = "2026-12-10"
EDITION = "GB"
ARTICLE = "a13b6e5fa0bde021"
ARTICLE_URL = f"https://globalnewsflix.com/a/{ARTICLE}/the-budget"
SOURCE_SHA = "1" * 64
PHOTO_SHA = "2" * 64
LEGACY_LABELS = {
    "video": "gnf-package-sha256:76286c8ae3b3f4a6bb589b96f31cff8286332b875176be416b3551c4d6e2cda6",
    "short": "gnf-package-sha256:5d9115e9c0d9f426174e383438e75eb8aecac6f0f428998e519c72be356d3d29",
}


class PresentationTests(unittest.TestCase):
    def setUp(self):
        self.source = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.manifest = {"edition": EDITION, "article_id": ARTICLE, "article_url": ARTICLE_URL,
                         "image_url": "https://globalnewsflix.com/media/reported-photo.jpg",
                         "image_credit": "Photograph: André Martin", "source_content_sha256": SOURCE_SHA,
                         "editorial": {"photo_sha256": PHOTO_SHA}, "metadata": {kind: {
                             "title": f"Council passes the budget | {kind}",
                             "description": f"A £100 million budget. Full report at {ARTICLE_URL}",
                             "tags": ["council budget"]} for kind in FORMATS}}
        self.manifest_bytes = (json.dumps(self.manifest, ensure_ascii=False, indent=3) + "\r\n").encode()
        (self.source / "manifest.json").write_bytes(self.manifest_bytes)
        for kind in FORMATS:
            cut = self.source / kind
            cut.mkdir()
            (cut / "thumbnail.jpg").write_bytes(b"\xff\xd8" + kind.encode() + b"\xff\xd9")
            (cut / "video.mp4").write_bytes(f"Approved {kind} fixture".encode())
            (cut / "captions.srt").write_bytes(f"1\r\n00:00:00,000 --> 00:00:02,000\r\n{kind} narration\r\n".encode())
        self.payload = build_presentation(self.source, day=DAY, edition=EDITION)
        self.presentation = read_presentation(self.payload, day=DAY, edition=EDITION, article_id=ARTICLE)
        self.tickets = {kind: {"id": index, "day": DAY, "name": cut.name, "size": cut.size,
                               "digest": cut.digest, "label": cut.label}
                        for index, (kind, cut) in enumerate(self.presentation.cuts.items(), start=1)}

    def test_round_trip_preserves_the_original_files_and_label(self):
        self.assertEqual("globalnewsflix-gb-publish-presentation.json", presentation_name(EDITION))
        self.assertEqual(self.payload, build_presentation(self.source, day=DAY, edition=EDITION))
        self.assertEqual(self.manifest_bytes, self.presentation.manifest)
        self.assertEqual(self.presentation, read_presentation(self.payload, day=DAY, edition=EDITION,
                                                              digest=self.presentation.digest))
        self.assertEqual(LEGACY_LABELS, {kind: cut.label for kind, cut in self.presentation.cuts.items()})
        output = self.source / "restored"
        restore_presentation(self.presentation, output)
        self.assertEqual(self.manifest_bytes, (output / "manifest.json").read_bytes())
        for kind in FORMATS:
            for name in ("thumbnail.jpg", "captions.srt"):
                self.assertEqual((self.source / kind / name).read_bytes(), (output / kind / name).read_bytes())
            self.assertFalse((output / kind / "video.mp4").exists())
        verify_receipts(self.presentation, self.tickets)

    def test_holds_a_different_route_or_release_digest(self):
        with self.assertRaisesRegex(ValueError, "edition, date or version"):
            read_presentation(self.payload, day=DAY, edition="US")
        with self.assertRaisesRegex(ValueError, "edition, date or version"):
            read_presentation(self.payload, day="2026-12-11", edition=EDITION)
        with self.assertRaisesRegex(ValueError, "original staged article"):
            read_presentation(self.payload, day=DAY, edition=EDITION, article_id="b" * 16)
        with self.assertRaisesRegex(ValueError, "SHA-256 receipt"):
            read_presentation(self.payload, day=DAY, edition=EDITION, digest="sha256:" + "0" * 64)

    def test_publication_receipt_binds_the_exact_verified_channel(self):
        channel = "UC" + "A" * 22
        payload = build_presentation(self.source, day=DAY, edition=EDITION, channel_id=channel)
        self.assertEqual(channel, read_presentation(payload, day=DAY, edition=EDITION, channel_id=channel).channel_id)
        for wrong in (None, "UC" + "B" * 22):
            with self.subTest(channel=wrong), self.assertRaisesRegex(ValueError, "verified edition channel ID"):
                read_presentation(payload, day=DAY, edition=EDITION, channel_id=wrong)

    def test_holds_a_mutated_file_or_editorial_copy(self):
        for key, data in (("thumbnail", b"\xff\xd8changed\xff\xd9"), ("captions", b"Changed narration")):
            with self.subTest(file=key):
                value = json.loads(self.payload)
                value["cuts"]["short"][key] = base64.b64encode(data).decode()
                with self.assertRaisesRegex(ValueError, "exact presentation"):
                    read_presentation(json.dumps(value).encode(), day=DAY, edition=EDITION)
        value = json.loads(self.payload)
        self.manifest["metadata"]["video"]["title"] = "Revised title"
        value["manifest"] = base64.b64encode(json.dumps(self.manifest).encode()).decode()
        with self.assertRaisesRegex(ValueError, "exact presentation"):
            read_presentation(json.dumps(value).encode(), day=DAY, edition=EDITION)

    def test_partial_receipts_only_work_when_caller_is_cleaning_up(self):
        with self.assertRaisesRegex(ValueError, "both cuts"):
            verify_receipts(self.presentation, {"short": self.tickets["short"]})
        verify_receipts(self.presentation, {"short": self.tickets["short"]}, require_complete=False)
        with self.assertRaisesRegex(ValueError, "GitHub short receipt"):
            verify_receipts(self.presentation, {"short": self.tickets["video"]}, require_complete=False)
        for field, value in (("digest", "sha256:" + "3" * 64), ("label", None), ("size", 1), ("day", "2026-12-09")):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "GitHub video receipt"):
                verify_receipts(self.presentation, {**self.tickets, "video": {**self.tickets["video"], field: value}})
        with self.assertRaisesRegex(ValueError, "distinct"):
            verify_receipts(self.presentation, {**self.tickets, "short": {**self.tickets["short"], "id": 1}})

    def test_rejects_ambiguous_and_unbounded_payloads(self):
        with self.assertRaisesRegex(ValueError, "bounded size"):
            read_presentation(b" " * (PRESENTATION_LIMIT + 1), day=DAY, edition=EDITION)
        ambiguous = self.payload.replace(b'"edition":"GB"', b'"edition":"US","edition":"GB"')
        with self.assertRaisesRegex(ValueError, "Duplicate presentation field"):
            read_presentation(ambiguous, day=DAY, edition=EDITION)
        value = json.loads(self.payload)
        value["cuts"]["video"]["captions"] = "???"
        with self.assertRaisesRegex(ValueError, "valid base64"):
            read_presentation(json.dumps(value).encode(), day=DAY, edition=EDITION)
