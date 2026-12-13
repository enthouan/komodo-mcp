"""Read-only policy for one signed Dependabot commit. Never execute its contents."""

import base64
import json
import os
from pathlib import Path
import re
import tomllib

from release import GitHub, REPO, ReleaseError, require, version_info

BOT = "dependabot[bot]"
SHA = re.compile("[0-9a-f]{40}")
MANUAL = {"komodo_client", "rmcp", "dtolnay/rust-toolchain"}
ECOSYSTEMS = {"cargo": "cargo", "github_actions": "actions", "github-actions": "actions",
              "npm": "website", "npm_and_yarn": "website"}
POLICY = ".github/workflows/dependabot-policy.yml"
COORDINATOR = ".github/workflows/dependabot-auto-merge.yml"


def tree(github, revision):
    result = github.api(f"git/trees/{revision}?recursive=1")
    require(result["truncated"] is False, "incomplete Git tree")
    return {item["path"]: (item["mode"], item["sha"]) for item in result["tree"]
            if item["type"] != "tree"}


def signed_changes(github, base, head, branch):
    """Shared by both jobs. Only existing regular dependency files may change."""
    require(SHA.fullmatch(base) and SHA.fullmatch(head) and head != base, "invalid revision")
    kind = ECOSYSTEMS.get(branch.split("/")[1]) if branch.startswith("dependabot/") else None
    require(kind, "unknown ecosystem")
    commit = github.api(f"commits/{head}")
    require(commit["sha"] == head and (commit["author"] or {}).get("login") == BOT
            and commit["commit"]["verification"]["verified"] is True
            and [parent["sha"] for parent in commit["parents"]] == [base],
            "expected one signed Dependabot commit directly on main")
    old, new = tree(github, base), tree(github, head)
    require(old[POLICY][0] == "100644" and old[POLICY] == new.get(POLICY),
            "changed policy workflow")
    changes = {}
    for path in old.keys() | new.keys():
        if old.get(path) == new.get(path):
            continue
        require(path in old and path in new and old[path][0] == new[path][0] == "100644",
                "unexpected file addition, deletion or mode")
        allowed = (
            (kind == "cargo" and path in {"Cargo.lock", "Cargo.toml"})
            or (kind == "website" and path in {"package.json", "website/package.json", "pnpm-lock.yaml"})
            or (kind == "actions" and path != COORDINATOR
                and re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path))
        )
        require(allowed, "changes outside the dependency scope")
        changes[path] = (old[path][1], new[path][1])
    require(changes, "no dependency changes")
    return kind, changes


def versions(updates, kind):
    require(isinstance(updates, list) and updates, "missing metadata")
    pairs = {}
    for item in updates:
        name = item["dependencyName"]
        require(name and name.lower() not in MANUAL and name not in pairs
                and ECOSYSTEMS.get(item["packageEcosystem"]) == kind
                and item["targetBranch"] == "main", "manual dependency or ambiguous group")
        before, after = (item[key].removeprefix("v") for key in ("prevVersion", "newVersion"))
        old, pre = version_info(before)
        new, post = version_info(after)
        require(not pre and not post and old < new and old[0] == new[0]
                and (old[0] or old[1] == new[1]), "potentially breaking or unknown version")
        expected = "patch" if old[1] == new[1] else "minor"
        require(item["updateType"] == f"version-update:semver-{expected}", "inconsistent update type")
        pairs[name] = (before, after)
    return pairs


def manifest_changes(before, after, kind, pairs):
    """Only version fields for the reported dependencies may change."""
    cargo = kind == "cargo"
    parse = tomllib.loads if cargo else json.loads
    old, new = parse(before), parse(after)
    found = set()
    for key in (("dependencies", "dev-dependencies") if cargo else ("dependencies", "devDependencies")):
        for name, (prev, curr) in pairs.items():
            if old.get(key, {}).get(name) == new.get(key, {}).get(name):
                continue
            section = old[key]
            if cargo and isinstance(section[name], dict):
                section = section[name]
                field = "version"
            else:
                field = name
            value = section[field]
            require(value in (prev, "=" + prev, "^" + prev, "~" + prev), "unexpected requirement")
            section[field] = value.removesuffix(prev) + curr
            found.add(name)
    require(found and old == new, "unexpected manifest changes")
    return found


USES = re.compile(r"(\s*(?:- )?uses: )([\w./-]+)@([0-9a-f]{40}|v[\d.]+)(?: +# v([\d.]+))?")


