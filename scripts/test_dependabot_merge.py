"""Fixture-driven workflow_run coordination, guarded squash and dispatch."""

import contextlib
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest
from urllib.parse import urlencode

import dependabot_merge as coordinator
from dependabot_policy import BOT, COORDINATOR, POLICY, REPO, ReleaseError
from release_artifacts import CommandError

ROOT = Path(__file__).resolve().parents[1]
BASE, HEAD, SQUASH, LATER = (x * 40 for x in "abcd")
BRANCH = "dependabot/cargo/cargo-compatible"
REPOSITORY = {"full_name": REPO}
GREEN = dict(status="completed", conclusion="success")
CI = ".github/workflows/ci.yml"
WEBSITE = ".github/workflows/website.yml"
BENCHMARK = ".github/workflows/benchmark.yml"


class Fixture:
    def __init__(self):
        self.calls = []
        self.candidates = [{"number": 14}]
        self.pr = dict(number=14, state="open", merged=False, draft=False, commits=1,
                       user=dict(login=BOT), head=dict(sha=HEAD, ref=BRANCH, repo=REPOSITORY),
                       base=dict(sha=BASE, ref="main", repo=REPOSITORY), mergeable=True, mergeable_state="clean")
        self.main = dict(protected=True, commit=dict(sha=BASE))
        self.commit = dict(sha=HEAD, author=dict(login=BOT), parents=[dict(sha=BASE)],
                           commit=dict(verification=dict(verified=True)))
        self.reviews = dict(headRefOid=HEAD, baseRefOid=BASE, reviewDecision=None,
                            reviewRequests=dict(totalCount=0),
                            latestOpinionatedReviews=dict(pageInfo=dict(hasNextPage=False), nodes=[]),
                            reviewThreads=dict(pageInfo=dict(hasNextPage=False), nodes=[dict(isResolved=True)]))
        self.trees = {rev: dict(truncated=False, tree=[
            dict(type="blob", mode="100644", path=POLICY, sha="e" * 40),
            dict(type="blob", mode="100644", path="Cargo.lock", sha=rev)]) for rev in (BASE, HEAD)}
        self.runs, self.jobs, self.paths = {}, {}, {}
        for index, (path, (name, job)) in enumerate(coordinator.CHECKS.items(), 1):
            run = dict(id=index, workflow_id=100 + index, run_number=22, run_attempt=2,
                       repository=REPOSITORY, head_repository=REPOSITORY, actor=dict(login=BOT),
                       pull_requests=[copy.deepcopy(self.pr)], event="pull_request",
                       name=name, path=path, head_sha=HEAD, head_branch=BRANCH, **GREEN)
            self.runs[path] = dict(total_count=1, workflow_runs=[run])
            self.jobs[path] = dict(total_count=1, jobs=[
                dict(name=job.format(number=14, head=HEAD), run_id=index, run_attempt=2, head_sha=HEAD,
                     steps=[dict(name="Eligible for automatic merge", **GREEN)] if path == POLICY else [], **GREEN)])
            query = urlencode(dict(event="pull_request", head_sha=HEAD, branch=BRANCH, per_page=100))
            self.paths[f"actions/workflows/{Path(path).name}/runs?{query}"] = self.runs[path]
            self.paths[f"actions/runs/{index}/attempts/2/jobs?per_page=100"] = self.jobs[path]
        self.result = dict(merged=True, sha=SQUASH)

    def run(self, path):
        return self.runs[path]["workflow_runs"][0]

    def job(self, path):
        return self.jobs[path]["jobs"][0]

    def event(self, path):
        return dict(action="completed", repository=REPOSITORY, workflow_run=copy.deepcopy(self.run(path)))

    def api(self, path):
        return {
            "pulls?state=open&base=main&head=enthouan%3Adependabot%2Fcargo%2Fcargo-compatible": self.candidates,
            "pulls/14": self.pr, "branches/main": self.main, "commits/" + HEAD: self.commit,
            f"git/trees/{BASE}?recursive=1": self.trees[BASE], f"git/trees/{HEAD}?recursive=1": self.trees[HEAD],
            **self.paths,
        }[path]

    def call(self, *args):
        if args[:2] == ("api", "graphql"):
            if args[-1] != "number=14":
                raise AssertionError(args)
            return json.dumps(dict(data=dict(repository=dict(pullRequest=self.reviews))))
        self.calls.append(args)
        if isinstance(self.result, Exception):
            raise self.result
        self.candidates.clear()
        return json.dumps(self.result)


class CoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def denied(self, fixture, event=None):
        self.assertIsNone(coordinator.merge(fixture, event or fixture.event(CI), BASE))
        self.assertEqual(fixture.calls, [])

    def test_each_completion_can_be_last_and_racing_completion_cannot_repeat_merge(self):
        for last in (CI, WEBSITE, BENCHMARK, POLICY):
            with self.subTest(last=last):
                f = Fixture()
                f.run(last).update(status="in_progress", conclusion=None)
                other = POLICY if last == CI else CI
                self.denied(f, f.event(other))
                f.run(last).update(GREEN)
                f.run(last)["pull_requests"] = []
                self.assertEqual(coordinator.merge(f, f.event(last), BASE), SQUASH)
                self.assertIsNone(coordinator.merge(f, f.event(other), BASE))
                self.assertEqual(f.calls, [("api", "--method", "PUT", f"repos/{REPO}/pulls/14/merge",
                                            "-f", f"sha={HEAD}", "-f", "merge_method=squash")])

    def test_only_upstream_protected_checkout(self):
        env = dict(GITHUB_EVENT_NAME="workflow_run", GITHUB_REPOSITORY=REPO, PUBLISH_MAIN_IMAGES="true",
                   GITHUB_REF="refs/heads/main", GITHUB_REF_PROTECTED="true",
                   GITHUB_WORKFLOW_REF=f"{REPO}/{COORDINATOR}@refs/heads/main",
                   GITHUB_SHA=BASE, GITHUB_WORKFLOW_SHA=BASE)
        self.assertEqual(coordinator.trusted_base(env, BASE), BASE)
        for key in env:
            with self.subTest(key=key), self.assertRaises(ReleaseError):
                coordinator.trusted_base(env | {key: HEAD}, BASE)
        with self.assertRaises(ReleaseError):
            coordinator.trusted_base(env, HEAD)

    def test_impostor_stale_and_failed_events(self):
        for change in (dict(actor=dict(login="other")), dict(head_repository=dict(full_name="fork")),
                       dict(path=COORDINATOR), dict(name="copy"), dict(event="push"), dict(conclusion="failure"),
                       dict(head_branch="ordinary"), dict(head_sha="short"), dict(pull_requests=[], run_attempt=1),
                       dict(id=55), dict(workflow_id=12), dict(run_number=1)):
            with self.subTest(change=change):
                f = Fixture()
                event = f.event(CI)
                event["workflow_run"].update(change)
                self.denied(f, event)

    def test_untrusted_or_outdated_pr(self):
        for change in (dict(user=dict(login="other")), dict(draft=True), dict(state="closed"),
                       dict(merged=True), dict(commits=2), dict(mergeable=None), dict(mergeable_state="blocked"),
                       dict(head=dict(sha=HEAD, ref=BRANCH, repo=dict(full_name="fork"))),
                       dict(head=dict(sha=LATER, ref=BRANCH, repo=REPOSITORY)),
                       dict(base=dict(sha=LATER, ref="main", repo=REPOSITORY))):
            with self.subTest(change=change):
                f = Fixture()
                f.pr.update(change)
                self.denied(f)
        for change in (dict(protected=False), dict(commit=dict(sha=LATER))):
            f = Fixture()
            f.main.update(change)
            self.denied(f)
        f = Fixture()
        f.candidates.append({"number": 15})
        self.denied(f)

    def test_untrusted_commit_changes_to_policy_or_benchmark(self):
        for change in (dict(author=None), dict(author=dict(login="human")), dict(sha=LATER),
                       dict(commit=dict(verification=dict(verified=False))), dict(parents=[dict(sha=LATER)]),
                       dict(parents=[dict(sha=BASE), dict(sha=HEAD)])):
            f = Fixture()
            f.commit.update(change)
            self.denied(f)
        for path in (POLICY, COORDINATOR, "scripts/dependabot_policy.py", "benchmarks/bench.py",
                     ".github/dependabot.yml", "src/main.rs"):
            f = Fixture()
            for rev in (BASE, HEAD):
                f.trees[rev]["tree"].append(dict(path=path, type="blob", mode="100644", sha=rev))
            self.denied(f)
        f = Fixture()
        f.trees[HEAD]["tree"][0]["mode"] = "120000"
        self.denied(f)
        f = Fixture()
        f.trees[HEAD]["truncated"] = True
        self.denied(f)

    def test_canonical_workflow_and_latest_exact_job_attempt(self):
        for path in (POLICY, CI, WEBSITE, BENCHMARK):
            for change in (dict(name="spoof"), dict(conclusion="skipped"), dict(run_id=8),
                           dict(run_attempt=1), dict(head_sha=LATER)):
                with self.subTest(path=path, change=change):
                    f = Fixture()
                    f.job(path).update(change)
                    self.denied(f)
            f = Fixture()
            f.runs[path]["workflow_runs"].append(f.run(path) | dict(run_number=23, conclusion="failure"))
            f.runs[path]["total_count"] = 2
            self.denied(f)
            f.runs[path]["workflow_runs"][1]["run_number"] = 22
            self.denied(f)
            f = Fixture()
            f.jobs[path].update(total_count=2, jobs=[f.job(path)] * 2)
            self.denied(f)
            f = Fixture()
            f.runs[path]["total_count"] = 2
            with self.assertRaises(ReleaseError):
                coordinator.merge(f, f.event(CI), BASE)
            self.assertFalse(f.calls)
        for change in (dict(path=CI), dict(head_sha=BASE), dict(event="push"),
                       dict(head_branch="other"), dict(actor=dict(login="other"))):
            f = Fixture()
            f.run(WEBSITE).update(change)
            self.denied(f)
        f = Fixture()
        f.run(BENCHMARK)["pull_requests"][0]["number"] = 15
        self.denied(f)
        f = Fixture()
        f.job(POLICY)["steps"][0]["conclusion"] = "skipped"
        self.denied(f)

    def test_review_and_conversation_blockers(self):
        for change in (dict(headRefOid=LATER), dict(baseRefOid=LATER), dict(reviewDecision="CHANGES_REQUESTED"),
                       dict(reviewDecision="REVIEW_REQUIRED"), dict(reviewRequests=dict(totalCount=1)),
                       dict(reviewThreads=dict(pageInfo=dict(hasNextPage=False), nodes=[dict(isResolved=False)])),
                       dict(reviewThreads=dict(pageInfo=dict(hasNextPage=True), nodes=[])),
                       dict(latestOpinionatedReviews=dict(pageInfo=dict(hasNextPage=False),
                                                         nodes=[dict(state="CHANGES_REQUESTED")]))):
            f = Fixture()
            f.reviews.update(change)
            self.denied(f)

    def test_conflict_or_missing_confirmation_never_retries_or_substitutes(self):
        for result in (CommandError("409"), dict(merged=False, sha=SQUASH), dict(merged=True, sha=HEAD),
                       dict(merged=True, sha=BASE), dict(merged=True, sha="abc")):
            f = Fixture()
            f.result = result
            with self.assertRaises(ReleaseError):
                coordinator.merge(f, f.event(CI), BASE)
            self.assertEqual(len(f.calls), 1)


