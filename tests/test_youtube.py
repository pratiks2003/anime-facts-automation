"""YouTube client: the Short's cover (thumbnails.set) and what happens when the channel is not verified."""

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

CREDS = {"YT_CLIENT_ID": "c", "YT_CLIENT_SECRET": "s", "YT_REFRESH_TOKEN": "r"}


class Resp(io.BytesIO):
    headers = {"Location": "https://upload/session"}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@mock.patch.dict(os.environ, CREDS)
class ThumbnailTests(unittest.TestCase):
    """Our designed cover must become the Short's thumbnail (thumbnails.set supports Shorts, docs 8 Dec 2026)."""

    def _opener(self, statuses, posts, fail=None):
        def opener(req, timeout=None):
            url = req.full_url
            if "/thumbnails/set" in url:
                posts.append((url, req.data, req.get_header("Content-type")))
                if fail:
                    raise fail
                return Resp(b'{"kind":"youtube#thumbnailSetResponse"}')
            if "processingDetails" in url:
                status = statuses.pop(0)
                return Resp(json.dumps({"items": [{"processingDetails": {"processingStatus": status}}]}).encode())
            return Resp(b'{"access_token":"tok"}')
        return opener

    def test_cover_is_set_after_processing_finishes(self):
        from integrations.youtube import set_thumbnail

        with tempfile.TemporaryDirectory() as tmp:
            cover = Path(tmp) / "c.jpg"
            cover.write_bytes(b"\xff\xd8jpegbytes")
            posts, waited = [], []
            out = set_thumbnail("vid1", cover, opener=self._opener(["processing", "succeeded"], posts),
                                sleeper=waited.append, wait=1)
        self.assertEqual(out, "set")
        self.assertEqual(len(posts), 1)
        self.assertIn("videoId=vid1", posts[0][0])
        self.assertEqual(posts[0][1], b"\xff\xd8jpegbytes", "the image is the raw body")
        self.assertEqual(posts[0][2], "image/jpeg")
        self.assertEqual(waited, [1], "waited once for processing, as the Shorts docs require")

    def test_an_unverified_channel_is_explained_not_crashed(self):
        import urllib.error

        from integrations.youtube import set_thumbnail

        with tempfile.TemporaryDirectory() as tmp:
            cover = Path(tmp) / "c.jpg"
            cover.write_bytes(b"x")
            err = urllib.error.HTTPError("u", 403, "Forbidden", {}, None)
            out = set_thumbnail("vid1", cover, opener=self._opener(["succeeded"], [], fail=err), sleeper=lambda s: None)
        self.assertIn("youtube.com/verify", out)

    def test_publishing_an_approved_reel_uses_the_cover_url(self):
        from integrations.youtube import set_thumbnail_from_url

        posts = []

        def opener(req, timeout=None):
            if req.full_url.endswith(".jpg"):
                return Resp(b"coverfromurl")
            return self._opener(["succeeded"], posts)(req, timeout)

        self.assertEqual(set_thumbnail_from_url("vid2", "https://x/c.jpg", opener=opener, sleeper=lambda s: None), "set")
        self.assertEqual(posts[0][1], b"coverfromurl")
