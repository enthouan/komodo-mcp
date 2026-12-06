"""Verify release policy independently of the signer and of the original Actions artifact."""
import copy
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import stable_evidence as evidence
from distribution import DistributionError

REVISION = "a" * 40


def verified_output(value, invocation=None):
    certificate = {"issuer": "https://token.actions.githubusercontent.com",
                   "runInvocationURI": invocation or value["predicate"]["runDetails"]["metadata"]["invocationId"]}
    return json.dumps([{"verificationResult": {"statement": value, "signature": {"certificate": certificate}}}])


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.record = {"index_digest": "sha256:" + "1"*64, "platforms": {
            "linux/" + arch: {"manifest_digest": "sha256:" + d*64} for arch, d in (("amd64", "2"), ("arm64", "3"))}}
        self.digests = evidence.subjects("oci", self.record)
        self.bom = {"bomFormat": "CycloneDX", "specVersion": "1.6", "metadata": {"component": {"version": "1.0.0"}},
                    "components": [evidence.component(name, "subject:"+name, d) for name, d in self.digests.items()]}
        self.path = self.directory / evidence.names("oci")[0]
        self.path.write_text(json.dumps(self.bom))
        self.value = evidence.statement("oci", "1.0.0", REVISION,
                                        self.digests | {self.path.name: evidence.sha256(self.path)}, 10, 2)

    def verify(self, statement, *, failure=None):
        with patch("stable_evidence.subprocess.check_output", side_effect=failure,
                   return_value=verified_output(statement)) as gh:
            result = evidence.verify("oci", self.directory, "1.0.0", REVISION, self.digests,
                                     run={"run_id": 10, "run_attempt": 2})
            command = gh.call_args.args[0]
            self.assertEqual(command[command.index("--source-digest")+1], REVISION)
            self.assertEqual(command[command.index("--cert-identity")+1],
                             evidence.REPO_URL+"/.github/workflows/container-distribution.yml@refs/heads/main")
            return result

    def test_native_and_oci_sboms_distinguish_compiled_crates_from_full_source(self):
        (self.directory / "Cargo.lock").write_text("""
[[package]]
name = "komodo-mcp"
version = "1.0.0"
[[package]]
name = "built"
version = "1.0.0"
source = "registry+https://github.com/rust-lang/crates.io-index"
checksum = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
[[package]]
name = "source-only"
version = "2.0.0"
source = "registry+https://github.com/rust-lang/crates.io-index"
checksum = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
""")
        files = [{"name": "source.tar.gz", "kind": "source", "sha256": "e"*64}]
        for arch, data in self.record["platforms"].items():
            target = {"linux/amd64": "x86_64-unknown-linux-musl", "linux/arm64": "aarch64-unknown-linux-musl"}[arch]
            data["target"] = target
            name = target + ".tar.gz"
            with tarfile.open(self.directory / name, "w:gz") as archive:
                body = b'["built-1.0.0"]'
                member = tarfile.TarInfo(target + "/BUILD-INPUTS.json")
                member.size = len(body)
                archive.addfile(member, io.BytesIO(body))
            files.append({"name": name, "kind": "native", "target": target, "sha256": evidence.sha256(self.directory / name)})
        metadata = {"version": "1.0.0", "revision": REVISION, "run_id": 7, "run_attempt": 2}
        (self.directory / evidence.MANIFEST).write_text(json.dumps(metadata | {"files": files}))
        (self.directory / "oci-receipt.json").write_text(json.dumps(metadata | self.record))
        for scope in evidence.WORKFLOWS:
            with self.subTest(scope=scope), patch.object(evidence, "ROOT", self.directory):
                output = self.directory / scope
                evidence.prepare(scope, self.directory, self.directory, output)
                name = evidence.names(scope)[0]
                bom = evidence.read_json(output / name)
                graph = {d["ref"]: d["dependsOn"] for d in bom["dependencies"]}
                source_only = "pkg:cargo/source-only@2.0.0"
                if scope == "native":
                    self.assertIn(source_only, graph["subject:source.tar.gz"])
                    self.assertNotIn(source_only, graph["subject:x86_64-unknown-linux-musl.tar.gz"])
                else:
                    self.assertNotIn(source_only, {c["bom-ref"] for c in bom["components"]})
                    self.assertIn("pkg:cargo/built@1.0.0", graph["subject:"+evidence.IMAGE+"#linux/arm64"])
                value = evidence.read_json(output / "statement.json")
                digests = {s["name"]: s["digest"]["sha256"] for s in value["subject"]}
                self.assertEqual(digests.pop(name), evidence.sha256(output / name))
                with patch("stable_evidence.subprocess.check_output",
                           return_value=verified_output(value)):
                    evidence.verify(scope, output, "1.0.0", REVISION, digests)

    def test_signed_build_policy_and_all_subject_digests(self):
        self.assertEqual(self.verify(self.value)["subjects"], self.digests)
        for field in ("subject", "source", "builder", "run", "version"):
            value = copy.deepcopy(self.value)
            predicate = value["predicate"]
            match field:
                case "subject":
                    value["subject"][0]["digest"]["sha256"] = "0"*64
                case "source":
                    predicate["buildDefinition"]["resolvedDependencies"][0]["digest"]["gitCommit"] = "b"*40
                case "builder":
                    predicate["runDetails"]["builder"]["id"] = "https://example.invalid/workflow"
                case "run":
                    predicate["runDetails"]["metadata"]["invocationId"] += "0"
                case "version":
                    predicate["buildDefinition"]["externalParameters"]["version"] = "0.9.0"
            with self.subTest(field=field), self.assertRaises(DistributionError):
                self.verify(value)
        with self.assertRaises(subprocess.CalledProcessError):
            self.verify(self.value, failure=subprocess.CalledProcessError(1, "gh"))

    def test_authenticated_sbom_still_has_to_describe_the_selected_subjects(self):
        self.bom["components"][0]["hashes"][0]["content"] = "9"*64
        self.path.write_text(json.dumps(self.bom))
        updated = evidence.statement("oci", "1.0.0", REVISION, self.digests | {self.path.name: evidence.sha256(self.path)}, 10, 2)
        with self.assertRaisesRegex(DistributionError, "SBOM subjects"):
            self.verify(updated)

    def test_rejects_signed_statement_claiming_another_run(self):
        with patch("stable_evidence.subprocess.check_output", return_value=verified_output(self.value, "other run")):
            with self.assertRaisesRegex(DistributionError, "signing certificate"):
                evidence.verify("oci", self.directory, "1.0.0", REVISION, self.digests)

    def test_source_image_contract_attests_only_the_corresponding_source_archive(self):
        record = {"schema_version": 2, "version": "1.0.0", "run_id": 1, "run_attempt": 3, "files": [
            {"kind": "source", "name": "komodo-mcp-v1.0.0-source.tar.gz", "sha256": "a"*64},
            {"kind": "native", "name": "internal-amd64.tar.gz", "sha256": "b"*64}]}
        self.assertEqual(evidence.subjects("native", record), {"komodo-mcp-v1.0.0-source.tar.gz": "a"*64})
        self.assertEqual(evidence.source_material(record), {
            "name": "komodo-mcp-v1.0.0-source.tar.gz", "digest": {"sha256": "a"*64},
            "uri": evidence.REPO_URL+"/actions/runs/1/attempts/3"})
