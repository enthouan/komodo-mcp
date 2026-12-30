import argparse
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import textwrap
import unittest
from urllib.error import HTTPError
from unittest.mock import Mock, patch

import dockerhub
import dockerhub_registry as registry
import release
import test_container_release as fixture

REVISION = "e" * 40
RAW = b"fixture index"
DIGEST = registry.describe(RAW)
OTHER = registry.describe(b"other")
PROOF = registry.describe(b"signed evidence")
IDENTITY = {"index_digest": DIGEST, "referrers": {DIGEST: []}, "platforms": {}, "blob_count": 2}


class Tags:
    def __init__(self):
        self.tags = {}
        self.attachments = []

    def attach(self, identifier):
        self.attachments.append({"digest": identifier, "size": len(b"signed evidence"),
                                 "mediaType": registry.MANIFEST, "artifactType": dockerhub.public_evidence.ARTIFACT_TYPE})

    def referrers(self, identifier):
        assert identifier == DIGEST
        return self.attachments

    def manifest(self, tag):
        if tag not in self.tags:
            raise dockerhub.Missing(tag)
        return self.tags[tag]


class DockerHubPolicy(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.args = argparse.Namespace(tag="v1.0.0", revision=REVISION, digest=DIGEST, tag_object=REVISION,
                                       source_sha256="b" * 64, evidence_digest=PROOF, legacy_receipt=False)
        self.m = dockerhub.DockerHubPublisher(self.args, self.root)
        self.m.hub = Tags()
        self.m.source = Tags()
        self.m.source_graph = Mock(return_value=IDENTITY)
        self.m.verify_evidence = Mock(return_value=PROOF)
        self.m.copy_evidence = Mock(side_effect=self.m.hub.attach)
        self.m.login = Mock()
        self.m.release_state = Mock()
        self.m.copy = Mock(side_effect=lambda: self.m.hub.tags.update({"1.0.0": RAW}))
        self.m.put_latest = Mock(side_effect=lambda raw: self.m.hub.tags.update(latest=raw))
        graph = patch.object(dockerhub, "graph", return_value=IDENTITY)
        self.graph = graph.start()
        self.addCleanup(graph.stop)
        self.proof_graph = self.enterContext(patch.object(dockerhub, "evidence_graph", return_value={
            "manifest_digest": PROOF, "referrers": {PROOF: []}, "blob_count": 5}))

    def run_publication(self, write):
        with contextlib.redirect_stdout(io.StringIO()):
            return dockerhub.reconcile(self.m, write)

    def test_preview_then_first_copy_and_matching_retry(self):
        plan = self.run_publication(False)
        self.assertTrue(plan["copy_or_repair_image"])
        self.assertFalse(plan["advance_latest"])
        self.m.login.assert_not_called()
        self.m.copy_evidence.assert_not_called()
        self.m.copy.assert_not_called()
        self.m.put_latest.assert_not_called()
        result = self.run_publication(True)
        self.assertEqual(result["dockerhub_status"], "verified")
        self.assertEqual(result["verified_hub"]["index_digest"], DIGEST)
        self.assertEqual(self.m.hub.tags, {"1.0.0": RAW})
        self.m.copy_evidence.assert_called_once_with(PROOF)
        self.run_publication(True)
        self.m.copy.assert_called_once()
        self.m.put_latest.assert_not_called()
        self.m.login.assert_called_once()

    def test_foreign_version_stops_before_write(self):
        self.m.hub.tags = {"1.0.0": b"other"}
        with self.assertRaisesRegex(ValueError, "conflicting immutable Docker Hub version"):
            self.run_publication(True)
        self.m.copy.assert_not_called()

    def test_older_retry_and_prerelease_skip_latest(self):
        for version in ("1.0.0", "1.2.0-rc.1"):
            self.m.version = self.m.hub_tag = version
            self.m.hub.tags = {"1.0.0": b"baseline", version: RAW, "latest": b"published main"}
            self.m.source.tags = {"v1.0.0": self.m.hub.tags["1.0.0"]}
            self.run_publication(True)
            self.assertEqual(self.m.hub.tags["latest"], b"published main")
        self.m.put_latest.assert_not_called()
        self.m.copy.assert_not_called()

    def test_conflicting_evidence_blocks_all_writes_before_image_copy(self):
        self.m.hub.attach(OTHER)
        with self.assertRaisesRegex(ValueError, "conflicting Docker Hub evidence"):
            self.run_publication(True)
        self.m.hub.attach(PROOF)
        with self.assertRaisesRegex(ValueError, "ambiguous Docker Hub evidence"):
            self.run_publication(True)
        self.m.login.assert_not_called()

    def test_missing_referrer_is_repaired_by_digest_even_when_a_legacy_tag_exists(self):
        self.m.hub.tags = {"1.0.0": RAW, "latest": RAW, dockerhub.public_evidence.location(DIGEST): b"signed evidence"}
        before = self.m.hub.tags.copy()

        def lost_response(identifier):
            self.assertEqual(identifier, PROOF)
            self.m.hub.attach(identifier)
            raise subprocess.TimeoutExpired("regctl", 1)

        self.m.copy_evidence.side_effect = lost_response
        self.run_publication(True)
        self.run_publication(True)
        self.m.copy_evidence.assert_called_once()
        self.m.copy.assert_not_called()
        self.m.put_latest.assert_not_called()
        self.m.verify_evidence.assert_any_call(self.m.hub, IDENTITY)
        self.assertEqual(before, self.m.hub.tags)

    def test_repair_targets_only_the_proof_digest(self):
        publisher = dockerhub.DockerHubPublisher(self.args, self.root)
        with patch.object(publisher, "writer") as write:
            publisher.copy_evidence(PROOF)
            write.assert_called_once_with("image", "copy", "--force-recursive", "--referrers",
                                          registry.SOURCE + "@" + PROOF, registry.DESTINATION + "@" + PROOF)

    def test_recursive_copy_that_already_attached_the_proof_skips_repair(self):
        def copy():
            self.m.hub.tags["1.0.0"] = RAW
            self.m.hub.attach(PROOF)

        self.m.copy.side_effect = copy
        self.run_publication(True)
        self.m.copy_evidence.assert_not_called()
        self.assertEqual(self.m.hub.tags, {"1.0.0": RAW})

    def test_different_valid_ghcr_evidence_stops_before_copy(self):
        self.m.verify_evidence.return_value = OTHER
        with self.assertRaisesRegex(ValueError, "differs from the verified manifest"):
            self.run_publication(True)
        self.m.login.assert_not_called()

    def test_preflight_requires_zero_uploads_and_matching_public_snapshots(self):
        self.m.release = {"id": 7, "tag_name": "v1.0.0"}
        self.m.github = Mock()
        self.m.github.assets.return_value = []
        with patch.object(dockerhub, "verify_tag_sources") as read:
            self.m.read_public_source()
            read.assert_called_once_with(self.m.release, self.m.revision)
            self.m.github.assets.return_value = [{"name": "unexpected"}]
            with self.assertRaisesRegex(ValueError, "zero uploaded"):
                self.m.read_public_source()
            self.assertEqual(read.call_count, 1)

    def test_failed_destination_signature_blocks_latest(self):
        self.m.hub.tags = {"1.0.0": RAW}
        self.m.hub.attach(PROOF)
        def substituted(reader, _identity):
            if reader is self.m.hub:
                raise ValueError("unexpected signing identity")
            return PROOF

        self.m.verify_evidence.side_effect = substituted
        with self.assertRaisesRegex(ValueError, "signing identity"):
            self.run_publication(True)
        self.m.login.assert_not_called()

    def test_first_copy_only_publishes_its_exact_tag(self):
        for version in ("1.1.0", "1.1.0-rc.1"):
            with self.subTest(version=version):
                self.m.version = self.m.hub_tag = version
                self.m.hub.tags.clear()
                self.m.copy.side_effect = lambda: self.m.hub.tags.update({self.m.hub_tag: RAW})
                result = self.run_publication(True)
                self.assertEqual(result["dockerhub_status"], "verified")
                self.assertNotIn("latest", self.m.hub.tags)
                self.assertEqual(self.m.hub.tags[version], RAW)
                self.assertNotIn("1.0.0", self.m.hub.tags)

    def main_publication(self):
        self.m.main = True
        self.m.build = {"revision": REVISION, "index_digest": DIGEST, "run_number": 8, "run_attempt": 2}
        self.previous = self.enterContext(patch.object(dockerhub.public_evidence, "verify_main", return_value={
            "build": self.m.build | {"run_attempt": 1}}))
        self.m.hub_tag = "latest"
        self.m.source.tags["latest"] = RAW
        self.m.copy.side_effect = lambda: self.m.hub.tags.update({DIGEST: RAW})

        def inspect(reader, *args, **options):
            reader.manifest(DIGEST)
            return IDENTITY

        self.graph.side_effect = inspect

    def test_main_stages_the_digest_and_evidence_then_updates_latest_once(self):
        self.main_publication()
        self.m.hub.tags["latest"] = b"previous main"
        plan = self.run_publication(False)
        self.assertTrue(plan["advance_latest"] and plan["copy_or_repair_image"])
        self.m.login.assert_not_called()
        self.assertEqual(self.m.hub.tags["latest"], b"previous main")

        def alias(raw):
            self.assertEqual(self.m.hub.tags[DIGEST], RAW)
            self.assertEqual(dockerhub.public_evidence.hub_evidence(self.m.hub, DIGEST)["digest"], PROOF)
            self.assertNotIn(dockerhub.public_evidence.location(DIGEST), self.m.hub.tags)
            self.m.hub.tags["latest"] = raw
            raise subprocess.TimeoutExpired("regctl", 1)

        self.m.put_latest.side_effect = alias
        self.assertEqual(self.run_publication(True)["dockerhub_status"], "verified")
        self.assertEqual(self.run_publication(True)["dockerhub_status"], "verified")
        self.m.put_latest.assert_called_once_with(RAW)
        self.m.copy.assert_called_once()
        self.m.copy_evidence.assert_called_once_with(PROOF)
        self.m.release_state.assert_not_called()
        self.m.login.assert_called_once()
        self.assertEqual(self.m.hub.tags["latest"], RAW)

    def test_main_retry_skips_a_digest_superseded_in_ghcr(self):
        self.main_publication()
        self.m.source.tags["latest"] = b"newer main"
        for write in (False, True):
            self.assertEqual(self.run_publication(write)["dockerhub_status"], "superseded")
        self.m.login.assert_not_called()
        self.m.put_latest.assert_not_called()
        self.m.copy.assert_not_called()

    def test_matching_main_requires_no_review_but_a_missing_evidence_referrer_does(self):
        self.main_publication()
        self.m.hub.tags = {"latest": RAW, DIGEST: RAW, PROOF: b"signed evidence"}
        plan = self.run_publication(False)
        self.assertTrue(dockerhub.eligible(plan))
        self.assertTrue(plan["copy_or_repair_evidence"])
        self.assertFalse(plan["copy_or_repair_image"] or plan["advance_latest"])
        self.run_publication(True)
        self.assertFalse(dockerhub.eligible(self.run_publication(False)))
        self.m.copy.assert_not_called()
        self.m.put_latest.assert_not_called()
        self.m.copy_evidence.assert_called_once_with(PROOF)
        self.m.login.assert_called_once()
        self.m.source.tags["latest"] = b"superseded"
        self.assertFalse(dockerhub.eligible(self.run_publication(False)))

    def test_failed_main_copy_retries_only_missing_work_under_review(self):
        self.main_publication()
        self.m.copy_evidence.side_effect = RuntimeError("Hub copy failed")
        with self.assertRaisesRegex(RuntimeError, "Hub copy failed"):
            self.run_publication(True)
        self.m.put_latest.assert_not_called()
        self.m.copy_evidence.side_effect = self.m.hub.attach
        plan = self.run_publication(False)
        self.assertTrue(dockerhub.eligible(plan))
        self.assertFalse(plan["copy_or_repair_image"])
        self.run_publication(True)
        self.m.copy.assert_called_once()
        self.m.put_latest.assert_called_once_with(RAW)
        self.assertFalse(dockerhub.eligible(self.run_publication(False)))

    def test_hub_cannot_roll_back_or_publish_after_ghcr_advances(self):
        self.main_publication()
        with patch.object(self.m, "main_is_current", side_effect=[True, False]):
            self.assertFalse(dockerhub.eligible(self.run_publication(False)))
        self.m.hub.tags["latest"] = b"other"
        self.previous.return_value = {"build": self.m.build | {"run_number": 9}}
        with self.assertRaisesRegex(ValueError, "newer main build"):
            self.run_publication(True)
        self.m.login.assert_not_called()
        self.previous.return_value = {"build": self.m.build | {"run_number": 7}}
        self.m.copy_evidence.side_effect = lambda proof: (
            self.m.hub.attach(proof), self.m.source.tags.update(latest=b"newer main"))
        with self.assertRaisesRegex(ValueError, "GHCR latest changed"):
            self.run_publication(True)
        self.m.put_latest.assert_not_called()

    def test_new_stable_mirror_checks_both_ghcr_version_tags(self):
        m = dockerhub.DockerHubPublisher(self.args, self.root)
        m.source = Tags()
        m.source.tags["v1.0.0"] = RAW
        with self.assertRaisesRegex(ValueError, "GHCR numeric version"):
            m.source_graph()
        m.source.tags["1.0.0"] = RAW
        self.assertEqual(m.source_graph(), IDENTITY)

    def test_lost_write_response_reads_back_without_repeating_copy(self):
        def lost():
            self.m.hub.tags["1.0.0"] = RAW
            raise subprocess.TimeoutExpired("regctl", 1)
        self.m.copy.side_effect = lost
        self.run_publication(True)
        self.m.copy.assert_called_once()
        self.m.put_latest.assert_not_called()

    def test_unconfirmed_write_only_retries_reads(self):
        operation = Mock(side_effect=OSError)
        read = Mock(side_effect=dockerhub.Missing)
        with self.assertRaises(dockerhub.Missing):
            dockerhub.readback(operation, read, sleep=lambda _: None)
        operation.assert_called_once()
        self.assertEqual(read.call_count, 4)

    def test_release_identity_requires_original_tag_and_notes(self):
        m = dockerhub.DockerHubPublisher(self.args, self.root)
        m.git = Mock()
        m.git.remote_tag.return_value = REVISION
        m.github = Mock()
        def release(version, number, pre):
            return {"id": number, "name": "v" + version, "tag_name": "v" + version, "body": "notes",
                    "draft": False, "prerelease": pre, "published_at": "today"}
        for v, pre in [("1.0.0", False), ("1.2.0-rc.1", True)]:
            m.version = v
            m.git.metadata.return_value = {"tag": "v" + v, "version": v, "prerelease": pre,
                                           "notes": "notes\n", "notes_sha256": "..."}
            m.github.releases.return_value = [release(v, 1, pre), release("1.1.0", 2, False)]
            m.github.latest.return_value = 2
            m.github.releases.return_value[0]["body"] = dockerhub.packaged_notes(
                m.git.metadata.return_value, m.revision, m.identifier)["notes"]
            m.release_state()
            self.assertEqual(m.release["id"], 1)
        m.github.latest.assert_not_called()
        m.git.remote_tag.return_value = "f" * 40
        with self.assertRaisesRegex(ValueError, "annotated release tag"):
            m.release_state()

    def test_partial_referrers_repair_and_unexpected_referrer_rejection(self):
        self.m.hub.tags = {"1.0.0": RAW, "latest": RAW}
        source = dict(IDENTITY, referrers={DIGEST: [OTHER], OTHER: []})
        self.m.source_graph.return_value = source
        self.graph.side_effect = [IDENTITY, IDENTITY, source]
        self.run_publication(True)
        self.m.copy.assert_called_once()
        self.m.put_latest.assert_not_called()
        with self.assertRaisesRegex(ValueError, "unexpected destination"):
            dockerhub.equivalent(IDENTITY, source)

    def test_ambiguous_remote_error_stops_before_copy(self):
        self.m.hub.tags = {"1.0.0": RAW}
        self.graph.side_effect = RuntimeError("HTTP 429")
        with self.assertRaisesRegex(RuntimeError, "429"):
            self.run_publication(True)
        self.m.login.assert_not_called()

    def test_scoped_collaborator_login_preserves_the_fixed_destination(self):
        m = dockerhub.DockerHubPublisher(self.args, self.root)
        with patch.dict("os.environ", {"DOCKERHUB_TOKEN": "fixture", "DOCKERHUB_USERNAME": "publishbot"}), \
                patch.object(m, "writer") as write:
            m.login()
            write.assert_called_once_with("registry", "login", "docker.io", "--user", "publishbot",
                                          "--pass-stdin", data=b"fixture")
            self.assertEqual(m.hub.image, "docker.io/enthouan/komodo-mcp")

    def test_manual_window_and_exact_main_caller_are_separate(self):
        workflow = (dockerhub.ROOT / ".github/workflows/dockerhub.yml").read_text()
        preview, writers = workflow.split("\n  publish:\n")
        manual, latest = writers.split("\n  latest:\n")
        prefix = "enthouan/komodo-mcp/.github/workflows/"
        direct = prefix + "dockerhub.yml@refs/heads/main"
        trusted = prefix + "main-image.yml@refs/heads/main"
        self.assertNotIn("DOCKERHUB_ALLOW_MANUAL_RECOVERY", preview + latest)
        self.assertIn("github.workflow_ref == '" + direct + "'", manual)
        self.assertIn("github.workflow_ref == '" + trusted + "'", latest)
        self.assertNotIn(trusted, manual)
        self.assertNotIn(direct, latest)
        self.assertIn("github.event_name == 'workflow_dispatch'", manual)
        self.assertIn("vars.PUBLISH_MAIN_IMAGES == 'true'", latest)
        self.assertIn("github.event.inputs.revision", latest)
        self.assertIn("github.event.workflow_run.head_sha", latest)
        self.assertIn("concurrency: &writer", manual)
        self.assertIn("concurrency: *writer", latest)
        for job in (manual, latest):
            self.assertIn("needs: preview", job)
            self.assertIn("inputs.publish && needs.preview.outputs.eligible == 'true'", job)
            self.assertIn("environment: dockerhub", job)
            self.assertNotIn("secrets.", job.split("run: |")[0])
        self.assertIn("ALLOW_RECOVERY: ${{ vars.DOCKERHUB_ALLOW_MANUAL_RECOVERY }}", manual)
        self.assertNotIn("inputs.tag", manual)
        self.assertIn("- *checkout\n      - *regctl\n      - *reconcile", latest)

        def allowed(job, **env):
            first_step = job.split("    steps:\n", 1)[1].split("      - ", 2)[1]
            script = textwrap.dedent(first_step.split("run: |\n", 1)[1])
            return subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True).returncode == 0

        for tag in ("latest", "v1.0.0", "v1.1.0-rc.1"):
            for flag in ("", "false", "TRUE", "1", "true"):
                self.assertEqual(allowed(manual, DOCKERHUB_TAG=tag, ALLOW_RECOVERY=flag), flag == "true")
            self.assertFalse(allowed(manual, DOCKERHUB_TAG=tag))
        for event, key in (("workflow_dispatch", "REQUESTED_SHA"), ("workflow_run", "COMPLETED_SHA")):
            env = dict(GITHUB_EVENT_NAME=event, GITHUB_WORKFLOW_REF=trusted, GITHUB_REF_PROTECTED="true",
                       GITHUB_SHA=REVISION, DOCKERHUB_REVISION=REVISION, DOCKERHUB_TAG="latest",
                       REQUESTED_SHA="", COMPLETED_SHA="", ALLOW_RECOVERY="")
            env[key] = REVISION
            self.assertTrue(allowed(latest, **env))
            for change in ({key: "a" * 40}, {"GITHUB_WORKFLOW_REF": direct}, {"GITHUB_REF_PROTECTED": "false"},
                           {"GITHUB_SHA": "b" * 40}, {"DOCKERHUB_TAG": "v1.0.0"}, {"GITHUB_EVENT_NAME": "push"}):
                self.assertFalse(allowed(latest, **(env | change | {"ALLOW_RECOVERY": "true"})))

    def test_workflow_serializes_all_writer_tags(self):
        workflow = (dockerhub.ROOT / ".github/workflows/dockerhub.yml").read_text()
        preview, writer = workflow.split("\n  publish:\n")
        self.assertTrue(workflow.startswith("name: dockerhub\n"))
        self.assertIn("python3 scripts/dockerhub.py preview", preview)
        self.assertIn("python3 scripts/dockerhub.py publish", writer)
        self.assertNotIn("secrets.", preview)
        self.assertIn("environment: dockerhub", writer)
        credential = "DOCKERHUB_TOKEN: ${{ secrets.DOCKERHUB_TOKEN }}"
        self.assertIn(credential, writer)
        self.assertIn("group: dockerhub-komodo-mcp-writer\n", writer)
        self.assertIn("cancel-in-progress: false", writer)
        self.assertIn("needs: preview", writer)
        self.assertIn("github.ref == 'refs/heads/main' && github.ref_protected", preview)
        main = (dockerhub.ROOT / ".github/workflows/main-image.yml").read_text()
        ghcr, hub = main.split("\n  dockerhub:\n")
        self.assertIn("group: dockerhub-komodo-mcp-writer\n", ghcr)
        self.assertIn("packages: write", ghcr)
        self.assertNotIn("packages: write", hub + workflow)
        self.assertIn("uses: ./.github/workflows/dockerhub.yml", hub)
        self.assertNotIn("DOCKERHUB_TOKEN", ghcr)
        self.assertIn("secrets:\n      " + credential, hub)
        contract = preview.split("\n  workflow_call:\n", 1)[1].split("\npermissions:", 1)[0]
        self.assertRegex(contract, r"secrets:\n      DOCKERHUB_TOKEN:\n[^\n]+\n        required: true")