def action_changes(before, after, pairs):
    found = set()
    for old, new in zip(before.splitlines(), after.splitlines(), strict=True):
        if old == new:
            continue
        a, b = USES.fullmatch(old), USES.fullmatch(new)
        require(a and b and a.groups()[:2] == b.groups()[:2] and a[2] in pairs and a[3] != b[3]
                and bool(SHA.fullmatch(a[3])) == bool(SHA.fullmatch(b[3])), "unexpected workflow change")
        for match, version in zip((a, b), pairs[a[2]]):
            label = match[4] if SHA.fullmatch(match[3]) else match[3][1:]
            require(not label or version == label or version.startswith(label + "."), "action version mismatch")
        found.add(a[2])
    return found


def lock_versions(data, kind):
    """Return all packages and the versions resolved for this workspace itself."""
    if kind == "cargo":
        packages = tomllib.loads(data)["package"]
        versions = {(p["name"], p["version"]) for p in packages}
        root, = [p for p in packages if p["name"] == "komodo-mcp" and "source" not in p]
        direct = {}
        for dependency in root["dependencies"]:
            name, *qualifier = dependency.split()
            # Cargo qualifies an edge with its version when multiple copies exist.
            resolved, = [v for n, v in versions if n == name and (not qualifier or qualifier[0] == v)]
            require(name not in direct, "ambiguous Cargo dependency")
            direct[name] = resolved
        return versions, direct
    # pnpm v9 lockfile package keys, before the peer-qualified snapshots.
    header, packages = data.split("\npackages:\n", 1)
    packages = packages.split("\nsnapshots:", 1)[0]
    versions = set(re.findall(r"^  '?([^ '\n]+)@([^@ '\n]+)'?:$", packages, re.MULTILINE))
    importers = header.split("\nimporters:\n", 1)[1]
    direct = dict(re.findall(r"^      '?([^ '\n]+)'?:\n        specifier: .+\n        version: ([^(\n]+)",
                             importers, re.MULTILINE))
    require(direct and len(direct) == importers.count("\n        specifier: "),
            "ambiguous or unknown pnpm importer format")
    return versions, direct


def classify(kind, updates, files):
    pairs = versions(updates, kind)
    found = set()
    for path, (before, after) in files.items():
        if kind == "actions":
            found.update(action_changes(before, after, pairs))
        elif path in {"Cargo.lock", "pnpm-lock.yaml"}:
            old, prev_direct = lock_versions(before, kind)
            new, curr_direct = lock_versions(after, kind)
            require(prev_direct.keys() == curr_direct.keys(), "changed direct dependency set")
            for name, version in prev_direct.items():
                if version != curr_direct[name]:
                    require(pairs.get(name) == (version, curr_direct[name]), "unreported direct update")
                    found.add(name)
            require(not any(name in MANUAL for name, _ in old ^ new), "sensitive lockfile update")
            removed, added = old - new, new - old
            found.update(name for name, (prev, curr) in pairs.items()
                         if name not in prev_direct and (name, prev) in removed and (name, curr) in added)
        else:
            found.update(manifest_changes(before, after, kind, pairs))
    require(found == pairs.keys(), "metadata does not match the changed dependencies")


def blob(github, sha):
    item = github.api(f"git/blobs/{sha}")
    require(item["sha"] == sha and item["encoding"] == "base64", "unexpected Git blob")
    return base64.b64decode(item["content"]).decode()


def check(github, pr, updates):
    head = pr["head"]["sha"]
    require(pr["user"]["login"] == BOT and pr["head"]["repo"]["full_name"] == REPO
            and pr["base"]["repo"]["full_name"] == REPO and pr["base"]["ref"] == "main"
            and pr["commits"] == 1 and pr["draft"] is False, "unexpected PR")
    # fetch-metadata reads the first commit. Require it to be the whole PR.
    commits = github.api(f"pulls/{pr['number']}/commits?per_page=2")
    require([c["sha"] for c in commits] == [head], "PR changed during classification")
    kind, changes = signed_changes(github, pr["base"]["sha"], head, pr["head"]["ref"])
    classify(kind, updates, {path: tuple(blob(github, sha) for sha in ids)
                             for path, ids in changes.items()})


if __name__ == "__main__":
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    try:
        check(GitHub(), event["pull_request"], json.loads(os.environ["UPDATES"]))
    except (ReleaseError, KeyError, TypeError, ValueError, IndexError, AttributeError) as error:
        print(f"Maintainer review required ({error}).")
    else:
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            print("eligible=true", file=output)
