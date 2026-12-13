"""Offline dependency metadata, lockfile and signed-commit fixtures."""

import base64
import json
import unittest
from unittest.mock import Mock

from dependabot_policy import BOT, POLICY, REPO, ReleaseError, check, classify, versions


def update(name, prev="1.0.1", curr="1.0.2", ecosystem="cargo", change="patch"):
    return dict(dependencyName=name, prevVersion=prev, newVersion=curr, targetBranch="main",
                dependencyGroup="compatible", packageEcosystem=ecosystem,
                updateType="version-update:semver-" + change)


CARGO = [update("anyhow", "1.0.104", "1.0.105"), update("sha2", "0.11.1", "0.11.3"),
         update("toml", "1.2.1+spec-1.1.0", "1.2.3+spec-1.1.0")]


def cargo_lock(key):
    result = '[[package]]\nname = "komodo-mcp"\nversion = "0.9.0"\ndependencies = ["anyhow", "sha2", "toml"]\n'
    for dep in CARGO + [update("toml_parser")]:
        result += f'[[package]]\nname = "{dep["dependencyName"]}"\nversion = "{dep[key]}"\n'
    return result


LOCK = (cargo_lock("prevVersion"), cargo_lock("newVersion"))


class PolicyTests(unittest.TestCase):
    def test_direct_lock_only_group_with_transitive_churn(self):
        classify("cargo", CARGO, {"Cargo.lock": LOCK})
        for missing in CARGO:
            with self.subTest(missing=missing), self.assertRaises(ReleaseError):
                classify("cargo", [item for item in CARGO if item != missing], {"Cargo.lock": LOCK})
        with self.assertRaises(ReleaseError):
            classify("cargo", CARGO + [update("unrelated")], {"Cargo.lock": LOCK})

    def test_cargo_manifest(self):
        pair = ('[dependencies]\nchrono = "=0.4.45"', '[dependencies]\nchrono = "=0.4.46"')
        metadata = [update("chrono", "0.4.45", "0.4.46")]
        classify("cargo", metadata, {"Cargo.toml": pair})
        with self.assertRaises(ReleaseError):
            classify("cargo", metadata, {"Cargo.toml": (pair[0], pair[1] + '\nrmcp = "2"')})

    def test_website_workspace(self):
        updates = [update("@playwright/test", "1.65.1", "1.65.2", "npm_and_yarn"),
                   update("astro", "7.3.4", "7.4.0", "npm", "minor"),
                   update("sharp", "0.35.5", "0.35.6", "npm")]
        manifests, locks = [], []
        for field in ("prevVersion", "newVersion"):
            deps = {i["dependencyName"]: i[field] for i in updates}
            manifests.append(json.dumps({"devDependencies": deps}))
            importers = "".join(f"      '{k}':\n        specifier: {v}\n        version: {v}(peer@1)\n"
                                for k, v in deps.items())
            packages = "".join(f"  '{k}@{v}':\n" for k, v in deps.items())
            locks.append(f"lockfileVersion: '9.0'\nimporters:\n  website:\n{importers}\npackages:\n{packages}")
        classify("website", updates, {"website/package.json": manifests, "pnpm-lock.yaml": locks})
        with self.assertRaises(ReleaseError):
            classify("website", updates[:2], {"pnpm-lock.yaml": locks})
        with self.assertRaises(ReleaseError):
            classify("website", updates, {"website/package.json": [manifests[0], manifests[0]]})

    def test_actions_group_preserves_pins_and_workflow_code(self):
        metadata = [update("actions/setup-node", "7.1.0", "7.2.0", "github_actions", "minor"),
                    update("actions/upload-artifact", ecosystem="github-actions")]
        before = "  - uses: actions/setup-node@" + "a" * 40 + " # v7\n  - uses: actions/upload-artifact@v1.0.1"
        after = "  - uses: actions/setup-node@" + "b" * 40 + " # v7.2.0\n  - uses: actions/upload-artifact@v1.0.2"
        path = ".github/workflows/website.yml"
        classify("actions", metadata, {path: (before, after)})
        for bad in (after.replace("b" * 40, "v7.2.0"), after.replace("v7.2.0", "v8.0.0"),
                    after.replace("setup-node", "other"), after + "\n  - run: true"):
            with self.subTest(bad=bad), self.assertRaises((ValueError, ReleaseError)):
                classify("actions", metadata, {path: (before, bad)})

    def test_manual_exceptions_and_incomplete_groups(self):
        for name in ("komodo_client", "rmcp", "dtolnay/rust-toolchain"):
            with self.subTest(name=name), self.assertRaises(ReleaseError):
                versions([update("safe"), update(name)], "cargo")
        for item in (update("x", "0.1.2", "0.2.0", change="minor"),
                     update("x", "1.2.3", "2.0.0", change="minor"),
                     update("x", "1.2.3", "1.2.2"), update("x", "1.2.3", "1.2.4-beta.1"),
                     update("x", "1.2.3", ""), update("x", ecosystem="npm"), update("x", change=""),
                     update("x", change="major"), update("x", change="minor"), update("safe")):
            with self.subTest(item=item), self.assertRaises(ReleaseError):
                versions([update("safe"), item], "cargo")
        with self.assertRaises(ReleaseError):
            versions([], "cargo")

    def test_policy_reads_only_the_exact_signed_head(self):
        base, head = "1" * 40, "2" * 40
        repo = {"full_name": REPO}
        pr = dict(number=12, commits=1, draft=False, user=dict(login=BOT),
                  base=dict(sha=base, ref="main", repo=repo),
                  head=dict(sha=head, ref="dependabot/cargo/group", repo=repo))
        replies = {
            "pulls/12/commits?per_page=2": [dict(sha=head)],
            "commits/" + head: dict(sha=head, parents=[dict(sha=base)], author=dict(login=BOT),
                                    commit=dict(verification=dict(verified=True))),
        }
        for rev, blob, contents in ((base, "a" * 40, LOCK[0]), (head, "b" * 40, LOCK[1])):
            replies[f"git/trees/{rev}?recursive=1"] = dict(truncated=False, tree=[
                dict(type="blob", mode="100644", path=POLICY, sha="c" * 40),
                dict(type="blob", mode="100644", path="Cargo.lock", sha=blob)])
            replies["git/blobs/" + blob] = dict(sha=blob, encoding="base64",
                                               content=base64.b64encode(contents.encode()))
        github = Mock()
        github.api.side_effect = replies.__getitem__
        check(github, pr, CARGO)
        for commits in ([dict(sha=base)], [dict(sha=base), dict(sha=head)]):
            replies["pulls/12/commits?per_page=2"] = commits
            with self.assertRaises(ReleaseError):
                check(github, pr, CARGO)