class HubReferrers(unittest.TestCase):
    def setUp(self):
        self.reader = registry.Reader(registry.DESTINATION, {})
        self.reader.token = "fixture"
        self.reader.opener = Mock()
        self.url = f"https://{self.reader.host}/v2/{registry.REPOSITORY}/referrers/{DIGEST}"
        self.index = {"schemaVersion": 2, "mediaType": registry.INDEX, "manifests": []}

    def respond(self, data, *, headers=None):
        response = io.BytesIO(data)
        response.status = 200
        response.headers = headers or {}
        self.reader.opener.open.return_value = response

    def test_public_discovery_uses_the_anonymous_oci_endpoint(self):
        entry = {"artifactType": dockerhub.public_evidence.ARTIFACT_TYPE, "digest": PROOF,
                 "mediaType": registry.MANIFEST, "size": 1200}
        self.respond(json.dumps(self.index | {"manifests": [entry]}).encode())
        self.assertEqual(dockerhub.public_evidence.hub_evidence(self.reader, DIGEST), entry)
        req = self.reader.opener.open.call_args.args[0]
        self.assertEqual(req.full_url, self.url)
        self.assertEqual(req.get_header("Accept"), registry.INDEX)
        self.respond(json.dumps(self.index).encode())
        with self.assertRaises(registry.Missing):
            dockerhub.public_evidence.hub_evidence(self.reader, DIGEST)

    def test_partial_or_malformed_listings_are_never_treated_as_missing(self):
        raw = json.dumps(self.index).encode()
        for payload, headers in [
            (raw, {"Link": '<next>; rel="next"'}),
            (raw + b" " * registry.MAX_MANIFEST, {}),
            (raw.replace(b"[]", b'[], "manifests": []'), {}),
            (json.dumps(self.index | {"mediaType": registry.MANIFEST}).encode(), {}),
            (json.dumps(self.index | {"manifests": [{}]}).encode(), {}),
            (json.dumps(self.index | {"manifests": [{"digest": "latest", "size": 1}]}).encode(), {}),
        ]:
            with self.subTest(payload=payload[:100], headers=headers), self.assertRaises(ValueError):
                self.respond(payload, headers=headers)
                dockerhub.public_evidence.hub_evidence(self.reader, DIGEST)

    def test_referrers_endpoint_errors_do_not_authorize_repair(self):
        for status in (404, 429, 503):
            body = io.BytesIO(b'{"errors":[{"code":"BLOB_UNKNOWN"}]}')
            self.reader.opener.open.side_effect = HTTPError(self.url, status, "error", {}, body)
            with self.subTest(status=status), self.assertRaisesRegex(RuntimeError, f"HTTP {status}"):
                dockerhub.public_evidence.hub_evidence(self.reader, DIGEST)


