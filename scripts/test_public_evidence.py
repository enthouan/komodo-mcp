import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import public_evidence as public
import stable_evidence
from distribution import DistributionError
from dockerhub_registry import Missing
import test_container_release as containers
from test_stable_evidence import verified_output


class Registry:
    def __init__(self):
        self.image = public.SOURCE
        self.manifests = {}
        self.blobs = {}
        self.puts = 0
        self.refs = {}

    def referrers(self, identifier):
        return self.refs.get(identifier, [])

    def manifest(self, ref):
        if ref not in self.manifests:
            raise Missing(ref)
        return self.manifests[ref]

    def blob(self, desc, capture):
        assert capture
        return self.blobs[desc["digest"]]

    def read_manifest(self, tag, auth, media, expected, *, allow_absent):
        if tag not in self.manifests and allow_absent:
            return None
        raw = self.manifest(tag)
        if public.describe(raw) != expected:
            raise ValueError("manifest conflict")
        return json.loads(raw)

    def upload_blob(self, auth, identifier, payload):
        assert public.describe(payload) == identifier
        self.blobs[identifier] = payload

    def put_manifest(self, tag, auth, media, raw):
        self.puts += 1
        self.manifests[tag] = raw


class PublicEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.registry = Registry()
        self.revision, self.version = containers.REVISION, "1.0.0"
        self.prepare()
        for fn in ("read_manifest", "upload_blob", "put_manifest"):
            self.enterContext(patch.object(public.registry, fn, getattr(self.registry, fn)))
        self.enterContext(patch.object(public.registry, "access", return_value="fixture"))
        self.enterContext(patch.object(stable_evidence.subprocess, "check_output", side_effect=self.verify_bundle))

    def prepare(self, *, main=False, signed_oci_attempt=None):
        with patch.object(containers, "VERSION", self.version):
            receipt, _ = containers.build_fixture(self.root, attached=True, main=main)
        self.index = receipt["index_digest"]
        with tarfile.open(self.root / containers.oci.ARCHIVE) as tar:
            raw = tar.extractfile("blobs/sha256/" + self.index[7:]).read()
            for child in json.loads(raw)["manifests"]:
                identifier = child["digest"]
                self.registry.manifests[identifier] = tar.extractfile("blobs/sha256/" + identifier[7:]).read()
        self.registry.manifests[self.index] = raw
        self.platforms = public.check_index(raw, self.index)
        receipt.update({"version": self.version, "index_size": len(raw)})
        name = "komodo-mcp-v1.0.0-source.tar.gz"
        self.source = public.describe(b"public archive")[7:]
        source = {"version": self.version, "schema_version": 2, "run_id": 10, "run_attempt": 1,
                  "files": [{"kind": "source", "name": name, "sha256": self.source}]}
        self.identity = {"container": receipt, "distribution": source, "native_run": source,
                         "oci_run": receipt, "stable_evidence": {}}
        self.paths = {}
        for scope, record in (("native", source), ("oci", receipt)):
            sbom, bundle = stable_evidence.names(scope)
            digests = stable_evidence.subjects(scope, record)
            components = [stable_evidence.component(n, "subject:" + n, d) for n, d in digests.items()]
            bom = {"bomFormat": "CycloneDX", "specVersion": "1.6", "metadata": {"component": {"version": self.version}},
                   "components": components}
            self.paths[sbom] = self.root / sbom
            self.paths[sbom].write_text(json.dumps(bom))
            attempt = signed_oci_attempt if scope == "oci" and signed_oci_attempt is not None else record["run_attempt"]
            statement = stable_evidence.statement(scope, self.version, self.revision,
                digests | {sbom: stable_evidence.sha256(self.paths[sbom])}, record["run_id"], attempt,
                source=stable_evidence.source_material(source) if scope == "oci" else None)
            self.paths[bundle] = self.root / bundle
            self.paths[bundle].write_text(json.dumps(statement))
            files = [{"name": n, "bytes": self.paths[n].stat().st_size, "sha256": stable_evidence.sha256(self.paths[n])}
                     for n in (sbom, bundle)]
            self.identity["stable_evidence"][scope] = {"files": files}
        self.tag = public.location(self.index)

    @staticmethod
    def verify_bundle(cmd, timeout):
        # Model the external signature verifier only; run full code for bytes, subjects, materials and identities.
        path = Path(cmd[cmd.index("--bundle") + 1])
        return verified_output(json.loads(path.read_text()))

    def test_partial_blob_upload_and_uncertain_manifest_response_resume_by_digest(self):
        self.assertIsNone(public.preflight(self.identity))
        original = self.registry.upload_blob
        def partial(auth, key, payload):
            original(auth, key, payload)
            raise RuntimeError("interrupted after blob write")
        with patch.object(public.registry, "upload_blob", partial), self.assertRaises(RuntimeError):
            public.publish(self.identity, self.paths)
        self.assertIsNone(public.preflight(self.identity))
        def lost_response(*args):
            self.registry.put_manifest(*args)
            raise RuntimeError("lost response")
        with patch.object(public.registry, "put_manifest", lost_response):
            confirmed = public.publish(self.identity, self.paths)
        self.assertEqual(public.preflight(self.identity), confirmed)
        self.assertEqual(public.publish(self.identity, {}), confirmed)
        self.assertEqual(self.registry.puts, 1)
        independent = public.verify_public(self.registry, self.identity)
        self.assertEqual(confirmed, independent["manifest_digest"])
        mirrored = public.verify_mirror(self.registry, self.version, self.revision, self.index, self.platforms, self.source)
        self.assertEqual(independent, mirrored)
        self.assertEqual(independent, public.verify_mirror(self.registry, self.version, self.revision,
                                                           self.index, self.platforms))

    def test_conflicting_immutable_manifest_is_never_replaced(self):
        self.registry.manifests[self.tag] = b"conflicting immutable object"
        for operation in (lambda: public.preflight(self.identity), lambda: public.publish(self.identity, self.paths)):
            with self.assertRaisesRegex(ValueError, "manifest conflict"):
                operation()
        self.assertEqual(self.registry.puts, 0)
        self.assertFalse(self.registry.blobs)

    def attach_on_hub(self):
        proof = public.publish(self.identity, self.paths)
        raw = self.registry.manifests[self.tag]
        self.registry.image = public.DESTINATION
        self.registry.manifests[proof] = raw
        ref = public.descriptor(public.MANIFEST, raw) | {"artifactType": public.ARTIFACT_TYPE}
        self.registry.refs[self.index] = [ref]
        return ref

    def test_hub_main_and_version_proofs_survive_removing_the_legacy_tag(self):
        for main in (False, True):
            with self.subTest(main=main):
                if main:
                    self.prepare(main=True)
                self.registry.image = public.SOURCE
                public.publish(self.identity, self.paths)
                original = public.verify_public(self.registry, self.identity)
                ref = self.attach_on_hub()
                self.registry.refs[self.index].insert(0, ref | {"artifactType": "application/example+json"})
                del self.registry.manifests[self.tag]
                if main:
                    result = public.verify_main(self.registry, self.index, self.source)
                else:
                    result = public.verify_mirror(self.registry, self.version, self.revision,
                                                  self.index, self.platforms, self.source)
                self.assertEqual(original, {key: result[key] for key in original})

    def test_hub_cannot_use_a_legacy_tag_to_mask_a_missing_or_invalid_referrer(self):
        ref = self.attach_on_hub()
        for refs, exception in [
            ([], Missing),
            ([ref | {"artifactType": "application/example+json"}], Missing),
            ([ref, ref], DistributionError),
            ([ref | {"mediaType": public.INDEX}], DistributionError),
            ([ref | {"size": ref["size"] + 1}], DistributionError),
            ([ref | {"digest": self.index}], DistributionError),
        ]:
            with self.subTest(refs=refs), self.assertRaises(exception):
                self.registry.refs[self.index] = refs
                public.verify_mirror(self.registry, self.version, self.revision, self.index, self.platforms)

    def test_hub_pin_checks_returned_manifest_bytes_and_its_subject(self):
        ref = self.attach_on_hub()
        artifact = json.loads(self.registry.manifests[ref["digest"]])
        artifact["subject"]["digest"] = "sha256:" + "0" * 64
        data = json.dumps(artifact, separators=(",", ":"), sort_keys=True).encode()
        self.registry.manifests[ref["digest"]] = data
        with self.assertRaisesRegex(DistributionError, "referrer identity"):
            public.verify_mirror(self.registry, self.version, self.revision, self.index, self.platforms)
        ref.update(public.descriptor(public.MANIFEST, data))
        self.registry.manifests[ref["digest"]] = data
        with self.assertRaisesRegex(DistributionError, "unexpected subject"):
            public.verify_mirror(self.registry, self.version, self.revision, self.index, self.platforms)

    def test_historical_main_uses_the_pinned_index_without_weakening_latest_checks(self):
        self.prepare(main=True)
        ref = self.attach_on_hub()
        del self.registry.manifests[self.tag]
        self.registry.manifests["latest"] = b"next published main"
        args = ["--registry", public.DESTINATION, "--version", self.version, "--revision", self.revision,
                "--index-digest", self.index]
        with patch.object(public, "Reader", return_value=self.registry), patch("sys.stdout", new=io.StringIO()) as out:
            public.main(["--main-by-digest", *args])
            self.assertEqual(json.loads(out.getvalue())["manifest_digest"], ref["digest"])
            with self.assertRaisesRegex(DistributionError, "latest differs"):
                public.main(["--main", *args])
            with self.assertRaisesRegex(DistributionError, "main source or runtime version"):
                public.main(["--main-by-digest", *args, "--revision", "b" * 40])

    def test_verifier_rejects_wrong_source_platform_digest_and_build_identity(self):
        public.publish(self.identity, self.paths)
        params = [self.version, self.revision, self.index, self.platforms, self.source]
        for pos, wrong in ((1, "b"*40), (3, self.platforms | {"linux/amd64": "sha256:"+"b"*64}), (4, "b"*64)):
            with self.subTest(pos=pos), self.assertRaises(DistributionError):
                public.verify_mirror(self.registry, *params[:pos], wrong, *params[pos+1:])
        swapped = "sha256:"+"b"*64
        self.registry.manifests[swapped] = self.registry.manifests[self.index]
        with self.assertRaisesRegex(DistributionError, "index differs"):
            public.verify_mirror(self.registry, self.version, self.revision, swapped, self.platforms, self.source)
        self.identity["oci_run"] = self.identity["oci_run"] | {"run_attempt": 7}
        with self.assertRaisesRegex(DistributionError, "another workflow run"):
            public.verify_public(self.registry, self.identity)

    def test_wrong_sidecar_subject_and_tampered_file_are_rejected(self):
        public.publish(self.identity, self.paths)
        raw = self.registry.manifests[self.tag]
        artifact = json.loads(raw)
        artifact["subject"]["digest"] = "sha256:" + "1"*64
        self.registry.manifests[self.tag] = json.dumps(artifact).encode()
        with self.assertRaisesRegex(DistributionError, "unexpected subject"):
            public.verify_mirror(self.registry, self.version, self.revision, self.index, self.platforms, self.source)
        self.registry.manifests[self.tag] = raw
        self.registry.blobs[artifact["layers"][0]["digest"]] = b"changed"
        with self.assertRaisesRegex(DistributionError, "damaged evidence layer"):
            public.verify_public(self.registry, self.identity)

    def test_main_verification_checks_platform_bytes_source_and_signed_attempt(self):
        self.prepare(main=True)
        evidence = public.publish(self.identity, self.paths)
        result = public.verify_main(self.registry, self.index, self.source, revision=self.revision)
        self.assertEqual(result["platforms"], self.platforms)
        self.assertEqual(result["manifest_digest"], evidence)
        with self.assertRaisesRegex(DistributionError, "main source or runtime version"):
            public.verify_main(self.registry, self.index, self.source, revision="b" * 40)
        with self.assertRaisesRegex(DistributionError, "signed subjects"):
            public.verify_main(self.registry, self.index, "b" * 64)
        platform = self.platforms["linux/arm64"]
        with patch.dict(self.registry.manifests, {platform: b"changed"}):
            with self.assertRaisesRegex(DistributionError, "platform manifest differs"):
                public.verify_main(self.registry, self.index, self.source)
        self.prepare(main=True, signed_oci_attempt=9)
        del self.registry.manifests[self.tag]
        public.publish(self.identity, self.paths)
        with self.assertRaisesRegex(DistributionError, "another workflow run or attempt"):
            public.verify_main(self.registry, self.index, self.source)
