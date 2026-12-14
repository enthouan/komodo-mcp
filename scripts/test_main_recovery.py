"""Offline workflow events, immutable Actions downloads and recovery handoffs."""

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest
from unittest.mock import Mock, patch
import zipfile

import container_native
import main_image
import main_recovery as recovery
import public_evidence
import release_artifacts as artifacts
import stable_evidence
import test_container_release as fixture
from distribution import DistributionError
import test_public_evidence as evidence_fixture
from test_stable_evidence import verified_output

REPO = artifacts.REPO
SHA = fixture.REVISION
NEW = "b" * 40
VERSION = "1.0.0"
WORKFLOWS = main_image.ROOT / ".github/workflows"
DISPATCH = {"repository": {"full_name": REPO}, "ref": "main", "inputs": {"revision": SHA}}


def run(workflow, identifier, attempt, **changes):
    return {"path": f".github/workflows/{workflow}.yml", "status": "completed", "conclusion": "success",
            "repository": {"full_name": REPO}, "head_repository": {"full_name": REPO}, "head_sha": SHA,
            "head_branch": "main", "id": identifier, "run_number": identifier, "run_attempt": attempt,
            "html_url": f"https://github.com/{REPO}/actions/runs/{identifier}", "event": "workflow_dispatch",
            "display_title": "Recover main image " + SHA} | changes


NATIVE = run(recovery.NATIVE, 15, 3)
OCI = run(recovery.CONTAINER, 17, 2, run_number=53)


def continuation(run):
    return DISPATCH | {"inputs": {"revision": SHA, "distribution": Path(run["path"]).stem,
                                  "distribution_run": str(run["id"]),
                                  "distribution_attempt": str(run["run_attempt"])}}


