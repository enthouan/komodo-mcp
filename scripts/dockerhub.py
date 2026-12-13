#!/usr/bin/env python3
"""Preview or publish Docker Hub tags from an independently verified GHCR image."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from container_release import INDEX, check, describe, digest, main_build, public_ref
from dockerhub_registry import DESTINATION, SOURCE, Missing, Reader, evidence_graph, graph, repository_public, tag_digest
import public_evidence
from main_image import superseded
from release_artifacts import verify_tag_sources
from release import Git, GitHub, find_release, packaged_notes, version_info

ROOT = Path(__file__).resolve().parents[1]


def readback(operation, inspect, sleep=time.sleep):
    """One mutation, followed only by reads, even when the mutation's response is lost."""
    try:
        operation()
    except (OSError, subprocess.SubprocessError):
        pass
    for attempt in range(4):
        try:
            return inspect()
        except (Missing, OSError, RuntimeError, subprocess.SubprocessError):
            if attempt == 3:
                raise
            sleep(2 ** attempt)


def equivalent(source, target):
    if source == target:
        return
    for key, attached in target["referrers"].items():
        check(key in source["referrers"] and set(attached) <= set(source["referrers"][key]),
              "unexpected destination referrer; inspect both registries before recovery")
    if any(set(links) - set(target["referrers"].get(key, [])) for key, links in source["referrers"].items()):
        raise Missing("Docker Hub is missing source referrers")
    raise ValueError("destination graph differs from GHCR")


