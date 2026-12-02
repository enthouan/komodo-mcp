#!/usr/bin/env python3
"""Preview or publish Docker Hub tags from an independently verified GHCR release."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from container_release import INDEX, REPOSITORY, check, describe, digest, public_ref
from dockerhub_registry import DESTINATION, SOURCE, Missing, Reader, evidence_graph, graph, repository_public, tag_digest
import public_evidence
from release_artifacts import download_url, matches_download_url, verify_public_source
from release import Git, GitHub, find_release, packaged_notes, stable_policy, verify_latest, version_info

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
        self.version, self.revision, self.identifier = args.tag[1:], args.revision, args.digest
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
        expected = packaged_notes(expected, self.revision, self.identifier)
        release = find_release(releases, expected)
        check(release and not release["draft"] and release["published_at"], "expected a published release")
        self.release_id = release["id"]
        latest_id = verify_latest(self.github, expected, release, releases)
        stable, newer = stable_policy(releases, expected)
        eligible = not expected["prerelease"] and not newer and latest_id == release["id"]
        return eligible, stable

    def read_public_source(self):
        name = f"komodo-mcp-v{self.version}-source.tar.gz"
        url = download_url(self.version, name)
        assets = self.github.assets(self.release_id)
        check(len(assets) == 1 and assets[0]["name"] == name, "expected exactly one uploaded source archive")
        asset = assets[0]
        check(asset["state"] == "uploaded" and matches_download_url(asset["browser_download_url"], url),
              "unexpected release source location")
        checksum = asset.get("digest")
        if checksum is None:
            checksum = "sha256:" + self.github.asset_hash(asset["id"])
        check(checksum == "sha256:" + self.source_sha256, "public source differs from verified release receipt")
        verify_public_source({"bytes": asset["size"], "url": url, "sha256": self.source_sha256})

    def verify_evidence(self, reader, identity):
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

    def check_first_version(self):
        if self.version != "1.0.0":
            baseline = tag_digest(self.hub, "1.0.0")
            check(baseline and baseline == tag_digest(self.source, "v1.0.0"),
                  "publish and verify v1.0.0 on Docker Hub before later versions")

    def source_graph(self):
        check(tag_digest(self.source, "v" + self.hub_tag) == self.identifier,
              "GHCR version differs from the verified release digest")
        return graph(self.source, self.identifier, self.version, self.revision, evidence_digest=self.evidence_digest)

    def exact(self):
        current = tag_digest(self.hub, self.hub_tag)
        check(current is None or current == self.identifier, "conflicting immutable Docker Hub version digest")
        return current

    def checked_destination(self, source):
        if not self.exact():
            raise Missing("Docker Hub exact tag has not appeared")
        identity = graph(self.hub, self.identifier, self.version, self.revision, evidence_digest=self.evidence_digest)
        equivalent(source, identity)
        return identity

    def latest(self):
        eligible, stable = self.release_state()
        current = tag_digest(self.hub, "latest")
        if not eligible or current == self.identifier:
            return current, False
        if current is not None:
            # A mismatched alias can only move forward from another verified, older version pin.
            target = version_info(self.version)[0]
            older = (r["tag_name"][1:] for r in stable if version_info(r["tag_name"][1:])[0] < target)
            for version in older:
                tag = public_ref(version).rsplit(":", 1)[1]
                if tag_digest(self.source, tag) == current and tag_digest(self.hub, tag[1:]) == current:
                    break
            else:
                raise ValueError("latest does not identify an older release published to Docker Hub")
        return current, True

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
        self.writer("image", "copy", "--force-recursive", "--referrers", SOURCE + "@" + self.identifier,
                    DESTINATION + ":" + self.hub_tag)

    def copy_evidence(self, identifier):
        self.writer("image", "copy", "--force-recursive", "--referrers", SOURCE + "@" + identifier,
                    DESTINATION + ":" + self.evidence_tag)

    def put_latest(self, raw):
        self.writer("manifest", "put", DESTINATION + ":latest", "--content-type", INDEX, data=raw)


def reconcile(publisher, write):
    publisher.check_first_version()
    source = publisher.source_graph()
    proof = publisher.verify_evidence(publisher.source, source)
    check(proof == publisher.evidence_digest, "GHCR evidence differs from verified release receipt")
    attachments = evidence_graph(publisher.source, proof, publisher.identifier)
    try:
        publisher.checked_evidence(attachments, source)
        copy_proof = False
    except Missing:
        copy_proof = True
    exact = publisher.exact()
    try:
        identity = publisher.checked_destination(source)
        copy = False
    except Missing:
        copy = True
    latest, advance = publisher.latest()
    plan = {"tag": "v" + publisher.version, "revision": publisher.revision, "tag_object": publisher.tag_object,
            "source": SOURCE, "verified_source": source, "destination": DESTINATION, "exact_tag": publisher.hub_tag,
            "source_sha256": publisher.source_sha256, "verified_evidence": attachments,
            "evidence_manifest": proof, "copy_or_repair_evidence": copy_proof,
            "current_exact": exact, "current_latest": latest, "copy_or_repair_exact": copy, "advance_latest": advance}
    print(json.dumps(plan, indent=2), flush=True)
    if not write:
        return plan
    if copy or copy_proof or advance:
        publisher.login()
    if copy:
        publisher.release_state()
        try:
            identity = publisher.checked_destination(source)
        except Missing:
            identity = readback(publisher.copy, lambda: publisher.checked_destination(source))
    if copy_proof:
        publisher.release_state()
        try:
            publisher.checked_evidence(attachments, source)
        except Missing:
            readback(lambda: publisher.copy_evidence(proof), lambda: publisher.checked_evidence(attachments, source))
    publisher.checked_evidence(attachments, identity)
    raw = publisher.hub.manifest(publisher.hub_tag)
    check(describe(raw) == publisher.identifier, "immutable tag changed before latest decision")
    current, advance_now = publisher.latest()
    if advance_now:
        check(advance and current == latest, "latest state changed; preview Docker Hub publishing again")

        def checked_latest():
            observed = tag_digest(publisher.hub, "latest")
            if observed == current:
                raise Missing("latest update has not appeared")
            check(observed == publisher.identifier, "unexpected latest digest after write")
            return observed

        current = readback(lambda: publisher.put_latest(raw), checked_latest)
    print(json.dumps({"verified_hub": identity, "latest": current, "exact_tag": publisher.hub_tag}, indent=2))
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["preview", "publish"])
    parser.add_argument("--tag", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--digest", required=True)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--evidence-digest", required=True)
    parser.add_argument("--tag-object", help="original annotated tag object from the preview")
    args = parser.parse_args()
    check(args.tag.startswith("v"), "expected a v-prefixed release tag")
    if args.mode == "publish":
        check(args.tag_object and re.fullmatch("[0-9a-f]{40}", args.tag_object), "writer requires preview tag object")
    with tempfile.TemporaryDirectory(prefix="komodo-hub-") as directory:
        publisher = DockerHubPublisher(args, Path(directory))
        publisher.release_state()
        repository_public()
        publisher.read_public_source()
        plan = reconcile(publisher, args.mode == "publish")
        if args.mode == "preview" and os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as out:
                print("tag_object=" + plan["tag_object"], file=out)


if __name__ == "__main__":
    main()
