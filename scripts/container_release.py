"""Build and verify registry-free Linux OCI candidates. Publication is called only by release.py."""

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib

from distribution import source_url

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "enthouan/komodo-mcp"
IMAGE = "ghcr.io/" + REPOSITORY
MAIN_IMAGE = IMAGE + ":latest"
RUN_ANNOTATIONS = {field: "io.github.actions.run." + field.removeprefix("run_")
                   for field in ("run_number", "run_id", "run_attempt")}
VERSION_LABEL = "org.opencontainers.image.version"
REVISION_LABEL = "org.opencontainers.image.revision"
DESCRIPTION = "org.opencontainers.image.description"
INDEX = "application/vnd.oci.image.index.v1+json"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"
CONFIG = "application/vnd.oci.image.config.v1+json"
EMPTY_CONFIG = "application/vnd.oci.empty.v1+json"
ATTESTATION = "application/vnd.docker.attestation.manifest.v1+json"
LAYER = "application/vnd.oci.image.layer.v1.tar"
TARGETS = {"linux/amd64": "x86_64-unknown-linux-musl", "linux/arm64": "aarch64-unknown-linux-musl"}
CA_SHA = "427c064216761a1e72a8b30f0d954d08cb6e4435a82091fb865afd20c8497285"
EXE = "/usr/local/bin/komodo-mcp"
CA = "/etc/ssl/certs/ca-certificates.crt"
DOCS = "/usr/share/doc/komodo-mcp"
MAX_LAYER = 256 * 1024 * 1024
ARCHIVE = "candidate.oci.tar"
RECEIPT = "oci-receipt.json"
DEPS = "third-party-sources/ca/"
LEGAL = {"LICENSE", "THIRD-PARTY-NOTICES", "README.md"}
SEMVER = re.compile(
    r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:-([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*))?(?:\+[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*)?"
)


def check(condition, message):
    if not condition:
        raise ValueError(message)


def hexsha(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def digest(value):
    return isinstance(value, str) and value.startswith("sha256:") and hexsha(value[7:])


def sha_file(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def public_ref(version):
    match = SEMVER.fullmatch(version)
    check(
        match and not any(p.isdigit() and len(p) > 1 and p[0] == "0" for p in (match[1] or "").split(".")),
        "invalid release SemVer",
    )
    tag = "v" + version.replace("+", "_")
    check(len(tag) <= 128, "version exceeds the OCI tag limit")
    return IMAGE + ":" + tag


def selected_source(version, revision=None):
    return source_url(version) if revision is None else f"https://github.com/{REPOSITORY}/tree/{revision}"


def listing(version, revision=None):
    if revision is not None:
        return f"GPL-3.0-or-later. See the [source and build guide]({selected_source(version, revision)}/docs/distribution.md#build-from-a-main-revision)."
    if not version.startswith("0."):
        return f"GPL-3.0-or-later. See the [tagged source and build guide]({source_url(version)}/docs/distribution.md)."
    return f"GPL-3.0-or-later. License and third-party notices accompany the [Corresponding Source]({source_url(version)})."


def main_annotations(record):
    return {VERSION_LABEL: record["version"], REVISION_LABEL: record["revision"],
            **{name: str(record[key]) for key, name in RUN_ANNOTATIONS.items()}}


def main_build(index):
    labels = index.get("annotations", {})
    version, revision = labels.get(VERSION_LABEL, ""), labels.get(REVISION_LABEL, "")
    public_ref(version)
    check(re.fullmatch("[0-9a-f]{40}", revision) and labels.get(DESCRIPTION) == listing(version, revision),
          "main index lacks its exact source revision and build guide")
    numbers = {key: labels.get(name, "") for key, name in RUN_ANNOTATIONS.items()}
    check(all(re.fullmatch("[1-9][0-9]{0,19}", n) for n in numbers.values()), "main index lacks its Actions run identity")
    return {"version": version, "revision": revision, **{key: int(n) for key, n in numbers.items()}}


def validate_runtime(receipt):
    runtime = receipt["runtime"]
    check(isinstance(runtime, dict) and runtime.keys() == TARGETS.keys(), "missing platform runtime results")
    for platform, result in runtime.items():
        check(result == {
            "platform": platform, "index": receipt["index_digest"],
            "manifest": receipt["platforms"][platform]["manifest_digest"],
            "revision": receipt["revision"], "version": receipt["version"],
            "tools": ["get_stack", "list_stacks", "stack_diagnose"],
            "stdio": {"read": "list_stacks", "eof": True, "removed": True},
            "http": {"read": "list_stacks", "healthy": True, "missing_bearer": 401, "incorrect_bearer": 401},
        }, f"incomplete or mismatched Docker stdio and Compose HTTP results for {platform}")
        stdio, http = result["stdio"], result["http"]
        check(stdio["eof"] is True and stdio["removed"] is True and http["healthy"] is True
              and type(http["missing_bearer"]) is int and type(http["incorrect_bearer"]) is int,
              f"invalid runtime observation types for {platform}")


def validate_receipt(receipt, *, revision, version, allow_pending=False, main=False):
    source_layout = isinstance(receipt, dict) and receipt.get("schema_version") == 2
    check(
        isinstance(receipt, dict)
        and set(receipt)
        == {
            "schema_version",
            "repository",
            "revision",
            "version",
            "run_id",
            "run_attempt",
            "image",
            "source_url",
            "native_run",
            "archive",
            "index_digest",
            "platforms",
        } | ({"runtime", "source_sha256", "index_size"} if source_layout else set())
        | ({"run_number"} if main else set()),
        "invalid OCI receipt fields",
    )
    check(
        type(receipt["schema_version"]) is int
        and receipt["schema_version"] in (1, 2)
        and (source_layout or (not main and version.startswith("0.")))
        and receipt["repository"] == REPOSITORY,
        "unexpected OCI receipt schema or repository",
    )
    check(
        re.fullmatch("[0-9a-f]{40}", revision)
        and receipt["revision"] == revision
        and receipt["version"] == version,
        "OCI receipt source identity differs",
    )
    check(
        receipt["image"] == (MAIN_IMAGE if main else public_ref(version))
        and receipt["source_url"] == selected_source(version, revision if main else None),
        "OCI destination differs",
    )
    check(
        all(type(receipt[k]) is int and receipt[k] > 0 for k in ("run_id", "run_attempt"))
        and (not main or type(receipt["run_number"]) is int and receipt["run_number"] > 0),
        "invalid Actions identity",
    )
    native = receipt["native_run"]
    check(
        isinstance(native, dict)
        and set(native) == {"run_id", "run_attempt", "workflow", "artifact_id", "artifact_digest"}
        and all(type(native[k]) is int and native[k] > 0 for k in ("run_id", "run_attempt", "artifact_id"))
        and native["workflow"] == ".github/workflows/native-distribution.yml"
        and digest(native["artifact_digest"]),
        "invalid source Native distribution run or artifact identity",
    )
    archive = receipt["archive"]
    check(
        set(archive) == {"name", "bytes", "sha256"}
        and archive["name"] == ARCHIVE
        and type(archive["bytes"]) is int
        and 0 < archive["bytes"] <= 2**31
        and hexsha(archive["sha256"]),
        "invalid OCI archive identity",
    )
    platforms = receipt["platforms"]
    check(
        digest(receipt["index_digest"]) and isinstance(platforms, dict) and set(platforms) == set(TARGETS),
        "invalid OCI platform matrix",
    )
    for platform, target in TARGETS.items():
        p = platforms[platform]
        check(
            set(p) == {"target", "manifest_digest", "config_digest", "executable_sha256"}
            and p["target"] == target
            and digest(p["manifest_digest"])
            and digest(p["config_digest"])
            and hexsha(p["executable_sha256"]),
            "invalid OCI platform identity",
        )
    check(len({p["manifest_digest"] for p in platforms.values()}) == 2, "duplicate platform manifest")
    if source_layout:
        check(hexsha(receipt["source_sha256"]) and type(receipt["index_size"]) is int
              and 0 < receipt["index_size"] <= 2**20, "invalid source or index identity")
        if not (allow_pending and receipt["runtime"] == {}):
            validate_runtime(receipt)
    return receipt


def tar_members(archive):
    entries = {}
    for m in archive:
        name = m.name.removeprefix("./").rstrip("/")
        if name in ("", ".") and m.isdir():
            continue
        check(
            name
            and not name.startswith("/")
            and all(part not in ("", ".", "..") for part in name.split("/"))
            and name not in entries
            and (m.isdir() or m.isfile())
            and len(entries) < 65536,
            "unsafe or duplicate tar member",
        )
        entries[name] = m
    return entries


def content(archive, entries, name, limit):
    m = entries.get(name)
    check(m is not None and m.isfile() and 0 < m.size <= limit, "missing or oversized archive member")
    with archive.extractfile(m) as stream:
        data = stream.read(limit + 1)
    check(len(data) == m.size, "truncated archive member")
    return data


def describe(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def index_children(index, *, require_attestations=False):
    check(
        index.get("schemaVersion") == 2
        and index.get("mediaType") == INDEX
        and isinstance(index.get("manifests"), list)
        and len(index["manifests"]) in (2, 4),
        "expected a two-platform OCI image index",
    )
    result, attestations = {}, {}
    for desc in index["manifests"]:
        p = desc["platform"]
        platform = p["os"] + "/" + p["architecture"]
        check(
            desc["mediaType"] == MANIFEST
            and digest(desc["digest"])
            and type(desc["size"]) is int
            and desc["size"] > 0,
            "invalid or duplicate OCI platform descriptor",
        )
        if platform == "unknown/unknown":
            annotations = desc.get("annotations", {})
            subject = annotations.get("vnd.docker.reference.digest")
            check(annotations.get("vnd.docker.reference.type") == "attestation-manifest" and digest(subject)
                  and subject not in attestations, "invalid attached attestation descriptor")
            attestations[subject] = desc
        else:
            check(platform in TARGETS and platform not in result, "unexpected or duplicate OCI platform")
            result[platform] = desc
    check(set(result) == set(TARGETS), "missing OCI runtime platform")
    if require_attestations or attestations:
        check(set(attestations) == {d["digest"] for d in result.values()}, "missing platform attestation")
    return result, attestations


def check_attestation_manifest(manifest, platform):
    """BuildKit OCI artifacts bind an empty config and a subject descriptor to a runtime manifest."""
    subject = {k: platform[k] for k in ("digest", "size", "mediaType")}
    check(manifest.get("schemaVersion") == 2 and manifest.get("mediaType") == MANIFEST
          and manifest.get("artifactType") == ATTESTATION and manifest.get("subject") == subject,
          "attached BuildKit artifact type or subject differs from its platform manifest")
    config = manifest["config"]
    check(config["mediaType"] == EMPTY_CONFIG and config["size"] == 2 and config["digest"] == describe(b"{}"),
          "attached BuildKit artifact must use the OCI empty JSON config")


def verify_config(config, version, revision, platform, *, source_layout=False, main=False):
    expected = {
        VERSION_LABEL: version,
        REVISION_LABEL: revision,
        "org.opencontainers.image.licenses": "GPL-3.0-or-later",
        "org.opencontainers.image.source": f"https://github.com/{REPOSITORY}",
    }
    c = config["config"]
    check(
        config["os"] + "/" + config["architecture"] == platform
        and c["Entrypoint"] == [EXE]
        and c["User"] == "65532:65532",
        "wrong container architecture, entrypoint or runtime user",
    )
    labels = c.get("Labels", {})
    description = labels.get(DESCRIPTION, "")
    source = selected_source(version, revision if main else None)
    check(all(labels.get(k) == v for k, v in expected.items()) and source in description,
          "OCI labels do not identify matching source")
    if main:
        check(description == "Self-hosted Komodo MCP. Corresponding source: " + source,
              "main OCI config must identify its exact source revision")
    env = c.get("Env", [])
    check(
        "SSL_CERT_FILE=" + CA in env and all(x.startswith(("PATH=", "SSL_CERT_FILE=")) for x in env),
        "unexpected baked-in environment or CA location",
    )
    # OCI config readers may omit Docker's healthcheck extension. Compose carries the same exec-form check.
    if source_layout or main or not version.startswith("0."):
        check("Healthcheck" not in c, "the HTTP healthcheck belongs in Compose only")
    elif "Healthcheck" in c:
        check(c["Healthcheck"].get("Test") == ["CMD", EXE, "--healthcheck"], "unexpected image healthcheck")


def inspect_archive(path, *, version, revision, expected_files=None, expected_legal=None, source_layout=False,
                    main_record=None):
    """Return the verified image descriptor chain and hashes of the installed native bytes."""
    with tarfile.open(path, "r:") as archive:
        entries = tar_members(archive)

        def blob(desc, media, limit):
            check(
                desc["mediaType"] == media and digest(desc["digest"]) and type(desc["size"]) is int,
                "unexpected OCI descriptor",
            )
            data = content(archive, entries, "blobs/sha256/" + desc["digest"][7:], limit)
            check(
                len(data) == desc["size"] and describe(data) == desc["digest"],
                "OCI blob digest or size mismatch",
            )
            return data

        check(
            json.loads(content(archive, entries, "oci-layout", 4096)) == {"imageLayoutVersion": "1.0.0"},
            "invalid OCI layout",
        )
        root = json.loads(content(archive, entries, "index.json", 2**20))
        check(
            root.get("schemaVersion") == 2 and len(root.get("manifests", [])) == 1,
            "expected one named candidate",
        )
        named = root["manifests"][0]
        index = json.loads(blob(named, INDEX, 2**20))
        main = main_record is not None
        source = selected_source(version, revision if main else None)
        if main:
            observed = main_build(index)
            check(all(main_record[key] == value for key, value in observed.items()),
                  "main OCI index belongs to another revision or run")
        else:
            check(source in index.get("annotations", {}).get(DESCRIPTION, ""), "OCI index lacks matching source URL")
        outputs = {}
        platforms, attestations = index_children(index, require_attestations=source_layout or not version.startswith("0."))
        for platform in platforms.values():
            subject = platform["digest"]
            if subject not in attestations:
                continue
            attestation = json.loads(blob(attestations[subject], MANIFEST, 2**20))
            check_attestation_manifest(attestation, platform)
            blob(attestation["config"], EMPTY_CONFIG, 2**20)
            layers = attestation["layers"]
            check(len(layers) == 1, "expected one BuildKit provenance layer")
            statement = json.loads(blob(layers[0], "application/vnd.in-toto+json", 2**20))
            check(statement["predicateType"] in ("https://slsa.dev/provenance/v0.2", "https://slsa.dev/provenance/v1")
                  and any(s["digest"].get("sha256") == subject[7:] for s in statement["subject"]),
                  "attached BuildKit provenance differs from its platform manifest")
        for platform, desc in platforms.items():
            manifest = json.loads(blob(desc, MANIFEST, 2**20))
            check(
                manifest.get("schemaVersion") == 2 and manifest.get("mediaType") == MANIFEST,
                "invalid image manifest",
            )
            config = json.loads(blob(manifest["config"], CONFIG, 2**20))
            verify_config(config, version, revision, platform, source_layout=source_layout, main=main)
            diff_ids = []
            files = {}
            for layer in manifest["layers"]:
                check(layer["mediaType"] in (LAYER, LAYER + "+gzip"), "unsupported OCI layer")
                data = blob(layer, layer["mediaType"], MAX_LAYER)
                if layer["mediaType"].endswith("+gzip"):
                    with gzip.GzipFile(fileobj=io.BytesIO(data)) as zipped:
                        data = zipped.read(MAX_LAYER + 1)
                check(len(data) <= MAX_LAYER, "oversized unpacked OCI layer")
                diff_ids.append(describe(data))
                with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as inner:
                    members = tar_members(inner)
                    for name, m in members.items():
                        if m.isdir():
                            check(m.mode & 0o001, "scratch directory is inaccessible to the non-root user")
                            continue
                        check(m.mode & 0o004, "scratch file is unreadable by the non-root user")
                        dest = "/" + name
                        check(
                            dest not in files and (dest in {EXE, CA} or dest.startswith(DOCS + "/")),
                            "unexpected or replaced file in scratch image",
                        )
                        value = content(inner, members, name, MAX_LAYER)
                        if dest == EXE:
                            check(
                                m.mode & 0o001
                                and value.startswith(b"\x7fELF")
                                and int.from_bytes(value[18:20], "little")
                                == ({"linux/amd64": 62, "linux/arm64": 183}[platform]),
                                "image executable is not the expected Linux ELF",
                            )
                        if dest == DOCS + "/SOURCE.txt":
                            instructions = value.decode()
                            check(source in instructions and (not main or instructions == source_instructions(version, revision)),
                                  "missing source access instructions")
                        files[dest] = hashlib.sha256(value).hexdigest()
            required = {
                EXE,
                CA,
                *[DOCS + "/" + f for f in LEGAL],
                DOCS + "/SOURCE.txt",
                DOCS + "/ca/LICENSE",
                DOCS + "/ca/NOTICE",
            }
            check(
                set(files) == required and files[CA] == CA_SHA,
                "missing, unexpected, or incorrect image payload",
            )
            check(
                config["rootfs"]["type"] == "layers" and config["rootfs"]["diff_ids"] == diff_ids,
                "invalid root filesystem",
            )
            if expected_legal is not None:
                check(
                    all(files[DOCS + "/" + name] == sha for name, sha in expected_legal.items()),
                    "container legal files differ from verified distribution",
                )
            if expected_files is not None:
                check(
                    files == expected_files[platform],
                    "container content differs from verified source/native artifacts",
                )
            outputs[platform] = {
                "target": TARGETS[platform],
                "manifest_digest": desc["digest"],
                "config_digest": manifest["config"]["digest"],
                "executable_sha256": files[EXE],
            }
        return named, outputs


def distribution_files(distribution, revision, version):
    check(
        distribution["revision"] == revision
        and distribution["version"] == version
        and distribution["repository"] == REPOSITORY,
        "native and OCI source identities differ",
    )
    natives = {f["target"]: f for f in distribution["files"] if f["kind"] == "native"}
    check(set(TARGETS.values()) <= natives.keys(), "missing verified native archives")
    return natives


def load_candidate(root, *, revision, version, distribution, main=False):
    root = Path(root)
    receipt = validate_receipt(json.loads((root / RECEIPT).read_text()), revision=revision, version=version, main=main)
    check(
        all(receipt["native_run"][k] == distribution[k] for k in ("run_id", "run_attempt")),
        "candidate uses a different Native distribution run",
    )
    archive = root / ARCHIVE
    check(
        archive.is_file()
        and not archive.is_symlink()
        and archive.stat().st_size == receipt["archive"]["bytes"]
        and sha_file(archive) == receipt["archive"]["sha256"],
        "candidate OCI tar differs from receipt",
    )
    legal = {f["name"]: f["sha256"] for f in distribution["files"] if f["kind"] in {"license", "notices"}}
    check(set(legal) == {"LICENSE", "THIRD-PARTY-NOTICES"}, "missing verified distribution legal files")
    source_layout = receipt["schema_version"] == 2
    check(distribution.get("schema_version", 1) == receipt["schema_version"], "source and OCI schemas differ")
    index, platforms = inspect_archive(archive, version=version, revision=revision, expected_legal=legal,
                                       source_layout=source_layout, main_record=receipt if main else None)
    if source_layout:
        sources = [f["sha256"] for f in distribution["files"] if f["kind"] == "source"]
        check(sources == [receipt["source_sha256"]] and index["size"] == receipt["index_size"],
              "candidate source archive or image index size differs")
    check(
        index["digest"] == receipt["index_digest"] and platforms == receipt["platforms"],
        "candidate contents differ from receipt",
    )
    natives = distribution_files(distribution, revision, version)
    for platform, target in TARGETS.items():
        check(
            platforms[platform]["executable_sha256"] == natives[target]["executable_sha256"],
            "container and release executable bytes differ",
        )
    return receipt


def source_instructions(version, revision=None):
    source = selected_source(version, revision)
    access = f"Matching source\n{source}\n"
    if revision is not None:
        access += f"Build instructions and pinned inputs\n{source}/docs/distribution.md#build-from-a-main-revision\n"
    elif not version.startswith("0."):
        access += f"Build instructions and pinned inputs\n{source}/docs/distribution.md\n"
    return access


def build_context(context, directory, distribution, *, main=False):
    version = distribution["version"]
    natives = distribution_files(distribution, distribution["revision"], version)
    (source,) = (f for f in distribution["files"] if f["kind"] == "source")
    stem = source["name"].removesuffix(".tar.gz")
    # Corresponding Source can be large. Read only the three required, exact regular members.
    needed = {stem + "/" + DEPS + n: n for n in ("ca-certificates.crt", "LICENSE", "NOTICE")}
    ca = {}
    with tarfile.open(directory / source["name"], "r|gz") as source_tar:
        for m in source_tar:
            if m.name in needed:
                key = needed[m.name]
                check(key not in ca and m.isfile() and 0 < m.size <= 2**20, "invalid source CA member")
                ca[key] = source_tar.extractfile(m).read()
    check(set(ca) == set(needed.values()), "missing CA or its attribution in source")
    check(hashlib.sha256(ca["ca-certificates.crt"]).hexdigest() == CA_SHA, "source CA pin changed")
    expected = {}
    for platform, target in TARGETS.items():
        record = natives[target]
        stem = record["name"].removesuffix(".tar.gz")
        arch = context / platform.split("/")[1]
        docs = arch / "docs"
        (docs / "ca").mkdir(parents=True)
        with tarfile.open(directory / record["name"], "r:gz") as archive:
            files = tar_members(archive)
            binary = content(archive, files, stem + "/komodo-mcp", MAX_LAYER)
            check(hashlib.sha256(binary).hexdigest() == record["executable_sha256"], "wrong native ELF")
            (arch / "komodo-mcp").write_bytes(binary)
            (arch / "komodo-mcp").chmod(0o755)
            for name in LEGAL:
                (docs / name).write_bytes(content(archive, files, stem + "/" + name, 64 * 1024**2))
        for name in ("LICENSE", "THIRD-PARTY-NOTICES"):
            check(
                (docs / name).read_bytes() == (directory / name).read_bytes(),
                "native notices differ from distribution",
            )
        for name in ("LICENSE", "NOTICE"):
            (docs / "ca" / name).write_bytes(ca[name])
        (docs / "SOURCE.txt").write_text(source_instructions(version, distribution["revision"] if main else None))
        expected[platform] = {
            DOCS + "/" + p.relative_to(docs).as_posix(): sha_file(p) for p in docs.rglob("*") if p.is_file()
        }
        expected[platform].update({EXE: record["executable_sha256"], CA: CA_SHA})
    (context / "ca-certificates.crt").write_bytes(ca["ca-certificates.crt"])
    # Docker COPY preserves source modes, including an operator's restrictive umask.
    for path in context.rglob("*"):
        path.chmod(0o755 if path.is_dir() or path.name == "komodo-mcp" else 0o644)

    shutil.copyfile(ROOT / "container" / "Dockerfile", context / "Dockerfile")
    return expected


def assemble(args):
    from distribution import load_manifest

    args.output_dir.mkdir(parents=True, exist_ok=False)
    version = tomllib.loads((ROOT / "Cargo.toml").read_text())["package"]["version"]
    revision = subprocess.check_output(["git", "-C", ROOT, "rev-parse", "HEAD"], text=True).strip()
    native_run = json.loads(args.native_identity.read_bytes())
    source = load_manifest(
        args.distribution_dir,
        revision=revision,
        version=version,
        targets=TARGETS.values(),
        run_id=native_run["run_id"],
        run_attempt=native_run["run_attempt"],
    )
    output = args.output_dir.resolve()
    archive = output / ARCHIVE
    main = args.main_run_number is not None
    source_revision = revision if main else None
    build = {"version": version, "revision": revision, "run_id": args.run_id, "run_attempt": args.run_attempt}
    annotations = {DESCRIPTION: listing(version, source_revision)}
    if main:
        build["run_number"] = args.main_run_number
        annotations.update(main_annotations(build))
    with tempfile.TemporaryDirectory() as tmp:
        context = Path(tmp)
        expected = build_context(context, args.distribution_dir, source, main=main)
        ref = "komodo-mcp-candidate:git-" + revision
        subprocess.run(
            [
                "docker",
                "buildx",
                "build",
                "--platform",
                ",".join(TARGETS),
                "--provenance=mode=min",
                "--build-arg",
                "VERSION=" + version,
                "--build-arg",
                "REVISION=" + revision,
                "--build-arg",
                "SOURCE_URL=" + selected_source(version, source_revision),
                *[arg for name, value in annotations.items() for arg in ("--annotation", f"index:{name}={value}")],
                "--output",
                f"type=oci,oci-artifact=true,name={ref},dest={archive}",
                str(context),
            ],
            check=True,
            timeout=600,
        )
    index, platforms = inspect_archive(archive, version=version, revision=revision, expected_files=expected,
                                       source_layout=True, main_record=build if main else None)
    receipt = {
        "schema_version": 2,
        "runtime": {},
        "source_sha256": next(f["sha256"] for f in source["files"] if f["kind"] == "source"),
        "index_size": index["size"],
        "repository": REPOSITORY,
        **build,
        "native_run": native_run,
        "image": MAIN_IMAGE if main else public_ref(version),
        "source_url": selected_source(version, source_revision),
        "archive": {"name": ARCHIVE, "bytes": archive.stat().st_size, "sha256": sha_file(archive)},
        "index_digest": index["digest"],
        "platforms": platforms,
    }
    validate_receipt(receipt, revision=revision, version=version, allow_pending=True, main=main)
    (output / RECEIPT).write_text(json.dumps(receipt, indent=2) + "\n")


def read_published(*, receipt, anonymous=False, reference=None):
    from container_registry import remote_state

    validate_receipt(receipt, revision=receipt["revision"], version=receipt["version"], main=receipt["image"] == MAIN_IMAGE)
    return remote_state(receipt, anonymous=anonymous, reference=reference)


def publish_exact_alias(*, receipt, reference):
    from container_registry import publish_exact_alias as promote_alias

    validate_receipt(receipt, revision=receipt["revision"], version=receipt["version"])
    check(reference == public_ref(receipt["version"]).rsplit(":", 1)[1][1:], "expected the numeric version alias")
    promote_alias(receipt, reference)


def publish_candidate(root, *, receipt):
    from container_registry import promote

    # The authorized release helper supplies the validated distribution-bound receipt.
    validate_receipt(receipt, revision=receipt["revision"], version=receipt["version"])
    candidate = Path(root) / ARCHIVE
    check(
        candidate.is_file()
        and candidate.stat().st_size == receipt["archive"]["bytes"]
        and sha_file(candidate) == receipt["archive"]["sha256"],
        "candidate changed before publication",
    )
    return promote(candidate, receipt)


def record_runtime(candidate, results):
    path = candidate / RECEIPT
    receipt = json.loads(path.read_bytes())
    validate_receipt(receipt, version=receipt["version"], revision=receipt["revision"], allow_pending=True,
                     main=receipt["image"] == MAIN_IMAGE)
    check(receipt["schema_version"] == 2, "runtime evidence requires the source-image candidate")
    measured = {platform: json.loads((results / (platform.replace("/", "-") + ".json")).read_bytes())
                for platform in TARGETS}
    check(not receipt["runtime"] or receipt["runtime"] == measured, "recorded runtime results changed")
    receipt["runtime"] = measured
    validate_runtime(receipt)
    path.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__" and sys.argv[1:2] == ["record-runtime"]:
    parser = argparse.ArgumentParser(description="Bind the two native runners' transport results to the tested OCI image.")
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    arguments = parser.parse_args(sys.argv[2:])
    record_runtime(arguments.candidate, arguments.results)
elif __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--distribution-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--native-identity", type=Path, required=True)
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--run-attempt", type=int, required=True)
    parser.add_argument("--main-run-number", type=int, help="build the commit-addressed main candidate")
    assemble(parser.parse_args())
