"""Select exact protected-main inputs for an event-driven main image recovery."""

import json
import os
from pathlib import Path
import re
import sys
import tempfile

from container_release import ROOT
from distribution import LINUX_TARGETS, load_manifest
from release import Git, GitHub
from release_artifacts import (REPO, ArtifactUnavailable, acquire_run_artifact, candidate_names,
                               candidate_run, recovery_build, require)
import stable_evidence

MAIN = "refs/heads/main"
NATIVE = "native-distribution"
CONTAINER = "container-distribution"


def protected_main(github):
    branch = github.api("branches/main")
    require(branch["name"] == "main" and branch["protected"] is True
            and re.fullmatch("[0-9a-f]{40}", branch["commit"]["sha"]), "remote main must be protected")
    return branch["commit"]["sha"]


def check_context(git, event, workflow):
    """The checkout and signer always use github.sha, never an operator-supplied ref."""
    env = os.environ
    revision = env["GITHUB_SHA"]
    require(env["GITHUB_REPOSITORY"] == event["repository"]["full_name"] == REPO
            and env["GITHUB_REF"] == MAIN and env["GITHUB_REF_PROTECTED"] == "true"
            and env["PUBLISH_MAIN_IMAGES"] == "true"
            and env["GITHUB_WORKFLOW_REF"] == f"{REPO}/.github/workflows/{workflow}.yml@{MAIN}"
            and re.fullmatch("[a-f0-9]{40}", revision)
            and env["GITHUB_WORKFLOW_SHA"] == revision == git.run("rev-parse", "HEAD"),
            "expected enabled upstream workflow on protected main at the exact checkout")
    git.origin()
    if env["GITHUB_EVENT_NAME"] == "workflow_dispatch":
        key = "revision" if workflow == "main-image" else "recovery_revision"
        require(event["ref"] in {"main", MAIN} and event["inputs"][key] == revision,
                "request must confirm the full protected main revision")
    else:
        require(workflow == "main-image" and env["GITHUB_EVENT_NAME"] == "workflow_run",
                "unexpected main recovery event")
    return revision


def matching_runs(github, revision, workflow):
    runs = github.api(f"actions/workflows/{workflow}.yml/runs?head_sha={revision}&branch=main&per_page=100",
                      pages=True, key="workflow_runs")
    matches = []
    for run in runs:
        if (run["head_sha"] == revision and run["head_branch"] == "main"
                and run["path"] == f".github/workflows/{workflow}.yml"
                and run["event"] in {"push", "workflow_dispatch"}
                and run["repository"]["full_name"] == REPO
                and (run.get("head_repository") or {}).get("full_name") == REPO):
            require(all(type(run[k]) is int and run[k] > 0 for k in ("id", "run_number", "run_attempt")),
                    "invalid Actions candidate identity")
            matches.append(run)
    return sorted(matches, key=lambda run: (run["run_number"], run["run_attempt"]), reverse=True)


def verified_native(github, revision, version, run):
    selected = candidate_run(github, run["id"], revision, NATIVE, attempt=run["run_attempt"])
    with tempfile.TemporaryDirectory(prefix="komodo-native-") as tmp:
        native, evidence = Path(tmp) / "native", Path(tmp) / "evidence"
        identity = acquire_run_artifact(github, native, selected, "komodo-mcp-distribution-" + revision,
                                        set(candidate_names(version, 2)) | {"distribution-manifest.json"})
        manifest = load_manifest(native, revision=revision, version=version, targets=LINUX_TARGETS,
                                 run_id=selected["id"], run_attempt=selected["run_attempt"])
        acquire_run_artifact(github, evidence, selected,
                             f"komodo-mcp-evidence-native-{revision}-{selected['run_attempt']}",
                             set(stable_evidence.names("native")))
        stable_evidence.verify("native", evidence, version, revision, stable_evidence.subjects("native", manifest),
                               run=identity)
    return {"build": "container", "revision": revision, "native_run": selected["id"],
            "native_attempt": selected["run_attempt"], "native_artifact": identity["artifact_id"],
            "native_digest": identity["artifact_digest"]}


def next_build(github, revision, version, completed):
    if completed:
        # Never turn a bad completion into a self-triggering rebuild loop.
        return verified_native(github, revision, version, completed)
    runs = matching_runs(github, revision, NATIVE)
    if any(r["status"] != "completed" and recovery_build(r) for r in runs):
        print("A native recovery is queued for this revision.")
        return None
    for run in runs:
        if run["status"] == "completed" and run["conclusion"] == "success":
            try:
                return verified_native(github, revision, version, run)
            except ArtifactUnavailable as error:
                print(error)
    return {"build": "native", "revision": revision}


if __name__ == "__main__":
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
    revision = check_context(Git(ROOT), event, sys.argv[1])
    require(protected_main(GitHub()) == revision, "main advanced before the requested build")
