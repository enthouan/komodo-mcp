import json
from pathlib import Path
import shutil
import tarfile
import tempfile
import unittest

from container_release import ARCHIVE, describe
from dockerhub_runtime import copy_candidate
from test_container_release import build_fixture


@unittest.skipUnless(shutil.which("regctl"), "requires the pinned fixture client")
class CopiedRuntimeTests(unittest.TestCase):
    def test_docker_loads_the_platform_manifest_exported_from_the_copied_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            receipt, _ = build_fixture(root, attached=True)
            for platform, expected in receipt["platforms"].items():
                with self.subTest(platform=platform), tempfile.TemporaryDirectory() as dest:
                    archive = copy_candidate(root, receipt, Path(dest), platform, "komodo-mirror-fixture:test")
                    with tarfile.open(archive) as tar:
                        index = json.load(tar.extractfile("index.json"))
                        manifest, = index["manifests"]
                        self.assertEqual(manifest["digest"], expected["manifest_digest"])
                        blob = tar.extractfile("blobs/sha256/" + manifest["digest"][7:]).read()
                        self.assertEqual(describe(blob), expected["manifest_digest"])
            (root / ARCHIVE).write_bytes(b"changed after candidate verification")
            with self.assertRaisesRegex(ValueError, "archive differs"):
                copy_candidate(root, receipt, root, "linux/amd64", "komodo-fixture:changed")
