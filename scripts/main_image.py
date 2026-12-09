"""Promote the tested, signed Container distribution candidate for protected main."""

import json
import os
from pathlib import Path
import re
import tempfile
import tomllib

import container_registry as registry
import public_evidence
from container_release import ARCHIVE, INDEX, ROOT
from dockerhub_registry import SOURCE, Reader, tag_digest
from release import Git, GitHub
from release_artifacts import REPO, Packages, candidate_run, require

WORKFLOW = "container-distribution"
MAIN = "refs/heads/main"


def completed_candidate(event, *, event_name, repo, ref):
    require((event_name, repo, ref) == ("workflow_run", REPO, MAIN)
            and event["action"] == "completed", "expected a protected main workflow completion")
    run = event["workflow_run"]
    require(run["path"] == f".github/workflows/{WORKFLOW}.yml"
            and run["event"] in {"push", "workflow_dispatch"} and run["head_branch"] == "main"
            and run["repository"]["full_name"] == REPO and (run.get("head_repository") or {}).get("full_name") == REPO
            and run["status"] == "completed" and run["conclusion"] == "success"
            and re.fullmatch("[0-9a-f]{40}", run["head_sha"])
            and all(type(run[key]) is int and run[key] > 0 for key in ("id", "run_attempt")),
            "expected a successful upstream main Container distribution attempt")
    return run


def protected_main(github):
    branch = github.api("branches/main")
    require(branch["name"] == "main" and branch["protected"] is True
            and re.fullmatch("[0-9a-f]{40}", branch["commit"]["sha"]), "remote main must be protected")
    return branch["commit"]["sha"]


def superseded(git, reader, current, candidate):
    """Only a verified main index can establish the publication order."""
    if current is None or current == candidate["index_digest"]:
        return False
    published = public_evidence.verify_main(reader, current)["build"]
    if published["revision"] != candidate["revision"]:
        git.run("merge-base", "--is-ancestor", published["revision"], candidate["revision"])
        return False
    previous = published["run_number"], published["run_attempt"]
    incoming = candidate["run_number"], candidate["run_attempt"]
    require(previous != incoming, "two different main indexes claim the same workflow run and attempt")
    return previous > incoming


def promote(git, github, packages, reader):
    identity = packages.identity
    candidate = identity["container"]
    revision, identifier = candidate["revision"], candidate["index_digest"]
    if protected_main(github) != revision:
        print("Skipped GHCR latest because main advanced.")
        return None
    previous = tag_digest(reader, "latest")
    if superseded(git, reader, previous, candidate):
        print("Skipped GHCR latest because a newer build of this commit was published.")
        return None

    if previous != identifier:
        evidence = public_evidence.preflight(identity)
        auth = registry.access(write=True)
        raw = registry.read_manifest_bytes(identifier, auth, INDEX, identifier, allow_absent=True)
        if raw is None:
            raw = registry.stage(packages.oci_dir / ARCHIVE, candidate, auth)
            registry.put_manifest(identifier, auth, INDEX, raw)
        registry.remote_state(candidate, anonymous=True, reference=identifier)
        if evidence is None:
            public_evidence.publish(identity, packages.evidence_paths())

    proof = public_evidence.verify_public(reader, identity)
    if previous != identifier:
        for scope, workflow in (("native", "native-distribution"), ("oci", WORKFLOW)):
            run = identity[scope + "_run"]
            candidate_run(github, run["run_id"], revision, workflow, attempt=run["run_attempt"])
        require(tag_digest(reader, "latest") == previous, "GHCR latest changed during promotion")
        if protected_main(github) != revision:
            print("Skipped GHCR latest because main advanced during staging.")
            return None
        registry.write_index_tag("latest", auth, raw, previous=previous)

    image = registry.remote_state(candidate, anonymous=True)
    require(image and tag_digest(reader, "latest") == identifier, "GHCR latest differs from the verified main index")
    return {"revision": revision, "digest": identifier, "source_sha256": candidate["source_sha256"],
            "evidence_digest": proof["manifest_digest"]}


def main():
    run = completed_candidate(json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes()),
                              event_name=os.environ["GITHUB_EVENT_NAME"], repo=os.environ["GITHUB_REPOSITORY"],
                              ref=os.environ["GITHUB_REF"])
    git, github = Git(ROOT), GitHub()
    git.origin()
    revision = run["head_sha"]
    if protected_main(github) != revision:
        print("Skipped GHCR latest because main advanced before candidate verification.")
        return
    version = tomllib.loads(git.source("Cargo.toml", revision))["package"]["version"]
    with tempfile.TemporaryDirectory(prefix="komodo-main-") as directory:
        packages = Packages.download(github, Path(directory), revision, version, None, run["id"],
                                     main_attempt=run["run_attempt"])
        print(json.dumps(packages.identity, indent=2), flush=True)
        published = promote(git, github, packages, Reader(SOURCE, {}))
    if published:
        print(json.dumps(published, indent=2))
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            for name, value in published.items():
                print(f"{name}={value}", file=output)


if __name__ == "__main__":
    main()
