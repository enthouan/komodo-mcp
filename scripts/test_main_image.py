import contextlib
import io
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import main_image
from release_artifacts import REPO, ReleaseError, candidate_run

REV = "a" * 40
OLDER = "b" * 40
NEWER = "c" * 40
INDEX = "sha256:" + "1" * 64
OLD_INDEX = "sha256:" + "2" * 64
EVIDENCE = "sha256:" + "3" * 64
RECEIPT = {"revision": REV, "index_digest": INDEX, "source_sha256": "d" * 64,
           "run_number": 18, "run_attempt": 2}
RUN = {"id": 22, "run_attempt": 2, "head_sha": REV, "head_branch": "main", "event": "push",
       "status": "completed", "conclusion": "success", "path": ".github/workflows/container-distribution.yml",
       "repository": {"full_name": REPO}, "head_repository": {"full_name": REPO}}


class TrustedSource(unittest.TestCase):
    def test_requires_successful_native_repository_main_event(self):
        context = {"event_name": "workflow_run", "repo": REPO, "ref": "refs/heads/main"}
        event = {"action": "completed", "workflow_run": RUN}
        self.assertEqual(main_image.completed_candidate(event, **context), RUN)
        with self.assertRaises(ReleaseError):
            main_image.completed_candidate(event, **(context | {"ref": "refs/tags/v1.0.0"}))
        for changes in ({"head_repository": {"full_name": "fork/komodo-mcp"}},
                        {"event": "pull_request"}, {"head_branch": "feature"}, {"conclusion": "failure"},
                        {"path": ".github/workflows/ci.yml"}):
            with self.subTest(changes=changes), self.assertRaises(ReleaseError):
                main_image.completed_candidate(event | {"workflow_run": RUN | changes}, **context)

    def test_rejects_a_run_restarted_after_the_completion_event(self):
        github = Mock()
        github.api.return_value = RUN | {"run_attempt": 3}
        with self.assertRaisesRegex(ReleaseError, "superseded"):
            candidate_run(github, 22, REV, "container-distribution", attempt=2)

    def test_protection_is_read_from_the_remote(self):
        github = Mock()
        github.api.return_value = {"name": "main", "protected": False, "commit": {"sha": REV}}
        with self.assertRaisesRegex(ReleaseError, "remote main must be protected"):
            main_image.protected_main(github)


class Promotion(unittest.TestCase):
    def setUp(self):
        self.git, self.github, self.reader = Mock(), Mock(), Mock()
        self.packages = Mock(oci_dir=Path("/fixture/oci"), identity={
            "container": RECEIPT, "native_run": {"run_id": 21, "run_attempt": 1},
            "oci_run": {"run_id": 22, "run_attempt": 2}})
        self.github.api.return_value = {"name": "main", "protected": True, "commit": {"sha": REV}}
        self.registry = self.enterContext(patch.object(main_image, "registry"))
        self.public = self.enterContext(patch.object(main_image, "public_evidence"))
        self.alias = self.enterContext(patch.object(main_image, "tag_digest"))
        self.select = self.enterContext(patch.object(main_image, "candidate_run"))
        self.public.verify_public.return_value = {"manifest_digest": EVIDENCE}

    def promote(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return main_image.promote(self.git, self.github, self.packages, self.reader)

    def test_main_index_and_evidence_are_verified_before_alias_update(self):
        self.alias.side_effect = [None, None, INDEX]
        self.registry.read_manifest_bytes.return_value = None
        self.public.preflight.return_value = None
        self.registry.stage.return_value = b"index"

        def update(*args, **kwargs):
            self.registry.put_manifest.assert_called_once()
            self.public.publish.assert_called_once()
            self.public.verify_public.assert_called_once()
            self.assertEqual(self.select.call_count, 2)

        self.registry.write_index_tag.side_effect = update
        info = self.promote()
        self.assertEqual(info, {"revision": REV, "digest": INDEX, "source_sha256": RECEIPT["source_sha256"],
                                "evidence_digest": EVIDENCE})
        self.registry.write_index_tag.assert_called_once_with("latest", self.registry.access.return_value, b"index",
                                                              previous=None)

    def test_older_main_cannot_publish_after_remote_advance(self):
        branch = self.github.api.return_value
        self.github.api.return_value = branch | {"commit": {"sha": NEWER}}
        self.assertIsNone(self.promote())
        self.alias.assert_not_called()
        self.registry.access.assert_not_called()

        self.github.api.side_effect = [branch, self.github.api.return_value]
        self.alias.side_effect = [None, None]
        self.assertIsNone(self.promote())
        self.registry.write_index_tag.assert_not_called()

    def test_same_commit_uses_signed_run_number_and_attempt_order(self):
        for number, attempt, skip in ((19, 1, True), (18, 3, True), (18, 1, False), (17, 8, False)):
            self.public.verify_main.return_value = {"build": {"revision": REV, "run_number": number,
                                                              "run_attempt": attempt}}
            with self.subTest(number=number, attempt=attempt):
                self.assertEqual(main_image.superseded(self.git, self.reader, OLD_INDEX, RECEIPT), skip)
        self.public.verify_main.return_value = {"build": RECEIPT}
        with self.assertRaisesRegex(ReleaseError, "different main indexes"):
            main_image.superseded(self.git, self.reader, OLD_INDEX, RECEIPT)
        self.public.verify_main.return_value = {"build": {"revision": OLDER}}
        self.assertFalse(main_image.superseded(self.git, self.reader, OLD_INDEX, RECEIPT))
        self.git.run.assert_called_once_with("merge-base", "--is-ancestor", OLDER, REV)

    def test_matching_retry_rechecks_public_proof_and_never_writes(self):
        self.alias.return_value = INDEX
        self.assertEqual(self.promote()["evidence_digest"], EVIDENCE)
        self.registry.access.assert_not_called()
        self.registry.write_index_tag.assert_not_called()
        self.public.publish.assert_not_called()
        self.public.verify_main.assert_not_called()
        self.public.verify_public.side_effect = ValueError("source material differs")
        with self.assertRaisesRegex(ValueError, "source material"):
            self.promote()
        self.registry.write_index_tag.assert_not_called()
