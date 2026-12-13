"""Authenticated candidate acquisition and published release-asset verification."""
from dataclasses import dataclass
import hashlib
import importlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from distribution import REPOSITORY as REPO, TARGETS, LINUX_TARGETS, load_manifest, sha256, source_url, stem
import public_evidence
import stable_evidence


class ReleaseError(RuntimeError):
    pass


class CommandError(ReleaseError):
    """Uncertain transport/process outcome. A conflict is a ReleaseError."""


class ArtifactUnavailable(ReleaseError):
    """Only a confirmed absence or expiry permits recovery to rebuild."""


def require(condition, message):
    if not condition:
        raise ReleaseError(message)


def candidate_names(version, schema_version):
    """The CI bundle includes internal files used to verify the image build."""
    targets = LINUX_TARGETS if schema_version == 2 else TARGETS
    return {**{stem(version, target) + ".tar.gz": "native" for target in targets},
            stem(version, "source") + ".tar.gz": "source", "SHA256SUMS": "checksums",
            "LICENSE": "license", "THIRD-PARTY-NOTICES": "notices"}


def asset_names(version):
    if stable_evidence.required(version):
        return {}
    return candidate_names(version, 1)


def download_url(version, name):
    return f"https://github.com/{REPO}/releases/download/v{version}/{name}"


def matches_download_url(url, expected):
    actual = urllib.parse.urlsplit(url)
    return (actual.scheme == "https" and actual.netloc == "github.com"
            and not actual.query and not actual.fragment
            and urllib.parse.unquote(actual.path) == urllib.parse.urlsplit(expected).path)


