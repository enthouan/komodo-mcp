"""Exercise packaged publication with in-memory Git/GitHub/OCI and synthetic files."""
import copy
import hashlib
import io
import json
import contextlib
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

import release
import release_artifacts as artifacts
from test_release import FakeGitHub, api_release, expected

REVISION = "a" * 40
TAG_OID = "b" * 40


class Repository:
    def __init__(self, writes):
        self.writes = writes
        self.local = self.remote = None
        self.lose_push = False

    def accepted_main(self, revision):
        assert revision == REVISION

    def local_tag(self, tag, revision):
        return self.local

    def remote_tag(self, tag, revision):
        return self.remote

    def create_tag(self, tag, revision):
        self.writes.append("tag")
        self.local = TAG_OID
        return self.local

    def push_tag(self, tag):
        self.writes.append("push")
        self.remote = self.local
        if self.lose_push:
            raise release.CommandError("lost push response")


class Hub(FakeGitHub):
    def __init__(self, files, writes):
        super().__init__()
        self.files = files
        self.assets_by_name = {}
        self.writes = writes
        self.next_asset_id = 100
        self.lose = set()
        self.reject = set()

    def preflight(self):
        return "public"

    def create(self, spec, latest, *, draft=False):
        assert draft and latest is False
        self.writes.append("draft")
        if "draft" not in self.reject:
            self.items.append(api_release(spec, draft=True, identity=42))
        if "draft" in self.lose or "draft" in self.reject:
            raise release.CommandError("lost draft response")

    def assets(self, release_id):
        assert release_id == 42
        return list(copy.deepcopy(self.assets_by_name).values())

    def upload(self, tag, path):
        name = path.name
        self.writes.append(name)
        if name not in self.reject:
            self.next_asset_id += 1
            self.assets_by_name[name] = {"id": self.next_asset_id, "name": name,
                "size": self.files[name]["bytes"], "state": "uploaded", "digest": "sha256:"+self.files[name]["sha256"],
                "browser_download_url": artifacts.download_url(tag[1:], name)}
        if name in self.lose or name in self.reject:
            raise release.CommandError("lost upload response")

    def publish_draft(self, spec, latest):
        self.writes.append("publish")
        if "publish" not in self.reject:
            item = next(r for r in self.items if r["tag_name"] == spec["tag"])
            item.update(draft=False, immutable=False, published_at="2026-11-11T00:00:00Z")
            if latest:
                self.latest_id = item["id"]
        if "publish" in self.lose or "publish" in self.reject:
            raise release.CommandError("lost publish response")


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.setup_release("0.8.0")

    def setup_release(self, version):
        self.spec = expected(version)
        self.writes = []
        self.git = Repository(self.writes)
        schema = 2 if artifacts.stable_evidence.required(version) else 1
        files = {name: {"name": name, "kind": kind, "sha256": hashlib.sha256(name.encode()).hexdigest(),
                        "bytes": len(name)} for name, kind in artifacts.candidate_names(version, schema).items()}
        for target in (artifacts.LINUX_TARGETS if schema == 2 else artifacts.TARGETS):
            name = artifacts.stem(version, target) + ".tar.gz"
            files[name].update(target=target, executable_sha256=files[name]["sha256"])
        self.hub = Hub({n: files[n] for n in artifacts.asset_names(version)}, self.writes)
        self.registry = Mock()
        self.image = None
        self.alias = None
        self.public = True
        self.source = f"komodo-mcp-v{version}-source.tar.gz"
        self.registry.read_published.side_effect = self.read_image
        self.registry.publish_candidate.side_effect = self.publish_image
        self.registry.publish_exact_alias.side_effect = self.publish_alias
        ids = {"schema_version": schema, "repository": release.REPO, "revision": REVISION, "version": version,
               "run_id": 71, "run_attempt": 1}
        self.identity = {"distribution": {**ids, "files": list(files.values())},
            "container": {**ids, "image": f"ghcr.io/{release.REPO}:v{version.replace('+', '_')}",
                          "source_url": artifacts.source_url(version)},
            "native_run": {"run_id": 71, "run_attempt": 1, "artifact_id": 11, "artifact_digest": "sha256:"+"a"*64,
                           "workflow": ".github/workflows/native-distribution.yml"},
            "oci_run": {"run_id": 71, "run_attempt": 1, "artifact_id": 12, "artifact_digest": "sha256:"+"b"*64,
                        "workflow": ".github/workflows/container-distribution.yml"}}
        self.identity["container"]["native_run"] = dict(self.identity["native_run"])
        self.identity["container"]["platforms"] = {
            platform: {"target": target, "executable_sha256": files[artifacts.stem(version, target)+".tar.gz"]["sha256"]}
            for platform, target in [("linux/amd64", "x86_64-unknown-linux-musl"),
                                     ("linux/arm64", "aarch64-unknown-linux-musl")]}
        if schema == 2:
            oci = self.identity["container"]
            oci.update(source_sha256=files[self.source]["sha256"], index_digest="sha256:" + "c" * 64,
                       index_size=256, archive={"name": "candidate.oci.tar", "bytes": 1024, "sha256": "7" * 64})
            oci["runtime"] = {}
            for index, (platform, record) in enumerate(oci["platforms"].items(), start=1):
                record.update(manifest_digest="sha256:" + str(index) * 64, config_digest="sha256:" + "d" * 64)
                oci["runtime"][platform] = {
                    "version": version, "platform": platform, "manifest": record["manifest_digest"],
                    "revision": REVISION, "index": oci["index_digest"],
                    "tools": ["get_stack", "list_stacks", "stack_diagnose"],
                    "stdio": {"read": "list_stacks", "eof": True, "removed": True},
                    "http": {"read": "list_stacks", "healthy": True, "missing_bearer": 401, "incorrect_bearer": 401}}
            self.identity["stable_evidence"] = {}
            for scope in artifacts.stable_evidence.WORKFLOWS:
                record = {"run": self.identity[scope + "_run"] | {"artifact_id": 98}, "files": []}
                for name in artifacts.stable_evidence.names(scope):
                    record["files"].append({"name": name, "bytes": len(name),
                                            "sha256": hashlib.sha256(name.encode()).hexdigest()})
                self.identity["stable_evidence"][scope] = record
        self.registry.validate_receipt.side_effect = lambda doc, **kw: doc
        self.packages = artifacts.Packages(self.identity, self.registry, Path("/native"), Path("/oci"))
        self.evidence = None
        self.source_read = False

    def read_image(self, *, receipt, anonymous=False, reference=None):
        self.assertEqual(receipt, self.identity["container"])
        if anonymous and not self.public:
            raise release.CommandError("registry denied anonymous reads")
        if reference is not None:
            self.assertEqual(reference, self.spec["tag"][1:].replace("+", "_"))
            return self.alias
        return self.image

    def publish_alias(self, *, receipt, reference):
        self.assertIsNotNone(self.image)
        self.assertEqual(receipt, self.identity["container"])
        self.writes.append(reference)
        self.alias = self.image | {"image": f"ghcr.io/{release.REPO}:{reference}"}

    def publish_image(self, root, *, receipt):
        self.assertTrue(self.source_read)
        self.assertTrue(self.hub.items and not self.hub.items[-1]["draft"])
        self.assertEqual(self.hub.assets_by_name.keys(), self.hub.files.keys())
        self.writes.append("image")
        self.image = {"index_digest": "sha256:" + "c" * 64}
        return self.image

    def check_source(self, asset):
        self.assertEqual(asset["sha256"], self.hub.files[self.source]["sha256"])
        self.source_read = True

    def save(self, state):
        self.evidence = copy.deepcopy(state)

    def run_helper(self, publish=True, previous=None, **options):
        with patch.object(release, "verify_public_source", wraps=self.check_source):
            return release.reconcile_packages(self.git, self.hub, self.spec, REVISION, self.packages, previous,
                                              publish=publish, save=self.save, sleep=lambda _: None, **options)

    def test_publication_order_and_idempotent_same_receipt(self):
        result = self.run_helper()
        written = ["tag", "push", "draft", *sorted(self.hub.files), "publish", "image"]
        self.assertEqual(self.writes, written)
        self.assertEqual((result["release_id"], result["latest_release_id"], result["tag_object"]), (42, 42, TAG_OID))
        self.assertEqual(len(result["assets"]), 8)
        for publish in [True, False]:
            self.assertEqual(self.run_helper(publish, result)["published_image"], self.image)
        self.assertEqual(self.writes, written)

    def test_every_uncertain_write_is_observed_only_once(self):
        self.git.lose_push = True
        self.hub.lose = {"draft", "publish", *self.hub.files}
        self.run_helper()
        self.assertEqual(len(self.writes), len(set(self.writes)))

    def test_incomplete_draft_reuses_exact_ids_and_missing_assets(self):
        self.hub.reject = {self.source}
        with self.assertRaisesRegex(release.ReleaseError, "bounded read-back"):
            self.run_helper()
        partial = self.evidence
        self.assertTrue(partial["assets"])
        self.assertTrue(self.hub.items[0]["draft"])
        self.assertNotIn("image", self.writes)
        self.hub.reject.clear()
        self.writes.clear()
        final = self.run_helper(previous=partial)
        self.assertEqual(final["release_id"], partial["release_id"])
        self.assertTrue(all(final["assets"][name] == val for name, val in partial["assets"].items()))
        self.assertEqual(set(self.writes), (set(self.hub.files) - partial["assets"].keys()) | {"publish", "image"})

    def test_uncertain_publish_stops_before_registry_and_recovers_same_draft(self):
        self.hub.reject.add("publish")
        with self.assertRaisesRegex(release.ReleaseError, "bounded read-back"):
            self.run_helper()
        self.assertEqual(self.writes.count("publish"), 1)
        self.assertNotIn("image", self.writes)
        self.hub.reject.clear()
        self.writes.clear()
        self.run_helper(previous=self.evidence)
        self.assertEqual(self.writes, ["publish", "image"])

    def test_inaccessible_registry_or_existing_image_without_source_blocks_all_writes(self):
        self.registry.read_published.side_effect = release.CommandError("registry unavailable")
        with self.assertRaisesRegex(release.CommandError, "unavailable"):
            self.run_helper()
        self.registry.read_published.side_effect = self.read_image
        self.image = {"existing": True}
        with self.assertRaisesRegex(release.ReleaseError, "without its published"):
            self.run_helper()
        self.assertEqual(self.writes, [])

    def test_existing_published_mutable_release_can_append_missing_asset(self):
        result = self.run_helper()
        del self.hub.assets_by_name["LICENSE"]
        self.writes.clear()
        with self.assertRaisesRegex(release.ReleaseError, "disappeared"):
            self.run_helper(previous=result)
        self.hub.items[0]["immutable"] = True
        with self.assertRaisesRegex(release.ReleaseError, "immutable"):
            self.run_helper()
        self.assertEqual(self.writes, [])
        self.hub.items[0]["immutable"] = False
        self.run_helper()
        self.assertEqual(self.writes, ["LICENSE"])

    def test_existing_public_image_needs_public_matching_source(self):
        self.run_helper()
        del self.hub.assets_by_name[self.source]
        self.writes.clear()
        with self.assertRaisesRegex(release.ReleaseError, "without its published"):
            self.run_helper()
        self.assertEqual(self.writes, [])

    def test_private_image_requires_positive_anonymous_verification(self):
        self.public = False
        with self.assertRaisesRegex(release.ReleaseError, "anonymous"):
            self.run_helper()
        self.public = True
        self.writes.clear()
        self.run_helper(False, self.evidence)
        self.assertEqual(self.writes, [])

    def test_source_visibility_failure_blocks_image_promotion(self):
        def unavailable(asset):
            raise release.CommandError("source unavailable")
        self.check_source = unavailable
        with self.assertRaisesRegex(release.CommandError, "source unavailable"):
            self.run_helper()
        self.assertNotIn("image", self.writes)

    def test_changed_asset_size_hash_id_duplicate_unknown_or_starter_stops(self):
        result = self.run_helper()
        original = self.hub.assets(42)
        for change, value in [("digest", "sha256:"+"0"*64), ("id", 901), ("size", 0),
                              ("name", "unscheduled.zip"), ("state", "starter"),
                              ("browser_download_url", "https://example.invalid/wrong")]:
            assets = copy.deepcopy(original)
            assets[0][change] = value
            with self.subTest(change=change), patch.object(self.hub, "assets", return_value=assets):
                self.writes.clear()
                with self.assertRaises(release.ReleaseError):
                    self.run_helper(previous=result)
                self.assertEqual(self.writes, [])
        with patch.object(self.hub, "assets", return_value=original + original[:1]):
            with self.assertRaisesRegex(release.ReleaseError, "duplicate"):
                self.run_helper()
        assets = copy.deepcopy(original)
        assets[0].pop("digest")
        with patch.object(self.hub, "assets", return_value=assets), patch.object(
                self.hub, "asset_hash", create=True, return_value=self.hub.files[assets[0]["name"]]["sha256"]) as by_id:
            self.run_helper(False, result)
            by_id.assert_called_with(assets[0]["id"])

    def test_original_receipt_rejects_new_tag_release_candidate_or_registry_identity(self):
        result = self.run_helper()
        self.writes.clear()
        for key, value in [("release_id", 999), ("tag_object", "e"*40), ("package_identity", {}),
                           ("published_image", {"other": True})]:
            with self.subTest(key=key), self.assertRaises(release.ReleaseError):
                self.run_helper(previous={**result, key: value})
        self.assertEqual(self.writes, [])

    def test_older_stable_and_prerelease_preserve_latest(self):
        for version in ("0.8.0", "0.8.0-rc.1", "0.8.0+build.4"):
            with self.subTest(version=version):
                self.setup_release(version)
                self.hub.items.append(api_release(expected("0.9.0"), identity=100))
                self.hub.latest_id = 100
                self.run_helper()
                self.assertEqual(self.hub.latest_id, 100)

    def test_verify_or_missing_container_adapter_cannot_write(self):
        with self.assertRaisesRegex(release.ReleaseError, "incomplete"):
            self.run_helper(False)
        with patch.object(artifacts.importlib, "import_module", side_effect=ModuleNotFoundError(name="container_release")):
            with self.assertRaisesRegex(release.ReleaseError, "container distribution adapter"):
                artifacts.Packages.download(self.hub, Path("/unused"), REVISION, "0.8.0", 10, 10)
        self.assertEqual(self.writes, [])

    def test_manifest_and_oci_run_substitution_or_incomplete_expected_assets_rejected(self):
        artifacts.Packages.check_identity(self.identity, REVISION, "0.8.0")
        for key, field, value in [("native_run", "run_attempt", 2), ("container", "revision", "c"*40),
                                  ("oci_run", "run_id", 99), ("container", "image", "other"),
                                  ("native_run", "artifact_id", 13), ("native_run", "artifact_digest", "sha256:"+"e"*64),
                                  ("container", "source_url", "https://example.invalid/source"),
                                  ("distribution", "files", [])]:
            changed = copy.deepcopy(self.identity)
            changed[key][field] = value
            with self.subTest(key=key, field=field), self.assertRaises(release.ReleaseError):
                artifacts.Packages.check_identity(changed, REVISION, "0.8.0")

    def test_known_registry_conflict_blocks_unrelated_github_asset_repair(self):
        self.run_helper()
        del self.hub.assets_by_name["LICENSE"]
        self.registry.read_published.side_effect = release.ReleaseError("registry digest conflict")
        self.writes.clear()
        with self.assertRaisesRegex(release.ReleaseError, "registry digest conflict"):
            self.run_helper()
        self.assertEqual(self.writes, [])

    def test_incorrect_latest_blocks_tag_and_asset_writes_for_older_release(self):
        self.hub.items.append(api_release(expected("0.9.0"), identity=7))
        self.hub.latest_id = 99
        with self.assertRaisesRegex(release.ReleaseError, "Latest conflict"):
            self.run_helper()
        self.assertEqual(self.writes, [])

    def test_draft_asset_url_can_change_at_publication_without_an_identity_change(self):
        original = self.hub.assets
        def observed(release_id):
            assets = original(release_id)
            if self.hub.items[0]["draft"]:
                for asset in assets:
                    asset["browser_download_url"] = "https://github.com/temporary-draft-url"
            return assets
        with patch.object(self.hub, "assets", side_effect=observed):
            self.assertEqual(len(self.run_helper()["assets"]), 8)

    def test_archived_receipt_verifies_without_actions_or_local_candidate_files(self):
        evidence = self.run_helper()
        self.writes.clear()
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "receipt.json"
            output = Path(scratch) / "verified.json"
            release.write_json(path, evidence)
            git = Mock(wraps=self.git)
            git.metadata = Mock(return_value=self.spec)
            git.origin = Mock()
            with patch.object(artifacts, "container_api", return_value=self.registry), \
                    patch.object(artifacts.Packages, "download") as download, \
                    patch.object(release, "Git", return_value=git), \
                    patch.object(release, "GitHub", return_value=self.hub), \
                    patch.object(release, "verify_public_source", wraps=self.check_source), \
                    patch("builtins.print"):
                release.main(["verify", "--version", self.spec["version"], "--commit", REVISION,
                              "--receipt", str(path), "--output", str(output)])
                git.exact_checkout = Mock()
                with patch.object(release, "require_evidence"), patch.object(self.hub, "main_checks", create=True,
                                                                           return_value=[{"conclusion": "success"}]):
                    release.main(["publish", "--version", self.spec["version"], "--commit", REVISION,
                                  "--evidence", "validated.json", "--authorized", "--output", str(path)])
            self.registry.validate_receipt.assert_called_with(self.identity["container"],
                                                                   revision=REVISION, version=self.spec["version"])
            download.assert_not_called()
            self.assertEqual(json.loads(output.read_bytes())["assets"], evidence["assets"])
            self.assertEqual(self.writes, [])