class VerificationGuide(unittest.TestCase):
    def test_both_registry_checks_must_pass(self):
        guide = (dockerhub.ROOT / "docs/releases/dockerhub.md").read_text()
        snippet = guide.split("## Verify published main\n", 1)[1].split("```sh\n", 1)[1].split("```", 1)[0]
        stub = """
        python3() {
          printf '%s\\n' "$4"
          test "$4" != "$fail/enthouan/komodo-mcp"
        }
        """
        for failure in ("ghcr.io", "docker.io", ""):
            with self.subTest(failure=failure):
                result = subprocess.run(["/bin/sh", "-ec", stub + snippet], env={"fail": failure},
                                        capture_output=True, text=True)
                self.assertEqual(result.stdout.splitlines(), [registry.SOURCE, registry.DESTINATION])
                self.assertEqual(result.returncode == 0, not failure)
                if failure:
                    self.assertIn("Verification failed for " + failure, result.stderr)


class EmptyRegistry(unittest.TestCase):
    def test_name_unknown_requires_an_independently_public_hub_repository(self):
        def missing_name(image, ref):
            reader = registry.Reader(image, {})
            reader.token = "fixture"
            url = f"https://{reader.host}/v2/{registry.REPOSITORY}/manifests/{ref}"
            reader.opener = Mock()
            response = io.BytesIO(b'{"errors":[{"code":"NAME_UNKNOWN"}]}')
            reader.opener.open.side_effect = HTTPError(url, 404, "Not Found", {}, response)
            return registry.tag_digest(reader, ref)

        with patch.object(registry, "repository_public") as inspect:
            self.assertIsNone(missing_name(registry.DESTINATION, "1.0.0"))
            self.assertIsNone(missing_name(registry.DESTINATION, DIGEST))
            self.assertEqual(inspect.call_count, 2)
            inspect.side_effect = RuntimeError("repository no longer public")
            with self.assertRaisesRegex(RuntimeError, "no longer public"):
                missing_name(registry.DESTINATION, "1.0.0")
            with self.assertRaisesRegex(RuntimeError, "HTTP 404"):
                missing_name(registry.SOURCE, "v1.0.0")


