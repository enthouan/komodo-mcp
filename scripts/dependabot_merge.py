"""Recheck Dependabot evidence from protected main and squash one exact PR head."""

import json
import os
from pathlib import Path
import subprocess
from urllib.parse import urlencode

from dependabot_policy import BOT, COORDINATOR, POLICY, SHA, signed_changes
from release import GitHub, REPO, ReleaseError, require
from release_artifacts import CommandError

CHECKS = {
    POLICY: ("Dependabot Policy", "Dependabot {number} at {head}"),
    ".github/workflows/ci.yml": ("CI", "check"),
    ".github/workflows/benchmark.yml": ("Inventory benchmark", "benchmark-smoke"),
    ".github/workflows/website.yml": ("Website", "website"),
}
IDENTITY = ("workflow_id", "id", "run_number", "run_attempt")
REVIEWS = """
query($number: Int!) {
  repository(owner: "enthouan", name: "komodo-mcp") {
    pullRequest(number: $number) {
      headRefOid baseRefOid reviewDecision
      reviewRequests(first: 1) { totalCount }
      latestOpinionatedReviews(first: 100) { pageInfo { hasNextPage } nodes { state } }
      reviewThreads(first: 100) { pageInfo { hasNextPage } nodes { isResolved } }
    }
  }
}
"""


def trusted_base(env, checkout):
    require(env["GITHUB_EVENT_NAME"] == "workflow_run" and env["GITHUB_REPOSITORY"] == REPO
            and env["GITHUB_REF"] == "refs/heads/main" and env["GITHUB_REF_PROTECTED"] == "true"
            and env["PUBLISH_MAIN_IMAGES"] == "true"
            and env["GITHUB_WORKFLOW_REF"] == f"{REPO}/{COORDINATOR}@refs/heads/main"
            and SHA.fullmatch(checkout) and checkout == env["GITHUB_SHA"] == env["GITHUB_WORKFLOW_SHA"],
            "expected trusted coordinator on protected main")
    return checkout


def successful(item):
    return item["status"] == "completed" and item["conclusion"] == "success"


def complete(response, key):
    items = response[key]
    require(len(items) == response["total_count"], "incomplete Actions results")
    return items


def canonical(run, path, head, branch):
    return (run["path"] == path and run["name"] == CHECKS[path][0] and successful(run)
            and run["event"] == "pull_request" and run["actor"]["login"] == BOT
            and run["repository"]["full_name"] == run["head_repository"]["full_name"] == REPO
            and run["head_branch"] == branch and run["head_sha"] == head
            and all(type(run[key]) is int and run[key] > 0 for key in IDENTITY))


def associated(run, number, head, base):
    # GitHub sometimes omits the association. Independently require a unique
    # open PR and an exact PR-number/head-specific policy job.
    prs = run["pull_requests"]
    return prs == [] or (len(prs) == 1 and prs[0]["number"] == number
                         and prs[0]["head"]["sha"] == head and prs[0]["base"]["ref"] == "main"
                         and prs[0]["base"]["sha"] == base)