class SourceImageTests(unittest.TestCase):
    def setUp(self):
        self.fixture = PackageTests()
        self.fixture.setup_release("1.0.0")
        self.remote_digest = None
        self.manifest_digest = "sha256:" + "e" * 64
        self.provenance = {"native": {"subjects": {self.fixture.source: self.fixture.identity["container"]["source_sha256"]}},
                           "oci": {"subjects": {"ghcr.io/" + release.REPO: "c" * 64}},
                           "manifest_digest": self.manifest_digest}
        context = contextlib.ExitStack()
        self.addCleanup(context.close)
        def check_tag(release_item, revision):
            self.assertEqual(revision, REVISION)
            self.assertEqual(release_item["tag_name"], "v1.0.0")
            self.fixture.source_read = True
            return {"zipball": "fixture zip", "tarball": "fixture tar"}
        self.snapshots = context.enter_context(patch.object(release, "verify_tag_sources", side_effect=check_tag))
        self.preflight = context.enter_context(patch.object(release.public_evidence, "preflight",
                                                            side_effect=lambda identity: self.remote_digest))
        self.publish = context.enter_context(patch.object(release.public_evidence, "publish", side_effect=self.store))
        self.verify = context.enter_context(patch.object(release.public_evidence, "verify_public",
                                                         return_value=self.provenance))

    def store(self, identity, paths):
        self.assertEqual(identity, self.fixture.identity)
        self.assertEqual(set(paths), {name for scope in ("native", "oci")
                                      for name in artifacts.stable_evidence.names(scope)})
        self.assertIsNotNone(self.fixture.image)
        self.remote_digest = self.manifest_digest
        return self.remote_digest

    def test_zero_uploads_deterministic_notes_and_verification_without_actions(self):
        f = self.fixture
        result = f.run_helper()
        self.assertEqual(result["schema"], release.SOURCE_RECEIPT)
        self.assertEqual(result["assets"], {})
        self.assertEqual(set(result["source_archives"]), {"zipball", "tarball"})
        self.assertEqual(f.writes, ["tag", "push", "draft", "publish", "image", "1.0.0"])
        self.assertEqual(result["published_numeric_image"]["index_digest"], result["published_image"]["index_digest"])
        self.assertEqual(result["changelog_notes_sha256"], f.spec["notes_sha256"])
        body = f.hub.items[0]["body"]
        self.assertEqual(result["notes_sha256"], hashlib.sha256(body.encode()).hexdigest())
        self.assertIn("sha256:" + "c" * 64, body)
        self.assertIn("### Installation", body)
        self.assertIn("docker pull ghcr.io/enthouan/komodo-mcp:v1.0.0", body)
        self.assertIn("### Verification", body)
        self.assertIn("/tree/v1.0.0", body)
        self.assertNotIn("hub.docker.com", body)
        self.assertIn("https://komodo-mcp.com/docs/stable-verification/", body)
        self.assertIn("/blob/" + REVISION + "/docs/stable-verification.md", body)
        self.assertEqual(result["evidence_manifest_digest"], self.remote_digest)
        self.assertEqual(result["verified_provenance"], self.provenance)
        writes = f.writes.copy()
        with patch.object(artifacts, "acquire", side_effect=AssertionError("Actions retention expired")):
            f.packages = artifacts.Packages.from_receipt(result["package_identity"], REVISION, "1.0.0")
            f.packages.registry = f.registry
            f.run_helper(False, result)
        self.assertEqual(f.writes, writes)
        self.publish.assert_called_once()
        self.assertEqual(self.verify.call_count, 2)

    def test_legacy_mirror_receipt_keeps_its_original_notes(self):
        f = self.fixture
        result = f.run_helper()
        self.assertEqual(result["dockerhub_status_at_publication"], "pending")
        original = release.packaged_notes(f.spec, REVISION, result["published_image"]["index_digest"], dockerhub_mirror=True)
        f.hub.items[0]["body"] = original["notes"]
        result.update(schema=release.LEGACY_SOURCE_RECEIPT, notes_sha256=original["notes_sha256"])
        del result["published_numeric_image"]
        f.alias = None
        self.assertEqual(f.run_helper(False, result)["notes_sha256"], result["notes_sha256"])

    def test_numeric_tag_conflict_stops_before_publication_and_missing_tag_can_recover(self):
        f = self.fixture
        read = f.registry.read_published.side_effect

        def conflict(**kwargs):
            if kwargs.get("reference"):
                raise ValueError("GHCR tag conflict")
            return read(**kwargs)

        f.registry.read_published.side_effect = conflict
        with self.assertRaisesRegex(ValueError, "GHCR tag conflict"):
            f.run_helper()
        self.assertEqual(f.writes, [])
        f.registry.read_published.side_effect = read
        f.registry.publish_exact_alias.side_effect = OSError("alias request failed")
        with self.assertRaisesRegex(OSError, "alias request failed"):
            f.run_helper()
        primary = f.evidence
        self.assertTrue(primary["published_image"] and primary["verified_at"])
        self.assertNotIn("published_numeric_image", primary)
        f.registry.publish_exact_alias.side_effect = f.publish_alias
        f.packages = artifacts.Packages.from_receipt(primary["package_identity"], REVISION, "1.0.0")
        f.packages.registry = f.registry
        recovered = f.run_helper(previous=primary)
        self.assertEqual(f.writes, ["tag", "push", "draft", "publish", "image", "1.0.0"])
        f.run_helper(previous=recovered)
        self.assertEqual(recovered["published_numeric_image"]["index_digest"], f.image["index_digest"])
        self.assertEqual(f.writes.count("1.0.0"), 1)

    def test_normal_publish_records_mirror_dispatch_after_primary_receipt(self):
        f = self.fixture
        original = f.run_helper()
        git = Mock(wraps=f.git)
        git.metadata = Mock(return_value=f.spec)
        git.origin = Mock()
        git.exact_checkout = Mock()
        f.writes.clear()
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "receipt.json"
            dispatch_path = path.with_suffix(".dockerhub.json")
            release.write_json(path, original)

            def queue(*args):
                primary = json.loads(path.read_text())
                self.assertEqual(primary["published_numeric_image"], f.alias)
                self.assertEqual(primary["verified_provenance"], self.provenance)
                self.assertIn("publish=true", args)
                return "https://github.com/enthouan/komodo-mcp/actions/runs/123\n"

            with patch.object(artifacts, "container_api", return_value=f.registry), \
                    patch.object(artifacts.Packages, "download") as acquire, \
                    patch.object(release, "Git", return_value=git), \
                    patch.object(release, "GitHub", return_value=f.hub), \
                    patch.object(release, "require_evidence"), \
                    patch.object(f.hub, "main_checks", create=True, return_value=[]), \
                    patch.object(f.hub, "call", create=True, side_effect=queue) as dispatch, patch("builtins.print"):
                args = ["publish", "--version", "1.0.0", "--commit", REVISION,
                        "--evidence", "validated.json", "--authorized", "--output", str(path)]
                release.main(args)
                release.main(args)
                dispatch.assert_called_once()
                acquire.assert_not_called()
            self.assertEqual(json.loads(dispatch_path.read_text())["status"], "dispatched")
            self.assertEqual(json.loads(path.read_text())["dockerhub_status_at_publication"], "pending")
        self.assertEqual(f.writes, [])

    def test_missing_snapshot_blocks_image_and_resumes_with_original_identities(self):
        f = self.fixture
        original = self.snapshots.side_effect
        self.snapshots.side_effect = release.CommandError("tag snapshot missing")
        with self.assertRaisesRegex(release.ReleaseError, "snapshot missing"):
            f.run_helper()
        original_id = f.evidence["release_id"]
        self.assertNotIn("image", f.writes)
        self.snapshots.side_effect = original
        self.publish.side_effect = OSError("lost evidence publication")
        with self.assertRaisesRegex(OSError, "lost evidence"):
            f.run_helper(previous=f.evidence)
        self.assertEqual(f.evidence["release_id"], original_id)
        public_source = f.evidence["assets"].copy()
        writes = f.writes.copy()
        self.publish.side_effect = self.store
        resumed = f.run_helper(previous=f.evidence)
        self.assertEqual(resumed["assets"], public_source)
        self.assertEqual(f.writes, [*writes, "1.0.0"])
        f.run_helper(previous=resumed)
        self.assertEqual(self.publish.call_count, 2)

    def test_conflicting_evidence_or_extra_asset_never_overwrites(self):
        f = self.fixture
        self.preflight.side_effect = ValueError("conflicting immutable evidence")
        with self.assertRaisesRegex(ValueError, "conflicting immutable"):
            f.run_helper()
        self.assertEqual(f.writes, [])
        self.preflight.side_effect = lambda identity: self.remote_digest
        result = f.run_helper()
        writes = f.writes.copy()
        f.hub.assets_by_name["LICENSE"] = {"name": "LICENSE", "id": 999}
        with self.assertRaisesRegex(release.ReleaseError, "unexpected"):
            f.run_helper(previous=result)
        del f.hub.assets_by_name["LICENSE"]
        self.remote_digest = None
        with self.assertRaisesRegex(release.ReleaseError, "evidence manifest disappeared"):
            f.run_helper(previous=result)
        self.assertEqual(f.writes, writes)

    def test_source_matrix_and_version_boundary(self):
        f = self.fixture
        identity = f.identity
        artifacts.Packages.from_receipt(identity, REVISION, "1.0.0")
        for attack in ("source", "platform", "runtime", "boolean", "schema"):
            changed = copy.deepcopy(identity)
            oci = changed["container"]
            if attack == "source":
                oci["source_sha256"] = "f" * 64
            elif attack == "platform":
                oci["platforms"]["linux/amd64"]["manifest_digest"] = "sha256:" + "e" * 64
            elif attack == "runtime":
                del oci["runtime"]["linux/arm64"]["http"]
            elif attack == "boolean":
                oci["runtime"]["linux/amd64"]["stdio"]["removed"] = 1
            else:
                changed["distribution"]["schema_version"] = 1
            with self.subTest(attack=attack), self.assertRaises((release.ReleaseError, ValueError)):
                artifacts.Packages.from_receipt(changed, REVISION, "1.0.0")