class DockerHubPublisher:
    def __init__(self, args, directory):
        self.main = args.tag == "latest"
        self.version, self.revision, self.identifier = None, args.revision, args.digest
        self.hub_tag = "latest"
        self.legacy_receipt = args.legacy_receipt
        if self.main:
            check(not args.tag_object and not self.legacy_receipt, "main publishing has no release tag object")
        else:
            check(args.tag.startswith("v"), "expected a v-prefixed release tag")
            self.version = args.tag[1:]
            self.hub_tag = public_ref(self.version).rsplit(":", 1)[1][1:]
            check(version_info(self.version)[0] >= (1, 0, 0), "Docker Hub publishing starts at v1.0.0")
        check(re.fullmatch(r"[a-f0-9]{40}", self.revision) and digest(self.identifier), "invalid source identity")
        self.git, self.github = Git(ROOT), GitHub()
        self.directory = directory
        self.env = {}
        for role in ("anonymous", "writer"):
            path = directory / (role + ".json")
            path.write_text(json.dumps({"incDockerCred": False, "incDockerCert": False}))
            self.env[role] = {"PATH": os.environ["PATH"], "REGCTL_CONFIG": str(path),
                              "HOME": str(directory), "DOCKER_CONFIG": str(directory)}
        self.source = Reader(SOURCE, self.env["anonymous"])
        self.hub = Reader(DESTINATION, self.env["anonymous"])
        self.tag_object = args.tag_object
        self.source_sha256 = args.source_sha256
        self.evidence_digest = args.evidence_digest
        check(re.fullmatch(r"[0-9a-f]{64}", self.source_sha256) and digest(self.evidence_digest),
              "invalid receipt source or evidence digest")
        self.evidence_tag = public_evidence.location(self.identifier)

    def release_state(self):
        expected = self.git.metadata(self.version, self.revision)
        self.git.accepted_main(self.revision)
        oid = self.git.remote_tag(expected["tag"], self.revision)
        check(oid and (not self.tag_object or oid == self.tag_object), "annotated release tag is missing or changed")
        self.tag_object = oid
        releases = self.github.releases()
        expected = packaged_notes(expected, self.revision, self.identifier, dockerhub_mirror=self.legacy_receipt)
        release = find_release(releases, expected)
        check(release and not release["draft"] and release["published_at"], "expected a published release")
        self.release = release

    def read_public_source(self):
        check(not self.github.assets(self.release["id"]), "expected zero uploaded release assets")
        verify_tag_sources(self.release, self.revision)

    def verify_evidence(self, reader, identity):
        if self.main:
            proof = public_evidence.verify_main(reader, self.identifier, self.source_sha256,
                                                revision=self.revision, version=self.version)
            check(proof["platforms"] == identity["platforms"], "signed main platforms differ from the selected index")
            return proof["manifest_digest"]
        return public_evidence.verify_mirror(reader, self.version, self.revision, self.identifier,
                                             identity["platforms"], self.source_sha256)["manifest_digest"]

    def checked_evidence(self, expected_graph, identity):
        expected = expected_graph["manifest_digest"]
        observed = tag_digest(self.hub, self.evidence_tag)
        if observed is None:
            raise Missing("Docker Hub has no evidence tag for this index")
        check(observed == expected, "conflicting immutable Docker Hub evidence manifest")
        check(self.verify_evidence(self.hub, identity) == expected, "Docker Hub evidence changed during verification")
        equivalent(expected_graph, evidence_graph(self.hub, expected, self.identifier))
        return observed

    def source_graph(self):
        if self.main:
            raw = self.source.manifest(self.identifier)
            check(describe(raw) == self.identifier, "GHCR main index differs from the selected digest")
            build = main_build(json.loads(raw))
            check(build["revision"] == self.revision, "GHCR main index has the wrong source revision")
            self.version = build["version"]
            self.build = build | {"index_digest": self.identifier}
        else:
            check(tag_digest(self.source, "v" + self.hub_tag) == self.identifier,
                  "GHCR version differs from the verified release digest")
            if not self.legacy_receipt and not version_info(self.version)[1]:
                check(tag_digest(self.source, self.hub_tag) == self.identifier,
                      "GHCR numeric version differs from the verified release digest")
        return graph(self.source, self.identifier, self.version, self.revision,
                     evidence_digest=self.evidence_digest, main=self.main)

    def exact(self):
        current = tag_digest(self.hub, self.hub_tag)
        check(current is None or current == self.identifier, "conflicting immutable Docker Hub version digest")
        return current

    def checked_destination(self, source):
        if not self.main and not self.exact():
            raise Missing("Docker Hub exact tag has not appeared")
        identity = graph(self.hub, self.identifier, self.version, self.revision,
                         evidence_digest=self.evidence_digest, main=self.main)
        equivalent(source, identity)
        return identity

    def main_is_current(self):
        observed = tag_digest(self.source, "latest")
        check(observed is not None, "public GHCR latest is missing")
        return observed == self.identifier

    def recheck_before_write(self):
        if self.main:
            check(self.main_is_current(), "GHCR latest changed during Docker Hub publishing")
        else:
            self.release_state()

    def writer(self, *args, data=None):
        subprocess.run(["regctl", *args], env=self.env["writer"], input=data, check=True,
                       stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=900)

    def login(self):
        token = os.environ.get("DOCKERHUB_TOKEN")
        check(token, "configure the dedicated dockerhub environment token")
        account = os.environ.get("DOCKERHUB_USERNAME") or "enthouan"
        check(re.fullmatch("[a-z0-9][a-z0-9_-]{0,63}", account), "invalid dockerhub environment username")
        self.writer("registry", "login", "docker.io", "--user", account, "--pass-stdin", data=token.encode())

    def copy(self):
        target = "@" + self.identifier if self.main else ":" + self.hub_tag
        self.writer("image", "copy", "--force-recursive", "--referrers", SOURCE + "@" + self.identifier,
                    DESTINATION + target)

    def copy_evidence(self, identifier):
        self.writer("image", "copy", "--force-recursive", "--referrers", SOURCE + "@" + identifier,
                    DESTINATION + ":" + self.evidence_tag)

    def put_latest(self, raw):
        self.writer("manifest", "put", DESTINATION + ":latest", "--content-type", INDEX, data=raw)