def passed(github, path, trigger, number, base):
    head, branch = trigger["head_sha"], trigger["head_branch"]
    query = urlencode(dict(event="pull_request", head_sha=head, branch=branch, per_page=100))
    # Never filter for success. A failed or pending attempt supersedes an older green run.
    runs = complete(github.api(f"actions/workflows/{Path(path).name}/runs?{query}"), "workflow_runs")
    if not runs or len({row["run_number"] for row in runs}) != len(runs):
        return False
    run = max(runs, key=lambda row: row["run_number"])
    if not canonical(run, path, head, branch) or not associated(run, number, head, base):
        return False
    if path == trigger["path"] and any(run[key] != trigger[key] for key in IDENTITY):
        return False
    run_id, attempt = run["id"], run["run_attempt"]
    jobs = complete(github.api(f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100"), "jobs")
    name = CHECKS[path][1].format(number=number, head=head)
    matches = [job for job in jobs if job["name"] == name]
    if len(matches) != 1:
        return False
    job = matches[0]
    if not (successful(job) and job["head_sha"] == head
            and job["run_id"] == run_id and job["run_attempt"] == attempt):
        return False
    if path == POLICY:
        marker = [s for s in job["steps"] if s["name"] == "Eligible for automatic merge"]
        return len(marker) == 1 and successful(marker[0])
    return True


def reviewed(github, number, head, base):
    response = json.loads(github.call("api", "graphql", "-f", "query=" + REVIEWS, "-F", f"number={number}"))
    require(not response.get("errors"), "incomplete review query")
    pr = response["data"]["repository"]["pullRequest"]
    threads, reviews = pr["reviewThreads"], pr["latestOpinionatedReviews"]
    return (pr["headRefOid"] == head and pr["baseRefOid"] == base
            and pr["reviewDecision"] in (None, "APPROVED") and pr["reviewRequests"]["totalCount"] == 0
            and threads["pageInfo"]["hasNextPage"] is False and reviews["pageInfo"]["hasNextPage"] is False
            and all(thread["isResolved"] is True for thread in threads["nodes"])
            and all(review["state"] == "APPROVED" for review in reviews["nodes"]))


def current(github, number, branch, head, base):
    pr = github.api(f"pulls/{number}")
    main = github.api("branches/main")
    return (main["protected"] is True and main["commit"]["sha"] == base
            and pr["number"] == number and pr["state"] == "open" and pr["merged"] is False
            and pr["user"]["login"] == BOT and pr["draft"] is False and pr["commits"] == 1
            and pr["head"]["repo"]["full_name"] == pr["base"]["repo"]["full_name"] == REPO
            and pr["head"]["ref"] == branch and pr["head"]["sha"] == head
            and pr["base"]["ref"] == "main" and pr["base"]["sha"] == base
            and pr["mergeable"] is True and pr["mergeable_state"] == "clean")


def merge(github, event, base):
    run = event["workflow_run"]
    head, branch = run["head_sha"], run["head_branch"]
    if not (event["action"] == "completed" and event["repository"]["full_name"] == REPO
            and SHA.fullmatch(head) and branch.startswith("dependabot/")
            and run["path"] in CHECKS and canonical(run, run["path"], head, branch)):
        return None
    query = urlencode(dict(state="open", base="main", head=f"enthouan:{branch}"))
    candidates = github.api(f"pulls?{query}")
    if len(candidates) != 1:
        return None
    number = candidates[0]["number"]
    require(type(number) is int and number > 0, "invalid PR number")
    if not associated(run, number, head, base):
        return None
    try:
        signed_changes(github, base, head, branch)
    except CommandError:
        raise
    except ReleaseError as error:
        print(f"Manual review required ({error}).")
        return None
    for path in CHECKS:
        if not passed(github, path, run, number, base):
            print(f"No eligible result for {path}.")
            return None
    if not reviewed(github, number, head, base) or not current(github, number, branch, head, base):
        return None

    # GitHub checks the supplied head and enforces strict branch protection at PUT.
    result = json.loads(github.call("api", "--method", "PUT", f"repos/{REPO}/pulls/{number}/merge",
                                    "-f", f"sha={head}", "-f", "merge_method=squash"))
    revision = result["sha"]
    require(result["merged"] is True and SHA.fullmatch(revision) and revision not in (base, head),
            "no confirmed squash SHA. Check the PR and publication runs before recovery")
    return revision


if __name__ == "__main__":
    base = trusted_base(os.environ, subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip())
    revision = merge(GitHub(), json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text()), base)
    if revision:
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            print(f"revision={revision}", file=output)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print(f"Squashed as {revision}." if revision else
              "No merge. Check the PR, dependency policy, latest attempts and branch protection.", file=summary)