class PublisherDispatch(unittest.TestCase):
    def test_receipt_verification_precedes_preview_or_protected_writer(self):
        with tempfile.TemporaryDirectory() as directory:
            receipt = Path(directory) / "receipt.json"
            receipt.write_text('{"package_identity":{}}')
            source = "komodo-mcp-v1.0.0-source.tar.gz"
            verified = {"tag": "v1.0.0", "commit": REVISION, "tag_object": "a" * 40,
                        "schema": release.SOURCE_RECEIPT,
                        "published_image": {"index_digest": DIGEST},
                        "assets": {}, "evidence_manifest_digest": OTHER, "dockerhub_mirror": True,
                        "package_identity": {"container": {"source_sha256": "b" * 64}},
                        "verified_provenance": {"native": {"subjects": {source: "b" * 64}},
                                                "oci": {"subjects": {registry.SOURCE: DIGEST[7:]}}}}
            args = ["dockerhub", "--version", "1.0.0", "--commit", REVISION, "--receipt", str(receipt)]
            with patch.object(release, "Git"), patch.object(release, "GitHub") as github, \
                    patch.object(release.Packages, "from_receipt"), contextlib.redirect_stdout(io.StringIO()), \
                    patch.object(release, "reconcile_packages", return_value=verified) as verify:
                for authorization, publish in [([], "false"), (["--authorized"], "true")]:
                    release.main(args + authorization)
                    verify.assert_called_once()
                    verify.reset_mock()
                    github.return_value.call.assert_called_once_with(
                        "workflow", "run", "dockerhub.yml", "--repo", registry.REPOSITORY, "--ref", "main",
                        "-f", "tag=v1.0.0", "-f", "revision=" + REVISION, "-f", "digest=" + DIGEST,
                        "-f", "tag_object=" + "a" * 40, "-f", "source_sha256=" + "b" * 64,
                        "-f", "evidence_digest=" + OTHER, "-f", "publish=" + publish)
                    github.return_value.call.reset_mock()
                verified["assets"]["unrelated"] = {}
                with self.assertRaisesRegex(release.ReleaseError, "verified native and OCI evidence"):
                    release.main(args)
                github.return_value.call.assert_not_called()
                del verified["assets"]["unrelated"]
                verified["dockerhub_mirror"] = False
                with self.assertRaisesRegex(release.ReleaseError, "selected mirror"):
                    release.main(args)
                github.return_value.call.assert_not_called()
                verified["dockerhub_mirror"] = True
                verified["published_image"]["index_digest"] = OTHER
                with self.assertRaisesRegex(release.ReleaseError, "verified OCI provenance"):
                    release.main(args + ["--authorized"])
                github.return_value.call.assert_not_called()


