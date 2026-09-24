from __future__ import annotations

import importlib.util
import io
import unittest
import urllib.error
from email.message import Message
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "retrieve_hf_revision_file.py"
SPEC = importlib.util.spec_from_file_location("retrieve_hf_revision_file", SCRIPT)
retriever = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(retriever)


class Response:
    def __init__(self, payload: bytes, content_length: int | None = None):
        self.stream = io.BytesIO(payload)
        self.headers = Message()
        if content_length is not None:
            self.headers["Content-Length"] = str(content_length)
        self.headers["ETag"] = '"etag"'

    def read(self, size: int = -1) -> bytes:
        return self.stream.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class HfRevisionFileRetrievalTests(unittest.TestCase):
    def test_revision_bound_url_and_bounded_retrieval(self):
        revision = "a" * 40
        url = retriever.source_url("owner/repo", revision, "README.md")
        self.assertIn(revision, url)
        payload, headers, attempts = retriever.retrieve(
            url,
            10,
            1,
            1,
            0,
            0,
            opener=lambda *_args, **_kwargs: Response(b"card", 4),
        )
        self.assertEqual(payload, b"card")
        self.assertEqual(headers["etag"], '"etag"')
        self.assertEqual(attempts, 1)

    def test_declared_oversize_response_is_rejected_before_read(self):
        with self.assertRaisesRegex(ValueError, "declared response size"):
            retriever.retrieve(
                "https://example.test/file",
                10,
                1,
                1,
                0,
                0,
                opener=lambda *_args, **_kwargs: Response(b"", 11),
            )

    def test_streamed_oversize_response_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "response exceeds"):
            retriever.retrieve(
                "https://example.test/file",
                3,
                1,
                1,
                0,
                0,
                opener=lambda *_args, **_kwargs: Response(b"card"),
            )

    def test_permanent_denial_is_not_retried(self):
        calls = []

        def denied(*_args, **_kwargs):
            calls.append(1)
            raise urllib.error.HTTPError("url", 403, "denied", {}, None)

        with self.assertRaises(urllib.error.HTTPError) as raised:
            retriever.retrieve(
                "https://example.test/file",
                10,
                1,
                8,
                1,
                10,
                opener=denied,
                sleep_fn=lambda _: self.fail("slept"),
            )
        raised.exception.close()
        self.assertEqual(calls, [1])


if __name__ == "__main__":
    unittest.main()