class Recovery(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.git, self.github = Mock(), Mock()
        self.git.run.return_value = SHA
        self.git.source.return_value = f'[package]\nversion = "{VERSION}"'
        self.github.api.side_effect = self.api
        self.registry = evidence_fixture.Registry()
        self.runs, self.files, self.downloads = [], {15: [], 17: []}, {}
        self.tip = SHA
        self.enterContext(patch.dict(os.environ, GITHUB_EVENT_NAME="workflow_dispatch",
                                     GITHUB_REF=recovery.MAIN, GITHUB_REPOSITORY=REPO,
                                     GITHUB_REF_PROTECTED="true", GITHUB_SHA=SHA, GITHUB_WORKFLOW_SHA=SHA,
                                     GITHUB_WORKFLOW_REF=f"{REPO}/.github/workflows/main-image.yml@{recovery.MAIN}",
                                     PUBLISH_MAIN_IMAGES="true"))
        self.fetch = self.enterContext(patch.object(artifacts, "api_file",
            side_effect=lambda endpoint, path: path.write_bytes(self.downloads[endpoint])))
        self.promote = self.enterContext(patch.object(main_image, "promote", return_value={"promoted": True}))

    def api(self, endpoint, **kwargs):
        if endpoint == "branches/main":
            return {"name": "main", "protected": True, "commit": {"sha": self.tip}}
        if endpoint.startswith("actions/workflows/"):
            self.assertEqual(kwargs, {"pages": True, "key": "workflow_runs"})
            self.assertIn(f"?head_sha={SHA}&branch=main&per_page=100", endpoint)
            return self.runs  # Deliberately return unrelated runs too.
        identifier = int(endpoint.split("/")[2])
        if endpoint.endswith("/artifacts?per_page=100"):
            self.assertEqual(kwargs, {"pages": True, "key": "artifacts"})
            return self.files[identifier]
        self.assertEqual(endpoint, f"actions/runs/{identifier}")
        return next(item for item in self.runs if item["id"] == identifier)

    def reconcile(self, completed=None, event=DISPATCH):
        if completed:
            event = {"repository": {"full_name": REPO}, "action": "completed", "workflow_run": completed}
        with patch.dict(os.environ, GITHUB_EVENT_NAME="workflow_run" if completed else "workflow_dispatch"):
            return main_image.reconcile(self.git, self.github, self.registry, event)

    def upload(self, run, name, files):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            for key, value in files.items():
                archive.writestr(key, value)
        identifier = 100 + len(self.downloads)
        self.downloads[f"actions/artifacts/{identifier}/zip"] = data.getvalue()
        item = {"name": name, "id": identifier, "expired": False,
                "digest": "sha256:" + hashlib.sha256(data.getvalue()).hexdigest()}
        self.files[run["id"]].append(item)
        return item

    def signed_inputs(self, *, native_attempt=3):
        # Use the actual OCI archive, statement, SBOM and runtime validators.
        example = evidence_fixture.PublicEvidenceTests()
        example.setUp()
        self.addCleanup(example.doCleanups)
        example.prepare(main=True)
        receipt = example.identity["container"]
        self.enterContext(patch.object(fixture.oci, "CA_SHA", hashlib.sha256(fixture.TEST_CA).hexdigest()))
        files = {name: name.encode() for name in artifacts.candidate_names(VERSION, 2)}
        files[f"komodo-mcp-v{VERSION}-source.tar.gz"] = b"public archive"
        files["SHA256SUMS"] = "".join(f"{hashlib.sha256(v).hexdigest()}  {k}\n"
                                      for k, v in sorted(files.items()) if k != "SHA256SUMS").encode()
        records = []
        for name, kind in artifacts.candidate_names(VERSION, 2).items():
            item = {"name": name, "kind": kind, "bytes": len(files[name]),
                    "sha256": hashlib.sha256(files[name]).hexdigest()}
            if kind == "native":
                platform = next(p for p in receipt["platforms"].values() if p["target"] in name)
                item.update(target=platform["target"], executable_sha256=platform["executable_sha256"])
            records.append(item)
        native = example.identity["distribution"]
        native.update(repository=REPO, revision=SHA, files=records, run_id=15, run_attempt=native_attempt)
        files["distribution-manifest.json"] = json.dumps(native)
        bundle = self.upload(NATIVE, "komodo-mcp-distribution-" + SHA, files)
        receipt["native_run"].update(artifact_id=bundle["id"], artifact_digest=bundle["digest"])
        receipt["source_sha256"] = example.source
        for platform, image in receipt["platforms"].items():
            receipt["runtime"][platform] = {
                "platform": platform, "index": example.index, "manifest": image["manifest_digest"],
                "revision": SHA, "version": VERSION, "tools": ["get_stack", "list_stacks", "stack_diagnose"],
                "stdio": {"read": "list_stacks", "eof": True, "removed": True},
                "http": {"read": "list_stacks", "healthy": True, "missing_bearer": 401, "incorrect_bearer": 401}}
        self.upload(OCI, f"komodo-mcp-oci-main-{SHA}-2",
                    {"oci-receipt.json": json.dumps(receipt), "candidate.oci.tar": (example.root / fixture.oci.ARCHIVE).read_bytes()})
        for scope, record, selected, suffix in (("native", native, NATIVE, ""), ("oci", receipt, OCI, "-main")):
            sbom, provenance = stable_evidence.names(scope)
            subjects = stable_evidence.subjects(scope, record) | {sbom: stable_evidence.sha256(example.paths[sbom])}
            statement = stable_evidence.statement(scope, VERSION, SHA, subjects, selected["id"], selected["run_attempt"],
                source=stable_evidence.source_material(native) if scope == "oci" else None)
            self.upload(selected, f"komodo-mcp-evidence-{scope}{suffix}-{SHA}-{selected['run_attempt']}",
                        {sbom: example.paths[sbom].read_bytes(), provenance: json.dumps(statement)})
        return example

    def test_dispatch_native_completion_container_completion_and_retry(self):
        self.signed_inputs()
        self.assertEqual(self.reconcile(), {"revision": SHA, "build": "native"})
        self.runs = [NATIVE | {"status": "queued", "conclusion": None}]
        self.assertIsNone(self.reconcile())
        self.runs = [NATIVE]
        expected = {"revision": SHA, "build": "container", "native_run": 15, "native_attempt": 3,
                    "native_artifact": self.files[15][0]["id"], "native_digest": self.files[15][0]["digest"]}
        self.assertEqual(self.reconcile(event=continuation(NATIVE)), expected)
        self.assertEqual(self.reconcile(), expected)
        self.runs.append(OCI | {"status": "in_progress", "conclusion": None})
        self.assertIsNone(self.reconcile())
        self.assertIsNone(self.reconcile(event=continuation(NATIVE)))
        self.runs[-1] = OCI
        self.assertIsNone(self.reconcile(OCI))  # duplicate workflow_run is ignored
        self.promote.assert_not_called()
        for event in (continuation(OCI), DISPATCH):
            self.assertEqual(self.reconcile(event=event), {"promoted": True})
            identity = self.promote.call_args.args[2].identity
            self.assertEqual(identity["native_run"]["run_attempt"], 3)
            self.assertEqual(identity["container"]["native_run"]["artifact_id"], self.files[15][0]["id"])
            self.assertEqual(identity["oci_run"]["run_attempt"], 2)
            self.assertEqual(set(identity["container"]["runtime"]), {"linux/amd64", "linux/arm64"})

    def test_exact_push_and_standalone_contracts(self):
        self.signed_inputs()
        self.runs = [NATIVE | {"display_title": "Native distribution"}]
        with self.assertRaises(artifacts.ReleaseError):
            self.reconcile(self.runs[0])
        for event in ("push", "workflow_dispatch"):
            exact = OCI | {"event": event, "display_title": "Container distribution"}
            self.runs = [NATIVE, exact]
            with patch.object(main_image, "published_main", side_effect=AssertionError):
                self.assertEqual(self.reconcile(exact), {"promoted": True})
            self.runs[-1] = exact | {"status": "queued", "conclusion": None}
            self.assertIsNone(self.reconcile())

    def test_recovery_requires_protected_exact_upstream_context_before_work(self):
        for key, value in (("GITHUB_REF", "refs/tags/main"), ("GITHUB_REF_PROTECTED", "false"),
                           ("GITHUB_WORKFLOW_REF", "untrusted"), ("PUBLISH_MAIN_IMAGES", "false"),
                           ("GITHUB_WORKFLOW_SHA", NEW), ("GITHUB_REPOSITORY", "fork/repo")):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}), self.assertRaises(artifacts.ReleaseError):
                self.reconcile()
        for bad in ("main", SHA[:7], NEW, SHA.upper(), SHA + "\n"):
            with self.subTest(bad=bad), self.assertRaises(artifacts.ReleaseError):
                self.reconcile(event=DISPATCH | {"inputs": {"revision": bad}})
        self.git.run.return_value = NEW
        with self.assertRaises(artifacts.ReleaseError):
            self.reconcile()
        self.github.api.assert_not_called()

    def test_new_default_branch_sha_never_replaces_event_or_dispatch_revision(self):
        self.tip = NEW
        self.assertIsNone(self.reconcile())
        self.assertIsNone(self.reconcile(OCI | {"head_sha": NEW}))
        for workflow in (recovery.NATIVE, recovery.CONTAINER):
            ref = f"{REPO}/.github/workflows/{workflow}.yml@{recovery.MAIN}"
            with patch.dict(os.environ, GITHUB_WORKFLOW_REF=ref):
                event = DISPATCH | {"inputs": {"recovery_revision": NEW}}
                with self.assertRaises(artifacts.ReleaseError):
                    recovery.check_context(self.git, event, workflow)
        self.promote.assert_not_called()

    def test_filters_untrusted_and_failed_runs_and_binds_completion_attempt(self):
        self.runs = [NATIVE | change for change in (
            {"event": "pull_request"}, {"head_repository": {"full_name": "fork/repo"}},
            {"head_sha": NEW}, {"head_branch": "topic"}, {"path": ".github/workflows/other.yml"},
            {"repository": {"full_name": "other/repo"}}, {"conclusion": "failure"})]
        self.assertEqual(self.reconcile()["build"], "native")
        self.runs = [NATIVE | {"run_attempt": 4}]
        with self.assertRaisesRegex(artifacts.ReleaseError, "superseded"):
            self.reconcile(event=continuation(NATIVE))
        self.runs = [OCI | {"event": "push"}]
        with self.assertRaisesRegex(artifacts.ReleaseError, "completion differs"):
            self.reconcile(OCI)
        self.fetch.assert_not_called()

    def test_continuation_requires_a_complete_matching_signed_build_identity(self):
        for run in (NATIVE, OCI):
            event = continuation(run)
            self.runs = [run]
            for change in ({"distribution": ""}, {"distribution": "other"},
                           {"distribution_run": ""}, {"distribution_run": "-1"},
                           {"distribution_attempt": ""}, {"distribution_attempt": "0"}):
                with self.subTest(change=change), self.assertRaises(artifacts.ReleaseError):
                    self.reconcile(event=event | {"inputs": event["inputs"] | change})
            for change in ({"display_title": "Standalone"}, {"status": "in_progress"},
                           {"head_sha": NEW}, {"event": "push"}, {"conclusion": "failure"},
                           {"head_repository": {"full_name": "fork/repo"}},
                           {"path": ".github/workflows/other.yml"}, {"run_attempt": 7}):
                self.runs = [run | change]
                with self.subTest(change=change), self.assertRaises(artifacts.ReleaseError):
                    self.reconcile(event=event)
        self.fetch.assert_not_called()
        self.promote.assert_not_called()

    def test_missing_artifacts_on_continuation_never_redispatch_the_same_build(self):
        for run in (NATIVE, OCI):
            self.runs = [run]
            with self.subTest(run=run["id"]), self.assertRaises(artifacts.ArtifactUnavailable):
                self.reconcile(event=continuation(run))
        self.promote.assert_not_called()

    def test_only_absence_and_expiry_allow_fallback(self):
        self.signed_inputs()
        self.runs = [NATIVE, OCI]
        self.files[17][1]["expired"] = True
        self.assertEqual(self.reconcile()["build"], "container")
        self.files[15][0]["expired"] = True
        self.assertEqual(self.reconcile()["build"], "native")
        self.files[15][0]["expired"] = False
        self.files[15].pop()
        self.assertEqual(self.reconcile()["build"], "native")
        with self.assertRaises(artifacts.ArtifactUnavailable):
            self.reconcile(event=continuation(NATIVE))
        self.files[15].append(self.files[15][0])
        with self.assertRaisesRegex(artifacts.ReleaseError, "duplicate"):
            self.reconcile()
        self.files[15].pop()
        self.files[15][0]["digest"] = "sha256:" + "f" * 64
        with self.assertRaisesRegex(artifacts.ReleaseError, "digest conflict"):
            self.reconcile()
        self.promote.assert_not_called()

    def test_candidates_are_ordered_within_the_exact_revision_and_missing_ones_are_skipped(self):
        self.signed_inputs()
        self.runs = [NATIVE, OCI, OCI | {"id": 26, "run_number": 80, "head_sha": NEW},
                     OCI | {"id": 22, "run_number": 54}, OCI | {"id": 30, "run_number": 52}]
        self.files[22] = []
        self.assertEqual(self.reconcile(), {"promoted": True})
        observed = [call.args[0] for call in self.github.api.call_args_list if call.args[0].endswith("/artifacts?per_page=100")]
        self.assertEqual(observed[:2], ["actions/runs/22/artifacts?per_page=100", "actions/runs/17/artifacts?per_page=100"])

    def test_container_rechecks_the_verified_artifact_id_and_archive_digest(self):
        self.signed_inputs()
        self.runs = [NATIVE]
        selected = self.reconcile()
        inputs = {"recovery_revision": SHA, "native_artifact": str(selected["native_artifact"]),
                  "native_digest": selected["native_digest"]}
        event = self.root / "event.json"
        with patch.dict(os.environ, GITHUB_EVENT_PATH=str(event)), patch("release.GitHub", return_value=self.github), \
                patch.object(container_native.subprocess, "check_output", return_value=SHA), \
                patch.object(container_native.tomllib, "loads", return_value={"package": {"version": VERSION}}):
            for i, change in enumerate(({"native_artifact": "99"}, {"native_digest": "sha256:" + "b" * 64}, {})):
                event.write_text(json.dumps(DISPATCH | {"inputs": inputs | change}))
                args = Mock(native_run=15, native_attempt=3, output_dir=self.root / str(i),
                            identity=self.root / "native.json")
                if change:
                    with self.assertRaisesRegex(ValueError, "verified recovery selection"):
                        container_native.acquire(args)
                    self.assertFalse(args.identity.exists())
                else:
                    container_native.acquire(args)
                    self.assertEqual(json.loads(args.identity.read_text())["artifact_id"], selected["native_artifact"])

    def test_mismatched_manifest_attempt_stops_recovery(self):
        self.signed_inputs(native_attempt=2)
        self.runs = [NATIVE]
        with self.assertRaisesRegex(DistributionError, "wrong workflow run_attempt"):
            self.reconcile()
        self.promote.assert_not_called()

    def test_certificate_conflict_is_not_a_rebuild_signal(self):
        self.signed_inputs()
        self.runs = [NATIVE]
        def wrong_signer(cmd, timeout):
            path = Path(cmd[cmd.index("--bundle") + 1])
            return verified_output(json.loads(path.read_text()), "other invocation")
        with patch.object(stable_evidence.subprocess, "check_output", side_effect=wrong_signer):
            with self.assertRaisesRegex(DistributionError, "signing certificate"):
                self.reconcile()
        self.promote.assert_not_called()

    def test_public_recovery_preserves_signed_identity_after_artifacts_expire(self):
        example = evidence_fixture.PublicEvidenceTests()
        example.setUp()
        self.addCleanup(example.doCleanups)
        example.prepare(main=True)
        self.registry = example.registry
        digest = public_evidence.publish(example.identity, example.paths)
        self.registry.manifests["latest"] = self.registry.manifests[example.index]
        self.assertEqual(self.reconcile(), {"digest": example.index, "source_sha256": example.source,
                                           "evidence_digest": digest, "revision": SHA})
        self.assertEqual([c.args[0] for c in self.github.api.call_args_list], ["branches/main"] * 2)
        with patch.object(main_image, "protected_main", side_effect=[SHA, NEW]):
            self.assertIsNone(self.reconcile())
        self.registry.manifests[example.tag] = b"{}"
        with self.assertRaises((KeyError, DistributionError)):
            self.reconcile()
        self.fetch.assert_not_called()
        self.promote.assert_not_called()