def reconcile(publisher, write):
    if publisher.main and not publisher.main_is_current():
        result = {"dockerhub_status": "superseded", "digest": publisher.identifier, "tag": "latest"}
        print(json.dumps(result))
        return result
    source = publisher.source_graph()
    proof = publisher.verify_evidence(publisher.source, source)
    check(proof == publisher.evidence_digest, "GHCR evidence differs from the verified manifest identity")
    attachments = evidence_graph(publisher.source, proof, publisher.identifier)
    try:
        publisher.checked_evidence(attachments, source)
        copy_proof = False
    except Missing:
        copy_proof = True
    current = tag_digest(publisher.hub, "latest") if publisher.main else publisher.exact()
    try:
        identity = publisher.checked_destination(source)
        copy = False
    except Missing:
        copy = True
    advance = publisher.main and current != publisher.identifier
    if advance and current:
        # Authenticate the previous Hub digest against the primary's durable proof.
        # A partial mirror may itself be missing the evidence tag.
        check(not superseded(publisher.git, publisher.source, current, publisher.build),
              "Docker Hub already serves a newer main build")
    plan = {"tag": "latest" if publisher.main else "v" + publisher.version, "version": publisher.version,
            "revision": publisher.revision, "tag_object": publisher.tag_object,
            "source": SOURCE, "verified_source": source, "destination": DESTINATION, "destination_tag": publisher.hub_tag,
            "source_sha256": publisher.source_sha256, "verified_evidence": attachments,
            "evidence_manifest": proof, "copy_or_repair_evidence": copy_proof,
            "current_destination": current, "copy_or_repair_image": copy, "advance_latest": advance}
    print(json.dumps(plan, indent=2), flush=True)
    if not write:
        if publisher.main and not publisher.main_is_current():
            return {**plan, "dockerhub_status": "superseded"}
        return plan
    if copy or copy_proof or advance:
        publisher.login()
    if copy:
        publisher.recheck_before_write()
        try:
            identity = publisher.checked_destination(source)
        except Missing:
            identity = readback(publisher.copy, lambda: publisher.checked_destination(source))
    if copy_proof:
        publisher.recheck_before_write()
        try:
            publisher.checked_evidence(attachments, source)
        except Missing:
            readback(lambda: publisher.copy_evidence(proof), lambda: publisher.checked_evidence(attachments, source))
    publisher.checked_evidence(attachments, identity)
    if advance:
        raw = publisher.hub.manifest(publisher.identifier)
        check(describe(raw) == publisher.identifier, "staged main index differs before latest update")
        check(tag_digest(publisher.hub, "latest") == current, "Docker Hub latest changed during staging")
        publisher.recheck_before_write()

        def checked_latest():
            observed = tag_digest(publisher.hub, "latest")
            if observed == current:
                raise Missing("latest update has not appeared")
            check(observed == publisher.identifier, "unexpected latest digest after write")
            return observed

        readback(lambda: publisher.put_latest(raw), checked_latest)
    check(tag_digest(publisher.hub, publisher.hub_tag) == publisher.identifier, "Docker Hub tag differs after verification")
    if publisher.main:
        check(publisher.main_is_current(), "GHCR latest changed before final Docker Hub read-back")
    verified = {"dockerhub_status": "verified", "verified_hub": identity}
    print(json.dumps(verified, indent=2))
    return {**plan, **verified}


def eligible(plan):
    if plan.get("dockerhub_status") == "superseded":
        return False
    return (plan["tag"] != "latest" or plan["copy_or_repair_image"]
            or plan["copy_or_repair_evidence"] or plan["advance_latest"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["preview", "publish"])
    parser.add_argument("--tag", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--digest", required=True)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--evidence-digest", required=True)
    parser.add_argument("--tag-object", help="original annotated tag object from the preview")
    parser.add_argument("--legacy-receipt", action="store_true", help="use the original v5 release note and tag contract")
    args = parser.parse_args()
    if args.tag != "latest":
        check(args.tag_object and re.fullmatch("[0-9a-f]{40}", args.tag_object), "expected the original annotated tag object")
    with tempfile.TemporaryDirectory(prefix="komodo-hub-") as directory:
        publisher = DockerHubPublisher(args, Path(directory))
        repository_public()
        if not publisher.main:
            publisher.release_state()
            publisher.read_public_source()
        plan = reconcile(publisher, args.mode == "publish")
        if args.mode == "preview" and os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as out:
                print("tag_object=" + (publisher.tag_object or ""), file=out)
                print("eligible=" + str(eligible(plan)).lower(), file=out)


if __name__ == "__main__":
    main()
