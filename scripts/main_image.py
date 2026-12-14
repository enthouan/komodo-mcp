"""Recover or promote a tested, signed image of protected main."""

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
from release_artifacts import REPO, ArtifactUnavailable, Packages, candidate_run, recovery_build, require
from main_recovery import CONTAINER, MAIN, NATIVE, check_context, matching_runs, next_build, protected_main


def completed_candidate(event, *, event_name, repo, ref):
    require((event_name, repo, ref) == ("workflow_run", REPO, MAIN)
            and event["action"] == "completed", "expected a protected main workflow completion")
    run = event["workflow_run"]
    require(run["path"] == f".github/workflows/{CONTAINER}.yml" and run["event"] in {"push", "workflow_dispatch"}
            and run["head_branch"] == "main"
            and run["repository"]["full_name"] == REPO and (run.get("head_repository") or {}).get("full_name") == REPO
            and run["status"] == "completed" and run["conclusion"] == "success"
            and re.fullmatch("[0-9a-f]{40}", run["head_sha"])
            and all(type(run[key]) is int and run[key] > 0 for key in ("id", "run_attempt")),
            "expected a successful upstream main distribution attempt")
    return run


def recovery_completion(github, revision, inputs):
    """Bind a continuation to the exact successful run. Never fall back to rebuilding its inputs."""
    workflow = inputs.get("distribution", "")
    run_id = inputs.get("distribution_run", "")
    attempt = inputs.get("distribution_attempt", "")
    if not any((workflow, run_id, attempt)):
        return None, None
    require(workflow in (NATIVE, CONTAINER)
            and all(isinstance(n, str) and re.fullmatch("[1-9][0-9]{0,19}", n) for n in (run_id, attempt)),
            "expected a complete recovery workflow, run and attempt")
    selected = candidate_run(github, int(run_id), revision, workflow, attempt=int(attempt))
    require(recovery_build(selected), "expected a main recovery distribution")
    return (selected, None) if workflow == NATIVE else (None, selected)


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
        for scope, workflow in (("native", NATIVE), ("oci", CONTAINER)):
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


def promote_run(git, github, reader, revision, version, run):
    with tempfile.TemporaryDirectory(prefix="komodo-main-") as directory:
        packages = Packages.download(github, Path(directory), revision, version, None, run["id"],
                                     main_attempt=run["run_attempt"])
        print(json.dumps(packages.identity, indent=2), flush=True)
        return promote(git, github, packages, reader)


def published_main(git, reader, revision, version):
    identifier = tag_digest(reader, "latest")
    if not identifier:
        return None
    proof = public_evidence.verify_main(reader, identifier)
    build = proof["build"]
    if build["revision"] != revision:
        git.run("merge-base", "--is-ancestor", build["revision"], revision)
        return None
    require(build["version"] == version, "published version differs from the selected revision")
    require(tag_digest(reader, "latest") == identifier, "GHCR latest changed during recovery")
    print(json.dumps(proof, indent=2))
    return {"revision": revision, "digest": identifier, "evidence_digest": proof["manifest_digest"],
            "source_sha256": proof["native"]["subjects"][f"komodo-mcp-v{version}-source.tar.gz"]}


def reconcile(git, github, reader, event):
    revision = check_context(git, event, "main-image")
    if os.environ["GITHUB_EVENT_NAME"] == "workflow_run":
        native = None
        run = completed_candidate(event, event_name=os.environ["GITHUB_EVENT_NAME"],
                                  repo=os.environ["GITHUB_REPOSITORY"], ref=os.environ["GITHUB_REF"])
        if revision != run["head_sha"]:
            print("Skipped completion from a superseded revision.")
            return None
        container = candidate_run(github, run["id"], revision, CONTAINER, attempt=run["run_attempt"])
        require(container["event"] == run["event"] and container["run_number"] == run["run_number"],
                "completion differs from the selected Actions run")
        if recovery_build(container):
            print("Recovery builds explicitly dispatch their own continuation.")
            return None
    else:
        native, container = recovery_completion(github, revision, event["inputs"])
    if protected_main(github) != revision:
        print("Skipped publication because main advanced.")
        return None
    version = tomllib.loads(git.source("Cargo.toml", revision))["package"]["version"]
    if container and not recovery_build(container):
        # Ordinary pushes and intentional exact-input builds own their original attempt.
        return promote_run(git, github, reader, revision, version, container)
    if published := published_main(git, reader, revision, version):
        if protected_main(github) != revision:
            print("Skipped recovery because main advanced during evidence verification.")
            return None
        return published
    if container:
        return promote_run(git, github, reader, revision, version, container)

    runs = matching_runs(github, revision, CONTAINER)
    if any(r["status"] != "completed" for r in runs):
        print("An existing container build will signal completion.")
        return None
    for run in runs:
        if run["conclusion"] == "success":
            try:
                return promote_run(git, github, reader, revision, version, run)
            except ArtifactUnavailable as error:
                print(error)
    return next_build(github, revision, version, native)


def main():
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
    result = reconcile(Git(ROOT), GitHub(), Reader(SOURCE, {}), event)
    if result:
        print(json.dumps(result, indent=2))
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            for name, value in result.items():
                print(f"{name}={value}", file=output)


if __name__ == "__main__":
    main()