class WorkflowContracts(unittest.TestCase):
    def test_dispatch_step_runs_exact_commands_and_rechecks_main(self):
        workflow = (WORKFLOWS / "main-image.yml").read_text()
        build = workflow.split("\n  build:\n")[1].split("\n  dockerhub:")[0]
        self.assertIn("actions: write", build)
        self.assertNotIn("packages:", build)
        script = textwrap.dedent(build.split("run: |\n")[1])
        stub = 'gh() { if [[ "$1" == api ]]; then echo "$TIP"; else echo "$@"; fi; }\n'
        for stage, tip, attempt in [("native", SHA, "1"), ("container", SHA, "1"),
                                    ("container", NEW, "1"), ("native", SHA, "2")]:
            env = {"GITHUB_REPOSITORY": REPO, "REVISION": SHA, "GITHUB_SHA": SHA, "TIP": tip,
                   "SELECTION_ATTEMPT": "1", "GITHUB_RUN_ATTEMPT": attempt,
                   "BUILD": stage, "NATIVE_RUN": "15", "NATIVE_ATTEMPT": "3",
                   "NATIVE_ARTIFACT": "100", "NATIVE_DIGEST": "sha256:" + "d" * 64}
            response = subprocess.run(["bash", "-ec", stub + script], env=env, capture_output=True, text=True)
            if tip == NEW or attempt == "2":
                self.assertNotEqual(response.returncode, 0)
                self.assertNotIn("workflow run", response.stdout)
            else:
                self.assertEqual(response.returncode, 0, response.stderr)
                expected = (f"workflow run {stage}-distribution.yml --repo {REPO} --ref main "
                            f"-f recovery_revision={SHA}")
                if stage == "container":
                    expected += " -f native_run=15 -f native_attempt=3 -f native_artifact=100 -f native_digest=sha256:" + "d" * 64
                self.assertEqual(response.stdout.strip(), expected)

    def test_continuation_dispatches_only_for_current_protected_tip(self):
        workflow = (WORKFLOWS / "continue-main-image.yml").read_text()
        for gate in ("github.ref_protected", "github.ref == 'refs/heads/main'",
                     "github.repository == 'enthouan/komodo-mcp'", "github.workflow_ref ==",
                     "github.event.inputs.recovery_revision == github.sha",
                     "vars.PUBLISH_MAIN_IMAGES == 'true'", "actions: write"):
            self.assertIn(gate, workflow)
        for forbidden in ("checkout@", "id-token:", "packages:", "secrets."):
            self.assertNotIn(forbidden, workflow)
        script = textwrap.dedent(workflow.split("run: |\n")[1])
        stub = 'gh() { if [[ "$1" == api ]]; then echo "$TIP"; else echo "$@"; fi; }\n'
        for stage in (recovery.NATIVE, recovery.CONTAINER):
            for tip in (SHA, NEW, ""):
                env = {"GITHUB_REPOSITORY": REPO, "GITHUB_SHA": SHA, "TIP": tip,
                       "DISTRIBUTION": stage, "GITHUB_RUN_ID": "15", "GITHUB_RUN_ATTEMPT": "3"}
                result = subprocess.run(["bash", "-ec", stub + script], env=env, capture_output=True, text=True)
                if tip != SHA:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertNotIn("workflow run", result.stdout)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.strip(), f"workflow run main-image.yml --repo {REPO} --ref main "
                                     f"-f revision={SHA} -f distribution={stage} "
                                     "-f distribution_run=15 -f distribution_attempt=3")

    def test_recovery_steps_gate_both_builds_and_preserve_exact_inputs(self):
        workflow = (WORKFLOWS / "main-image.yml").read_text()
        self.assertIn("workflows: [Container distribution]", workflow)
        self.assertIn("github.event.workflow_run.display_title != format('Recover main image {0}'", workflow)
        for name in ("distribution", "distribution_run", "distribution_attempt"):
            self.assertIn(f"\n      {name}:\n", workflow)
        self.assertIn("types: [completed]", workflow)
        self.assertIn("group: main-image-${{ github.sha }}", workflow)
        self.assertNotIn("schedule:", workflow)
        for stage in ("native", "container"):
            path = stage + "-distribution"
            text = (WORKFLOWS / (path + ".yml")).read_text()
            self.assertIn("push:\n    branches: [main]", text)
            self.assertIn("format('Recover main image {0}', github.sha)", text)
            self.assertIn("if: inputs.recovery_revision != ''", text)
            guard = text.index(f"python3 scripts/main_recovery.py {path}")
            first = "dtolnay/rust-toolchain" if stage == "native" else "python3 scripts/container_native.py"
            self.assertLess(guard, text.index(first))
            self.assertIn("uses: ./.github/actions/sign-distribution", text)
            self.assertIn("format('main-image-{0}', github.sha)", text)
            self.assertIn("queue: max", text)
            jobs, callback = text.split("\n  continue-publication:\n")
            self.assertNotIn("actions: write", jobs)
            self.assertIn("needs: attest", callback)
            self.assertIn("github.event_name == 'workflow_dispatch' && inputs.recovery_revision == github.sha", callback)
            self.assertIn("uses: ./.github/workflows/continue-main-image.yml", callback)
            self.assertIn(f"distribution: {path}", callback)
            self.assertIn("actions: write", callback)
            self.assertNotIn("id-token:", callback)
            if stage == "container":
                self.assertIn('--native-run "$NATIVE_RUN" --native-attempt "$NATIVE_ATTEMPT"', text)

    def test_recovery_matrix_is_main_only_and_release_selection_rejects_it(self):
        workflow = (WORKFLOWS / "container-distribution.yml").read_text()
        matrix = " ".join(workflow.split("variant: &variants >-")[1].split("runs-on:")[0].split())
        self.assertIn("""fromJSON(github.event_name == 'workflow_dispatch' && inputs.recovery_revision != '' """
                      """&& '["main"]' || github.repository == 'enthouan/komodo-mcp' && """
                      """github.ref == 'refs/heads/main' && github.ref_protected && """
                      """'["release","main"]' || '["release"]')""", matrix)
        self.assertEqual(workflow.count("variant: *variants"), 3)
        for required in ("arch: [amd64, arm64]", "scripts/container_smoke.py", "record-runtime",
                         "uses: ./.github/actions/sign-distribution", "artifact_suffix:"):
            self.assertIn(required, workflow)
        github = Mock()
        github.api.return_value = OCI
        args = (github, WORKFLOWS, SHA, OCI["id"], recovery.CONTAINER, "komodo-mcp-oci-" + SHA, set())
        with patch.object(artifacts, "acquire_run_artifact") as download:
            with self.assertRaisesRegex(artifacts.ReleaseError, "main-only recovery"):
                artifacts.acquire(*args)
            download.assert_not_called()
            for event in ("push", "workflow_dispatch"):
                github.api.return_value = OCI | {"event": event, "display_title": "Container distribution"}
                artifacts.acquire(*args)
            self.assertEqual(download.call_count, 2)

    def test_unfinished_exact_recovery_never_waits_on_a_runner(self):
        with tempfile.TemporaryDirectory() as folder:
            event = Path(folder) / "event.json"
            event.write_text(json.dumps(DISPATCH | {"inputs": {"recovery_revision": SHA}}))
            args = Mock(native_run=15, native_attempt=3)
            with patch.dict(os.environ, GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_EVENT_PATH=str(event)), \
                    patch.object(container_native.subprocess, "check_output", return_value=SHA), \
                    patch.object(container_native, "select", return_value=None), \
                    patch.object(container_native.time, "sleep") as wait:
                with self.assertRaisesRegex(ValueError, "no longer complete"):
                    container_native.acquire(args)
                wait.assert_not_called()