class AcquisitionTests(unittest.TestCase):
    def test_main_candidate_rejects_receipt_from_a_different_run_number(self):
        version = "1.0.0"
        fixture = PackageTests()
        fixture.setup_release(version)
        registry = artifacts.container_api()
        receipt = fixture.identity["container"]
        receipt.update(image=registry.MAIN_IMAGE, source_url=registry.selected_source(version, REVISION),
                       run_number=31)
        run_id, attempt = receipt["run_id"], receipt["run_attempt"]
        repo = {"full_name": artifacts.REPO}
        run = {"id": run_id, "run_attempt": attempt, "run_number": 32,
               "path": ".github/workflows/container-distribution.yml",
               "head_sha": REVISION, "head_branch": "main", "event": "push",
               "repository": repo, "head_repository": repo, "status": "completed", "conclusion": "success",
               "html_url": f"https://github.com/{artifacts.REPO}/actions/runs/{run_id}"}
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(registry.RECEIPT, json.dumps(receipt))
            archive.writestr(registry.ARCHIVE, b"fixture OCI archive")
        contents = buffer.getvalue()
        artifact = {"name": f"komodo-mcp-oci-main-{REVISION}-{attempt}", "id": 74, "expired": False,
                    "digest": "sha256:" + hashlib.sha256(contents).hexdigest()}
        github = Mock()
        github.api.side_effect = [run, [artifact]]
        with tempfile.TemporaryDirectory() as scratch, \
                patch.object(artifacts, "api_file", side_effect=lambda _, path: path.write_bytes(contents)):
            with self.assertRaisesRegex(artifacts.ReleaseError, "main index belongs to a different run number"):
                artifacts.Packages.download(github, Path(scratch), REVISION, version, None, run_id, main_attempt=attempt)

    def test_authenticate_run_and_exact_immutable_zip_before_unpacking(self):
        api = Mock()
        run = {"id": 32, "path": ".github/workflows/native-distribution.yml",
               "head_sha": REVISION, "head_branch": "main", "event": "push", "run_attempt": 2,
               "repository": {"full_name": release.REPO}, "head_repository": {"full_name": release.REPO},
               "status": "completed", "conclusion": "success", "html_url": "https://github.com/example/run"}
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as zipfile_out:
                zipfile_out.writestr("file", b"tested")
            contents = buffer.getvalue()
            artifact = {"name": "bundle", "id": 74, "expired": False,
                        "digest": "sha256:"+hashlib.sha256(contents).hexdigest()}
            def fetch(endpoint, path):
                self.assertEqual(endpoint, "actions/artifacts/74/zip")
                path.write_bytes(contents)
            with patch.object(artifacts, "api_file", side_effect=fetch):
                api.api.side_effect = [run, [artifact]]
                info = artifacts.acquire(api, base/"ok", REVISION, 32, "native-distribution", "bundle", {"file"})
                self.assertEqual(info["artifact_id"], 74)
                self.assertEqual((base/"ok/file").read_bytes(), b"tested")
                for field, change in [("head_sha", "b"*40), ("head_branch", "pr"), ("event", "pull_request"),
                                      ("conclusion", "failure"), ("path", ".github/workflows/other.yml")]:
                    api.api.side_effect = [{**run, field: change}]
                    with self.subTest(field=field), self.assertRaises(release.ReleaseError):
                        artifacts.acquire(api, base/"bad", REVISION, 32, "native-distribution", "bundle", {"file"})
                api.api.side_effect = [run, [{**artifact, "digest": "sha256:"+"0"*64}]]
                with self.assertRaisesRegex(release.ReleaseError, "digest conflict"):
                    artifacts.acquire(api, base/"bad-digest", REVISION, 32, "native-distribution", "bundle", {"file"})
                api.api.side_effect = [run, [artifact]]
                with self.assertRaisesRegex(release.ReleaseError, "unexpected"):
                    artifacts.acquire(api, base/"wrong-files", REVISION, 32, "native-distribution", "bundle", {"other"})
                for items in ([], [artifact, artifact], [{**artifact, "expired": True}]):
                    api.api.side_effect = [run, items]
                    with self.assertRaisesRegex(release.ReleaseError, "missing, expired or duplicate"):
                        artifacts.acquire(api, base/"absent", REVISION, 32, "native-distribution", "bundle", {"file"})

    def test_validate_authenticated_bundles_and_reject_wrong_oci_attempt(self):
        revision, version = REVISION, "0.8.0"
        shared = {"schema_version": 1, "repository": release.REPO, "revision": revision, "version": version,
                  "run_id": 25, "run_attempt": 2}
        oci_doc = {**shared, "run_id": 26, "image": f"ghcr.io/{release.REPO}:v{version}",
                   "source_url": artifacts.download_url(version, f"komodo-mcp-v{version}-source.tar.gz")}
        def stage(github, root, revision, run_id, workflow, name, names):
            root.mkdir()
            if workflow == "native-distribution":
                files = []
                for filename, kind in artifacts.asset_names(version).items():
                    if kind == "checksums":
                        continue
                    value = filename.encode()
                    digest = hashlib.sha256(value).hexdigest()
                    entry = {"kind": kind, "name": filename, "bytes": len(value), "sha256": digest}
                    if kind == "native":
                        target = next(t for t in artifacts.TARGETS if t in filename)
                        entry.update(target=target, executable_sha256=digest)
                        if target.endswith("darwin"):
                            entry["minimum_macos"] = "14.0"
                    files.append(entry)
                    (root / filename).write_bytes(value)
                sums = "".join(f"{f['sha256']}  {f['name']}\n" for f in sorted(files, key=lambda f: f["name"]))
                (root / "SHA256SUMS").write_text(sums)
                files.append({"kind": "checksums", "name": "SHA256SUMS", "bytes": len(sums),
                              "sha256": hashlib.sha256(sums.encode()).hexdigest()})
                (root / "distribution-manifest.json").write_text(json.dumps({**shared, "files": files}))
            return {"run_id": run_id, "run_attempt": 2, "artifact_id": 10, "workflow": f".github/workflows/{workflow}.yml",
                    "artifact_digest": "sha256:"+"d"*64}

        oci_doc["native_run"] = {"run_id": 25, "run_attempt": 2, "artifact_id": 10,
                                 "workflow": ".github/workflows/native-distribution.yml",
                                 "artifact_digest": "sha256:"+"d"*64}
        adapter = Mock()
        adapter.load_candidate.return_value = oci_doc
        with patch.object(artifacts, "container_api", return_value=adapter), patch.object(artifacts, "acquire", stage):
            with tempfile.TemporaryDirectory() as scratch:
                packages = artifacts.Packages.download(Mock(), Path(scratch), revision, version, 25, 26)
                self.assertEqual(packages.identity["distribution"]["run_attempt"], 2)
                self.assertEqual(len(packages.identity["distribution"]["files"]), 8)
            adapter.load_candidate.return_value = {**oci_doc, "run_attempt": 1}
            with tempfile.TemporaryDirectory() as scratch, self.assertRaisesRegex(release.ReleaseError, "run attempt"):
                artifacts.Packages.download(Mock(), Path(scratch), revision, version, 25, 26)

    def test_automatic_downloads_pin_revision_and_reject_missing_or_substituted_archives(self):
        release = {"tag_name": "v1.2.0+build",
                   **{kind + "_url": f"https://api.github.com/repos/{artifacts.REPO}/{kind}/v1.2.0%2Bbuild"
                      for kind in ("zipball", "tarball")}}
        def archive_bytes(kind, revision):
            output = io.BytesIO()
            if kind == "zipball":
                with zipfile.ZipFile(output, "w") as file:
                    file.comment = revision.encode()
                    file.writestr("tree/Cargo.lock", b"locked")
            else:
                with tarfile.open(fileobj=output, mode="w:gz", pax_headers={"comment": revision}) as file:
                    file.addfile(tarfile.TarInfo("tree/Cargo.lock"))
            return output.getvalue()
        for wrong in (None, "zipball", "tarball"):
            def serve(request, timeout):
                kind = next(k for k in ("zipball", "tarball") if request.full_url == release[k + "_url"])
                self.assertNotIn("Authorization", dict(request.header_items()))
                return io.BytesIO(archive_bytes(kind, "0" * 40 if kind == wrong else REVISION))
            with self.subTest(wrong=wrong), patch.object(artifacts.urllib.request, "urlopen", side_effect=serve):
                if wrong:
                    with self.assertRaisesRegex(artifacts.ReleaseError, "tagged commit"):
                        artifacts.verify_tag_sources(release, REVISION)
                else:
                    self.assertEqual(set(artifacts.verify_tag_sources(release, REVISION)), {"tarball", "zipball"})
        with self.assertRaisesRegex(artifacts.ReleaseError, "unexpected zipball URL"):
            artifacts.verify_tag_sources({**release, "zipball_url": "https://example.org/snapshot"}, REVISION)

    def test_public_source_download_matches_actual_bytes_and_carries_no_auth(self):
        value = b"synthetic corresponding source"
        spec = {"url": "https://github.com/enthouan/komodo-mcp/releases/download/v0.8.0/source.tar.gz",
                "bytes": len(value), "sha256": hashlib.sha256(value).hexdigest()}
        for data in [value, b"short", b"z"*len(value), value+b"more"]:
            def serve(request, *, timeout):
                self.assertNotIn("Authorization", dict(request.header_items()))
                self.assertEqual(request.full_url, spec["url"])
                return io.BytesIO(data)
            with self.subTest(data=data), patch.object(artifacts.urllib.request, "urlopen", side_effect=serve):
                if data == value:
                    artifacts.verify_public_source(spec)
                else:
                    with self.assertRaises(release.ReleaseError):
                        artifacts.verify_public_source(spec)
