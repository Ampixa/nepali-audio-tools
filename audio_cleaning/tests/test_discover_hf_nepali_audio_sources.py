import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace


SCRIPT = Path(__file__).parents[1] / "scripts" / "discover_hf_nepali_audio_sources.py"
SPEC = importlib.util.spec_from_file_location(
    "discover_hf_nepali_audio_sources", SCRIPT
)
discovery = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(discovery)


class HuggingFaceSourceDiscoveryTests(unittest.TestCase):
    def test_license_is_never_automatically_approved(self):
        self.assertEqual(
            discovery.conservative_rights_status("cc-by-4.0"),
            "license_declared_policy_review",
        )
        self.assertEqual(
            discovery.conservative_rights_status(None), "unknown_do_not_train"
        )

    def test_repository_bytes_requires_file_metadata(self):
        info = SimpleNamespace(
            siblings=[
                SimpleNamespace(size=10),
                SimpleNamespace(size=20),
                SimpleNamespace(size=None),
            ]
        )
        self.assertEqual(discovery.repository_bytes(info), 30)
        self.assertIsNone(discovery.repository_bytes(SimpleNamespace(siblings=[])))

    @staticmethod
    def dataset_info() -> SimpleNamespace:
        return SimpleNamespace(
            sha="a" * 40,
            last_modified=None,
            created_at=None,
            private=False,
            gated=False,
            disabled=False,
            downloads=1,
            likes=0,
            tags=["license:cc-by-4.0"],
            siblings=[SimpleNamespace(size=10)],
        )

    def test_metadata_timeout_retries_then_recovers(self):
        expected_info = self.dataset_info()

        class FakeApi:
            def __init__(self):
                self.info_calls = []

            def list_datasets(self, **_kwargs):
                return [SimpleNamespace(id="owner/repo")]

            def dataset_info(self, repo_id, **kwargs):
                self.info_calls.append((repo_id, kwargs))
                if len(self.info_calls) == 1:
                    raise TimeoutError("timed out")
                return expected_info

        api = FakeApi()
        sleeps = []
        rows, errors, retry_events = discovery.discover(
            ["Nepali speech"],
            20,
            metadata_timeout_sec=12.0,
            metadata_attempts=3,
            initial_retry_delay_sec=1.5,
            max_retry_delay_sec=4.0,
            api=api,
            sleep=sleeps.append,
        )

        self.assertEqual(errors, [])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["metadata_attempts"], 2)
        self.assertEqual(sleeps, [1.5])
        self.assertEqual(len(retry_events), 1)
        self.assertEqual(retry_events[0]["error_type"], "TimeoutError")
        self.assertEqual(api.info_calls[0][1]["timeout"], 12.0)
        self.assertTrue(api.info_calls[0][1]["files_metadata"])

    def test_metadata_retry_exhaustion_is_a_visible_error(self):
        class FailingApi:
            def list_datasets(self, **_kwargs):
                return [SimpleNamespace(id="owner/repo")]

            def dataset_info(self, _repo_id, **_kwargs):
                raise TimeoutError("still timed out")

        sleeps = []
        rows, errors, retry_events = discovery.discover(
            ["Nepali speech"],
            20,
            metadata_timeout_sec=2.0,
            metadata_attempts=2,
            initial_retry_delay_sec=0.5,
            max_retry_delay_sec=1.0,
            api=FailingApi(),
            sleep=sleeps.append,
        )

        self.assertEqual(rows, [])
        self.assertEqual(len(errors), 1)
        self.assertIn("info:owner/repo:TimeoutError", errors[0])
        self.assertEqual([event["attempt"] for event in retry_events], [1, 2])
        self.assertEqual(sleeps, [0.5])

    def test_metadata_retry_configuration_is_validated(self):
        with self.assertRaisesRegex(ValueError, "metadata timeout and attempts"):
            discovery.discover([], 20, metadata_timeout_sec=0)
        with self.assertRaisesRegex(ValueError, "metadata retry delays"):
            discovery.discover(
                [],
                20,
                initial_retry_delay_sec=2,
                max_retry_delay_sec=1,
            )


if __name__ == "__main__":
    unittest.main()
