"""Approved display edits cannot alter a release's source or receipt identity."""
import copy
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import release
from test_release import api_release, expected
import test_release_packages as package_tests
from test_release_packages import REVISION


def catalog(directory, item, spec, commit, before="Previous display.\n", after="Approved display.\n"):
    directory.mkdir(exist_ok=True)
    (directory / "before").mkdir(exist_ok=True)
    (directory / "before" / (spec["tag"] + ".md")).write_text(before)
    (directory / (spec["tag"] + ".md")).write_text(after)
    record = {"release_id": item["id"], "tag": spec["tag"], "commit": commit,
              "created_at": item["created_at"], "published_at": item["published_at"],
              "original_notes_sha256": spec["notes_sha256"],
              "previous_display_notes_sha256": release.digest(release.normalized_notes(before).encode()),
              "approved_notes_sha256": release.digest(release.normalized_notes(after).encode())}
    (directory / "index.json").write_text(json.dumps({"schema": "komodo-historical-release-notes/v1",
        "repository": release.REPO, "releases": [record]}))
    return record


class HistoricalNotesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.spec = expected()
        self.item = api_release(self.spec)
        self.item["created_at"] = "2026-11-11T00:00:00Z"
        self.record = catalog(self.directory, self.item, self.spec, REVISION)
        patcher = patch.object(release, "HISTORICAL_NOTES", self.directory)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_original_and_both_recorded_display_bodies_keep_original_identity(self):
        original = copy.deepcopy(self.spec)
        for body in (self.spec["notes"], "Previous display.\n", "Approved display.\n", "\r\nApproved display.\r\n"):
            with self.subTest(body=body):
                self.item["body"] = body
                self.assertIs(release.find_release([self.item], self.spec, REVISION), self.item)
                self.assertEqual(self.spec, original)

    def test_rejects_unapproved_body_and_wrong_release_identity(self):
        self.item["body"] = "Approved display.\n"
        for field, value in (("id", 12), ("tag_name", "v0.2.0"), ("name", "A new title"),
                             ("created_at", "2026-11-12T00:00:00Z"),
                             ("published_at", "2026-11-12T00:00:00Z"), ("prerelease", True),
                             ("body", "Approved display. Extra text.\n")):
            changed = {**self.item, field: value}
            with self.subTest(field=field):
                if field == "tag_name":
                    self.assertIsNone(release.find_release([changed], self.spec, REVISION))
                else:
                    with self.assertRaises(release.ReleaseError):
                        release.find_release([changed], self.spec, REVISION)
        for commit in (None, "b" * 40):
            with self.subTest(commit=commit), self.assertRaises(release.ReleaseError):
                release.find_release([self.item], self.spec, commit)
        with self.assertRaises(release.ReleaseError):
            release.find_release([self.item], {**self.spec, "notes_sha256": "0" * 64}, REVISION)

    def test_recorded_file_must_match_the_approved_hash(self):
        self.item["body"] = "Approved display.\n"
        (self.directory / "v0.1.0.md").write_text("Different reviewed file.\n")
        with self.assertRaisesRegex(release.ReleaseError, "approved hash"):
            release.find_release([self.item], self.spec, REVISION)

    def test_unlisted_release_and_custom_assets_still_fail(self):
        spec = expected("0.2.0")
        item = api_release(spec)
        item["body"] = "Approved display.\n"
        with self.assertRaises(release.ReleaseError):
            release.find_release([item], spec, REVISION)
        self.item.update(body="Approved display.\n", assets=[{"id": 12}])
        with self.assertRaisesRegex(release.ReleaseError, "unexpected release assets"):
            release.find_release([self.item], self.spec, REVISION)

    def test_packaged_verification_preserves_original_receipt_and_assets(self):
        fixture = package_tests.PackageTests()
        fixture.setUp()
        receipt = fixture.run_helper()
        original_receipt = copy.deepcopy(receipt)
        original_writes = list(fixture.writes)
        item = fixture.hub.items[0]
        item["created_at"] = "2026-11-11T00:00:00Z"
        catalog(self.directory, item, fixture.spec, REVISION)
        for body in ("Previous display.\n", "Approved display.\n"):
            item["body"] = body
            result = fixture.run_helper(False, receipt)
            self.assertEqual(result["notes_sha256"], receipt["notes_sha256"])
            self.assertEqual(result["assets"], receipt["assets"])
            self.assertEqual(result["package_identity"], receipt["package_identity"])
            self.assertEqual(receipt, original_receipt)
            self.assertEqual(fixture.writes, original_writes)
        item["body"] += "Unexpected edit."
        with self.assertRaises(release.ReleaseError):
            fixture.run_helper(False, receipt)

    def test_note_only_cli_uses_old_source_metadata_without_exact_checkout(self):
        self.item["body"] = "Approved display.\n"
        git = Mock()
        git.metadata.return_value = self.spec
        git.local_tag.return_value = git.remote_tag.return_value = "b" * 40
        github = Mock()
        github.api.return_value = {"full_name": release.REPO}
        github.releases.return_value = [self.item]
        output = io.StringIO()
        with patch.object(release, "Git", return_value=git), patch.object(release, "GitHub", return_value=github), \
                contextlib.redirect_stdout(output):
            release.main(["verify-notes", "--version", "0.1.0", "--commit", REVISION])
        result = json.loads(output.getvalue())
        git.metadata.assert_called_once_with("0.1.0", REVISION)
        git.exact_checkout.assert_not_called()
        github.create.assert_not_called()
        self.assertFalse(result["artifacts_verified"])
        self.assertEqual(result["notes_sha256"], self.spec["notes_sha256"])
        self.assertEqual(result["display_notes_sha256"], self.record["approved_notes_sha256"])


class RecordedHistoryTests(unittest.TestCase):
    def test_every_committed_record_matches_its_before_and_approved_body(self):
        directory = Path(__file__).resolve().parents[1] / "docs/releases/historical-notes"
        data = json.loads((directory / "index.json").read_text())
        records = data["releases"]
        self.assertEqual(len(records), 10)
        self.assertEqual(len({record["release_id"] for record in records}), len(records))
        self.assertEqual(len({record["tag"] for record in records}), len(records))
        for record in records:
            for prefix, key in (("before", "previous_display_notes_sha256"), ("", "approved_notes_sha256")):
                body = (directory / prefix / (record["tag"] + ".md")).read_text()
                self.assertEqual(release.digest(release.normalized_notes(body).encode()), record[key])


if __name__ == "__main__":
    unittest.main()