class LayoutReader(registry.Reader):
    """Run the normal anonymous graph verifier over real, registry-free OCI layouts."""

    def __init__(self, path, env):
        self.path = path
        self.image = "ocidir://" + str(path)
        self.env = env

    def open(self, kind, ref):
        return (self.path / "blobs" / "sha256" / ref[7:]).open("rb")

    def manifest(self, ref):
        return (self.path / "blobs" / "sha256" / ref[7:]).read_bytes()


@unittest.skipUnless(shutil.which("regctl"), "pinned regctl exercised by Docker Hub fixtures job")
class RecursiveCopy(unittest.TestCase):
    def test_explicit_evidence_and_its_child_survive_asymmetric_registry_discovery(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            version = "1.0.0"
            with patch.object(fixture, "VERSION", version):
                receipt, _ = fixture.build_fixture(root, attached=True)
            index = receipt["index_digest"]
            args = argparse.Namespace(tag="v" + version, revision=fixture.REVISION, digest=index, tag_object=None,
                                      source_sha256="b" * 64, evidence_digest=PROOF, legacy_receipt=False)
            publisher = dockerhub.DockerHubPublisher(args, root)
            source, hub = (LayoutReader(root / role, publisher.env["anonymous"]) for role in ("source", "hub"))
            with tarfile.open(root / fixture.oci.ARCHIVE) as archive:
                archive.extractall(source.path, filter="data")
            regctl_env = source.env

            def attach(subject, data):
                subprocess.run(["regctl", "artifact", "put", "--artifact-type", "application/example+json",
                                "--subject", source.image + "@" + subject], env=regctl_env, check=True,
                               input=data, capture_output=True)

            attach(index, b'{"fixture":"evidence"}')
            proof, = (x["digest"] for x in source.referrers(index))
            attach(proof, b'{"fixture":"nested attachment"}')
            nested, = (x["digest"] for x in source.referrers(proof))
            with patch.object(dockerhub, "SOURCE", source.image), patch.object(dockerhub, "DESTINATION", hub.image):
                publisher.copy()
                # Start with an exact image copy. Add a new nested attachment only to the source.
                attach(nested, b'{"fixture":"third level"}')
                src_proof = registry.evidence_graph(source, proof, index)
                with self.assertRaisesRegex(registry.Missing, "missing source referrers"):
                    dockerhub.equivalent(src_proof, registry.evidence_graph(hub, proof, index))
                publisher.copy_evidence(proof)
            self.assertEqual(src_proof, registry.evidence_graph(hub, proof, index))
            self.assertEqual(len(src_proof["referrers"]), 3)
            self.assertEqual([item["digest"] for item in hub.referrers(index)], [proof])
            tags = subprocess.check_output(["regctl", "tag", "ls", hub.image], env=hub.env, text=True).splitlines()
            self.assertIn(version, tags)
            self.assertNotIn(dockerhub.public_evidence.location(index), tags)

            for hidden in (source, hub):
                listing = hidden.referrers
                def list_except_proof(key):
                    entries = listing(key)
                    return [d for d in entries if d["digest"] != proof] if key == index else entries
                with self.subTest(hidden=hidden.image), patch.object(hidden, "referrers", list_except_proof):
                    src = registry.graph(source, index, version, fixture.REVISION, evidence_digest=proof)
                    dest = registry.graph(hub, index, version, fixture.REVISION, evidence_digest=proof)
                    dockerhub.equivalent(src, dest)
                    self.assertNotIn(proof, src["referrers"])
                    dockerhub.equivalent(registry.evidence_graph(source, proof, index),
                                         registry.evidence_graph(hub, proof, index))

    def test_copy_embedded_and_external_attestations_then_detect_corrupt_blob(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = argparse.Namespace(tag="latest", revision=fixture.REVISION, digest=DIGEST, tag_object=None,
                                      source_sha256="b" * 64, evidence_digest=PROOF, legacy_receipt=False)
            m = dockerhub.DockerHubPublisher(args, root)
            receipt, _ = fixture.build_fixture(root, attached=True, main=True)
            m.version = receipt["version"]
            m.identifier = receipt["index_digest"]
            source, hub = (LayoutReader(root / role, m.env["anonymous"]) for role in ("source", "hub"))
            with tarfile.open(root / fixture.oci.ARCHIVE) as archive:
                archive.extractall(source.path, filter="data")
            for subject in [m.identifier, receipt["platforms"]["linux/arm64"]["manifest_digest"]]:
                subprocess.run(["regctl", "artifact", "put", "--artifact-type", "application/spdx+json",
                                "--subject", source.image + "@" + subject], env=source.env, check=True,
                               input=b'{"fixture":"attestation"}', capture_output=True)
            with patch.object(dockerhub, "SOURCE", source.image), patch.object(dockerhub, "DESTINATION", hub.image):
                m.copy()
                m.put_latest(hub.manifest(m.identifier))
            alias = subprocess.check_output(["regctl", "manifest", "get", hub.image + ":latest", "--format", "raw-body"],
                                            env=hub.env)
            self.assertEqual(registry.describe(alias), m.identifier)
            before = registry.graph(source, m.identifier, m.version, m.revision, main=True)
            after = registry.graph(hub, m.identifier, m.version, m.revision, main=True)
            dockerhub.equivalent(before, after)
            self.assertEqual(set(after["platforms"]), {"linux/amd64", "linux/arm64"})
            self.assertEqual(sum(map(len, after["referrers"].values())), 4)
            config = receipt["platforms"]["linux/amd64"]["config_digest"]
            (hub.path / "blobs" / "sha256" / config[7:]).write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "blob identity"):
                registry.graph(hub, m.identifier, m.version, m.revision, main=True)