class WorkflowTests(unittest.TestCase):
    def test_trust_and_permission_boundaries(self):
        policy = (ROOT / POLICY).read_text()
        merge, dispatch = (ROOT / COORDINATOR).read_text().split("\n  dispatch:")
        self.assertIn("pull_request:", policy)
        self.assertIn("github.event.pull_request.base.sha", policy)
        self.assertIn("dependabot/fetch-metadata@25dd0e34f4fe68f24cc83900b1fe3fe149efef98", policy)
        self.assertIn("steps.metadata.outputs.updated-dependencies-json", policy)
        self.assertIn("Eligible for automatic merge", policy)
        self.assertNotIn(": write", policy)
        self.assertIn("workflows: [Dependabot Policy, CI, Inventory benchmark, Website]", merge)
        self.assertIn("branches: ['dependabot/**']", merge)
        self.assertIn("vars.PUBLISH_MAIN_IMAGES == 'true'", merge)
        self.assertIn("ref: ${{ github.sha }}", merge)
        self.assertIn("cancel-in-progress: false", merge)
        self.assertNotIn("actions: write", merge)
        self.assertIn("actions: write", dispatch)
        self.assertNotIn("contents: write", dispatch)
        self.assertNotIn("checkout", dispatch)
        for forbidden in ("pull_request_target", "schedule:", "secrets.", "download-artifact"):
            self.assertNotIn(forbidden, policy + merge + dispatch)

    def test_real_dispatch_step_with_stubbed_github(self):
        script = textwrap.dedent((ROOT / COORDINATOR).read_text().split("        run: |\n")[-1])
        stub = """
gh() {
  if [[ "$2" == "repos/$GITHUB_REPOSITORY/branches/main" ]]; then echo "$TIP"; return; fi
  echo "$*" >> "$LOG"
  [[ "$RESPONSE" != failure ]] || return 1
  echo "$RESPONSE"
}
"""
        success = '{"html_url":"https://github.com/example/run"}'
        for tip, response, ok in ((SQUASH, success, True), (LATER, success, False),
                                  ("", success, False), (SQUASH, "failure", False), (SQUASH, "{}", False)):
            with self.subTest(tip=tip, response=response), tempfile.TemporaryDirectory() as tmp:
                log, summary = Path(tmp) / "log", Path(tmp) / "summary"
                env = dict(PATH=os.environ["PATH"], REVISION=SQUASH, TIP=tip, RESPONSE=response,
                           GITHUB_REPOSITORY=REPO, LOG=str(log), GITHUB_STEP_SUMMARY=str(summary))
                run = subprocess.run(["bash", "-c", stub + script], env=env, capture_output=True, text=True)
                self.assertEqual(run.returncode == 0, ok, run.stderr)
                self.assertIn(SQUASH, summary.read_text())
                if tip != SQUASH:
                    self.assertFalse(log.exists())
                else:
                    self.assertEqual(log.read_text().splitlines(), [
                        f"api --method POST -H X-GitHub-Api-Version: 2026-03-10 repos/{REPO}/actions/workflows/"
                        f"main-image.yml/dispatches -f ref=main -f inputs[revision]={SQUASH}"])