def hash_stream(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def api_file(endpoint, output, *, binary=False):
    """Stream an authenticated GitHub response to disk, including large archives."""
    args = ["gh", "api", f"repos/{REPO}/{endpoint}"]
    if binary:
        args.extend(["-H", "Accept: application/octet-stream"])
    with output.open("wb") as stream:
        try:
            subprocess.run(args, stdout=stream, stderr=subprocess.PIPE, check=True, timeout=1800)
        except subprocess.SubprocessError as error:
            raise CommandError(f"GitHub download failed for {endpoint}") from error


def candidate_run(github, run_id, revision, workflow, *, attempt=None):
    require(type(run_id) is int and run_id > 0, f"a positive Actions run ID is required for {workflow}")
    run = github.api(f"actions/runs/{run_id}")
    require(run["id"] == run_id and run["path"] == f".github/workflows/{workflow}.yml"
            and run["head_sha"] == revision and run["head_branch"] == "main"
            and run["event"] in ("push", "workflow_dispatch")
            and run["repository"]["full_name"] == REPO
            and (run.get("head_repository") or {}).get("full_name") == REPO
            and run["status"] == "completed" and run["conclusion"] == "success"
            and type(run["run_attempt"]) is int and run["run_attempt"] > 0,
            f"{workflow} candidate must be a successful run on the captured main revision")
    require(attempt is None or run["run_attempt"] == attempt, f"{workflow} run attempt was superseded")
    return run


def recovery_build(run):
    # Routing hint only. Acquisition must still verify the exact named artifact,
    # attempt and signatures independently of the display title.
    return run["event"] == "workflow_dispatch" and run["display_title"] == "Recover main image " + run["head_sha"]


def acquire(github, root, revision, run_id, workflow, name, filenames):
    run = candidate_run(github, run_id, revision, workflow)
    if workflow == "container-distribution" and name == f"komodo-mcp-oci-{revision}":
        require(not recovery_build(run), "main-only recovery cannot supply a versioned release candidate")
    return acquire_run_artifact(github, root, run, name, filenames)


def acquire_run_artifact(github, root, run, name, filenames):
    """Acquire the exact artifact after the caller validates the run for its event."""
    run_id = run["id"]
    items = github.api(f"actions/runs/{run_id}/artifacts?per_page=100", pages=True, key="artifacts")
    matches = [a for a in items if a["name"] == name]
    if not matches or (len(matches) == 1 and matches[0]["expired"] is True):
        raise ArtifactUnavailable(f"missing, expired or duplicate {name}")
    require(len(matches) == 1 and matches[0]["expired"] is False, f"missing, expired or duplicate {name}")
    artifact = matches[0]
    require(type(artifact["id"]) is int and artifact["id"] > 0
            and re.fullmatch(r"sha256:[a-f0-9]{64}", artifact.get("digest") or ""),
            f"missing immutable ID or archive digest for {name}")
    root.mkdir()
    with tempfile.TemporaryDirectory(dir=root.parent) as scratch:
        archive = Path(scratch) / "artifact.zip"
        api_file(f"actions/artifacts/{artifact['id']}/zip", archive)
        with archive.open("rb") as stream:
            require("sha256:" + hash_stream(stream) == artifact["digest"], f"Actions digest conflict for {name}")
        with zipfile.ZipFile(archive) as bundle:
            entries = bundle.infolist()
            require(len(entries) == len(filenames) and {i.filename for i in entries} == filenames,
                    f"unexpected or duplicate files in {name}")
            for member in entries:
                # All destinations come from the fixed, flat allowlist above.
                with bundle.open(member) as source, (root / member.filename).open("xb") as output:
                    shutil.copyfileobj(source, output)
    return {"run_id": run_id, "run_attempt": run["run_attempt"], "url": run["html_url"],
            "workflow": run["path"], "artifact_id": artifact["id"], "artifact_digest": artifact["digest"]}


def container_api():
    try:
        return importlib.import_module("container_release")
    except ModuleNotFoundError as error:
        if error.name != "container_release":
            raise
        raise ReleaseError("the packaged release requires the container distribution adapter from #41") from error


@dataclass
class Packages:
    identity: dict
    registry: object
    native_dir: Path | None = None
    oci_dir: Path | None = None

    @property
    def files(self):
        manifest = self.identity["distribution"]
        expected = asset_names(manifest["version"])
        return [file for file in manifest["files"] if file["name"] in expected]

    def upload_path(self, name):
        return self.native_dir / name

    def evidence_paths(self):
        return {name: self.native_dir.parent / (scope + "-evidence") / name
                for scope in stable_evidence.WORKFLOWS for name in stable_evidence.names(scope)}

    @classmethod
    def download(cls, github, root, revision, version, native_run, oci_run, *, rehearsal=False, main_attempt=None):
        main = main_attempt is not None
        schema = 2 if main or rehearsal or stable_evidence.required(version) else 1
        registry = container_api()
        native = root / "native"
        oci = root / "oci"
        oci_files = {"candidate.oci.tar", "oci-receipt.json"}
        if main:
            selected = candidate_run(github, oci_run, revision, "container-distribution", attempt=main_attempt)
            oci_run = acquire_run_artifact(github, oci, selected, f"komodo-mcp-oci-main-{revision}-{main_attempt}", oci_files)
            receipt = registry.validate_receipt(json.loads((oci / registry.RECEIPT).read_bytes()),
                                                revision=revision, version=version, main=True)
            require(receipt["run_number"] == selected["run_number"], "main index belongs to a different run number")
            require(receipt["run_id"] == selected["id"] and receipt["run_attempt"] == main_attempt,
                    "main receipt belongs to a different workflow run or attempt")
            native_run = receipt["native_run"]["run_id"]
        native_run = acquire(github, native, revision, native_run, "native-distribution",
                             f"komodo-mcp-distribution-{revision}",
                             set(candidate_names(version, schema)) | {"distribution-manifest.json"})
        if not main:
            oci_run = acquire(github, oci, revision, oci_run, "container-distribution",
                              f"komodo-mcp-oci-{revision}", oci_files)
        targets = LINUX_TARGETS if schema == 2 else TARGETS
        manifest = load_manifest(native, revision=revision, version=version, targets=targets,
                                 run_id=native_run["run_id"], run_attempt=native_run["run_attempt"])
        receipt = registry.load_candidate(oci, revision=revision, version=version, distribution=manifest, main=main)
        identity = {"native_run": native_run, "oci_run": oci_run, "distribution": manifest, "container": receipt}
        if schema == 2:
            identity["stable_evidence"] = {}
            for scope, record, run in (("native", manifest, native_run), ("oci", receipt, oci_run)):
                directory = root / (scope + "-evidence")
                names = stable_evidence.names(scope)
                artifact_scope = "oci-main" if main and scope == "oci" else scope
                action = acquire(github, directory, revision, run["run_id"], stable_evidence.WORKFLOWS[scope],
                                 f"komodo-mcp-evidence-{artifact_scope}-{revision}-{run['run_attempt']}", set(names))
                source = stable_evidence.source_material(manifest) if scope == "oci" else None
                stable_evidence.verify(scope, directory, version, revision, stable_evidence.subjects(scope, record),
                                       run=run, source=source)
                files = []
                for name in names:
                    path = directory / name
                    files.append({"name": name, "bytes": path.stat().st_size, "sha256": sha256(path)})
                identity["stable_evidence"][scope] = {"run": action, "files": files}
        cls.check_identity(identity, revision, version, rehearsal=rehearsal, main=main)
        return cls(identity, registry, native, oci)

    @classmethod
    def from_receipt(cls, identity, revision, version):
        cls.check_identity(identity, revision, version)
        registry = container_api()
        receipt = registry.validate_receipt(identity["container"], revision=revision, version=version)
        native = {f["target"]: f["executable_sha256"] for f in identity["distribution"]["files"]
                  if f["kind"] == "native"}
        for platform in receipt["platforms"].values():
            require(native.get(platform["target"]) == platform["executable_sha256"],
                    "recorded OCI executable differs from the tested native binary")
        return cls(identity, registry)

    @staticmethod
    def check_identity(identity, revision, version, *, rehearsal=False, main=False):
        schema = 2 if main or rehearsal or stable_evidence.required(version) else 1
        manifest, receipt = identity["distribution"], identity["container"]
        for document, run, workflow in [(manifest, identity["native_run"], "native-distribution"),
                                         (receipt, identity["oci_run"], "container-distribution")]:
            require(type(document["schema_version"]) is int and document["schema_version"] == schema
                    and document["repository"] == REPO
                    and document["revision"] == revision and document["version"] == version
                    and document["run_id"] == run["run_id"] and document["run_attempt"] == run["run_attempt"]
                    and run["workflow"] == f".github/workflows/{workflow}.yml"
                    and all(type(run[k]) is int and run[k] > 0 for k in ("run_id", "run_attempt", "artifact_id"))
                    and re.fullmatch("sha256:[a-f0-9]{64}", run["artifact_digest"]),
                    "candidate receipt belongs to a different repository, revision, version or run attempt")
        native_keys = ("run_id", "run_attempt", "workflow", "artifact_id", "artifact_digest")
        require(receipt.get("native_run") == {key: identity["native_run"][key] for key in native_keys},
                "OCI candidate was built from a different native workflow artifact")
        files = manifest["files"]
        require(len(files) == len(candidate_names(version, schema))
                and {f["name"]: f["kind"] for f in files} == candidate_names(version, schema)
                and all(type(f["bytes"]) is int and f["bytes"] > 0
                        and re.fullmatch("[a-f0-9]{64}", f["sha256"]) for f in files),
                "candidate receipt does not cover the exact release assets")
        for entry in files:
            if entry["kind"] == "native":
                require(entry["target"] in TARGETS and entry["name"] == stem(version, entry["target"]) + ".tar.gz"
                        and re.fullmatch("[a-f0-9]{64}", entry["executable_sha256"]),
                        "native target or tested executable digest missing from release evidence")
        if main:
            registry = container_api()
            registry.validate_receipt(receipt, revision=revision, version=version, main=True)
        else:
            require(receipt["image"] == f"ghcr.io/{REPO}:v{version.replace('+', '_')}"
                    and matches_download_url(receipt["source_url"], source_url(version)),
                    "candidate image or public source URL conflicts with the release version")

        if schema == 2:
            source = next(f for f in manifest["files"] if f["kind"] == "source")
            require(receipt["source_sha256"] == source["sha256"], "tested image uses a different source archive")
            evidence = identity.get("stable_evidence", {})
            require(set(evidence) == set(stable_evidence.WORKFLOWS), "missing stable verification evidence")
            for scope, record in evidence.items():
                expected_run = identity[scope + "_run"]
                run = record["run"]
                require(all(run[k] == expected_run[k] for k in ("run_id", "run_attempt", "workflow"))
                        and type(run["artifact_id"]) is int and run["artifact_id"] > 0
                        and re.fullmatch("sha256:[0-9a-f]{64}", run["artifact_digest"]),
                        "stable evidence workflow identity differs")
                files = record["files"]
                require(len(files) == 2 and {f["name"] for f in files} == set(stable_evidence.names(scope))
                        and all(type(f["bytes"]) is int and 0 < f["bytes"] <= public_evidence.MAX_MANIFEST
                                and re.fullmatch("[0-9a-f]{64}", f["sha256"]) for f in files),
                        "missing or invalid stable SBOM/provenance files")
        else:
            require("stable_evidence" not in identity, "unexpected stable evidence in historical receipt")

    def inventory(self, github, release, version, previous):
        files = {f["name"]: f for f in self.files}
        observed = {}
        ids = set()
        for asset in github.assets(release["id"]):
            name, aid = asset["name"], asset["id"]
            require(name in files and name not in observed and type(aid) is int and aid > 0 and aid not in ids,
                    f"unexpected or duplicate release asset: {name}")
            ids.add(aid)
            spec = files[name]
            if asset["state"] == "starter":
                raise CommandError(f"incomplete starter upload for {name}; inspect the original asset ID {aid}")
            url = download_url(version, name)
            # GitHub may assign temporary draft URLs. The stable release and asset IDs
            # bind draft bytes until publication exposes the canonical public URL.
            require(asset["state"] == "uploaded" and asset["size"] == spec["bytes"]
                    and (release["draft"] or matches_download_url(asset["browser_download_url"], url)),
                    f"asset state, size or URL conflict for {name}")
            remote_digest = asset.get("digest")
            if remote_digest is None:
                remote_digest = "sha256:" + github.asset_hash(aid)
            require(remote_digest == "sha256:" + spec["sha256"], f"asset digest conflict for {name}")
            observed[name] = {"id": aid, "bytes": spec["bytes"], "sha256": spec["sha256"],
                              "url": url}
        require(all(observed.get(name) == asset for name, asset in previous.items()),
                "previously observed release asset disappeared or changed identity")
        return observed


def read_public_asset(asset, output=None):
    # Anonymous GET of the canonical GitHub download, including its normal CDN redirect.
    request = urllib.request.Request(asset["url"], headers={"User-Agent": "komodo-mcp-release"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            hasher, size = hashlib.sha256(), 0
            while block := response.read(1024 * 1024):
                size += len(block)
                require(size <= asset["bytes"], "public asset exceeds the expected size")
                hasher.update(block)
                if output is not None:
                    output.write(block)
    except (OSError, urllib.error.URLError) as error:
        raise CommandError(f"cannot read {asset['url']} anonymously") from error
    require(size == asset["bytes"] and hasher.hexdigest() == asset["sha256"],
            f"anonymous public asset differs from receipt: {asset['url']}")


def verify_tag_sources(release, revision):
    """Read GitHub's automatic downloads. Compression bytes may change; the embedded Git commit must match."""
    tag = release["tag_name"]
    require(re.fullmatch(r"[a-f0-9]{40}", revision), "expected full source commit")
    links = {}
    for kind in ("zipball", "tarball"):
        url = release.get(kind + "_url")
        base = f"https://api.github.com/repos/{REPO}/{kind}/"
        require(isinstance(url, str) and url.startswith(base) and urllib.parse.unquote(url[len(base):]) == tag,
                f"missing or unexpected {kind} URL for {tag}")
        request = urllib.request.Request(url, headers={"User-Agent": "komodo-mcp-release"})
        try:
            with tempfile.TemporaryFile() as stream:
                with urllib.request.urlopen(request, timeout=120) as response:
                    shutil.copyfileobj(response, stream)
                stream.seek(0)
                if kind == "zipball":
                    with zipfile.ZipFile(stream) as archive:
                        require(archive.comment == revision.encode() and archive.testzip() is None,
                                "GitHub ZIP differs from the tagged commit")
                else:
                    with tarfile.open(fileobj=stream, mode="r:gz") as archive:
                        require(archive.pax_headers.get("comment") == revision and archive.getmembers(),
                                "GitHub tarball differs from the tagged commit")
        except (OSError, EOFError, tarfile.TarError, zipfile.BadZipFile) as error:
            raise CommandError(f"cannot read GitHub {kind} for {tag} anonymously") from error
        links[kind] = url
    return links


def verify_public_source(asset):
    read_public_asset(asset)
