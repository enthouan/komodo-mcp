"""Publish or independently verify release evidence attached to a tested OCI index."""
import argparse
import json
from pathlib import Path
import re
import tempfile

import container_registry as registry
from container_release import INDEX, MANIFEST, describe, digest, index_children, main_build, public_ref
from distribution import VERSION, require, sha256, unique_object
from dockerhub_registry import DESTINATION, MAX_MANIFEST, SOURCE, Missing, Reader
import stable_evidence


ARTIFACT_TYPE = "application/vnd.komodo-mcp.release-evidence.v1+json"
TITLE = "org.opencontainers.image.title"
EMPTY = b"{}"
MEDIA = {name: media for scope in stable_evidence.WORKFLOWS
        for name, media in zip(stable_evidence.names(scope),
                               ("application/vnd.cyclonedx+json", "application/vnd.dev.sigstore.bundle.v0.3+json"))}


def location(index_digest):
    require(digest(index_digest), "invalid evidence index digest")
    return index_digest.replace(":", "-") + ".evidence"


def descriptor(media_type, payload):
    return {"mediaType": media_type, "digest": describe(payload), "size": len(payload)}


def manifest(index_digest, index_size, files):
    """Pin the four named files and their order independently of registry implementation."""
    require(digest(index_digest) and type(index_size) is int and 0 < index_size <= MAX_MANIFEST,
            "invalid evidence subject")
    require(len(files) == len(MEDIA) and {f["name"] for f in files} == MEDIA.keys(), "unexpected evidence file set")
    layers = []
    for f in sorted(files, key=lambda f: f["name"]):
        require(re.fullmatch("[a-f0-9]{64}", f["sha256"]) and type(f["bytes"]) is int
                and 0 < f["bytes"] <= MAX_MANIFEST, "invalid evidence layer")
        layers.append({"mediaType": MEDIA[f["name"]], "digest": "sha256:" + f["sha256"],
                       "size": f["bytes"], "annotations": {TITLE: f["name"]}})
    data = {"schemaVersion": 2, "mediaType": MANIFEST, "artifactType": ARTIFACT_TYPE,
            "config": descriptor("application/vnd.oci.empty.v1+json", EMPTY), "layers": layers,
            "subject": {"mediaType": INDEX, "digest": index_digest, "size": index_size}}
    return json.dumps(data, separators=(",", ":"), sort_keys=True).encode()


def receipt_manifest(identity):
    container = identity["container"]
    files = [f for record in identity["stable_evidence"].values() for f in record["files"]]
    return manifest(container["index_digest"], container["index_size"], files)


def present(tag, raw, auth):
    found = registry.read_manifest(tag, auth, MANIFEST, describe(raw), allow_absent=True)
    return describe(raw) if found is not None else None


def preflight(identity):
    raw = receipt_manifest(identity)
    return present(location(identity["container"]["index_digest"]), raw, registry.access())


def publish(identity, paths):
    """Upload missing content; a conflicting tagged manifest is always terminal."""
    raw = receipt_manifest(identity)
    data = json.loads(raw)
    auth = registry.access(write=True)
    tag = location(identity["container"]["index_digest"])
    if found := present(tag, raw, auth):
        return found
    registry.upload_blob(auth, data["config"]["digest"], EMPTY)
    for layer in data["layers"]:
        name = layer["annotations"][TITLE]
        with paths[name].open("rb") as stream:
            body = stream.read(layer["size"] + 1)
        require(describe(body) == layer["digest"] and len(body) == layer["size"], "evidence file changed: " + name)
        registry.upload_blob(auth, layer["digest"], body)
    if found := present(tag, raw, auth):
        return found
    try:
        registry.put_manifest(tag, auth, MANIFEST, raw)
    except (OSError, RuntimeError, ValueError):
        if found := present(tag, raw, auth):
            return found
        raise
    require(present(tag, raw, auth), "evidence publication is unconfirmed; recover with the same receipt")
    return describe(raw)


def check_index(raw, index_digest):
    require(describe(raw) == index_digest, "evidence index differs from the selected release")
    index = json.loads(raw, object_pairs_hook=unique_object)
    require(index["schemaVersion"] == 2 and index["mediaType"] == INDEX, "expected an OCI index")
    platforms, _ = index_children(index, require_attestations=True)
    return {name: item["digest"] for name, item in platforms.items()}


def hub_evidence(reader, index_digest):
    """Only a complete, unambiguous OCI referrer listing can identify the Hub proof."""
    matches = [item for item in reader.referrers(index_digest) if item.get("artifactType") == ARTIFACT_TYPE]
    if not matches:
        raise Missing("Docker Hub has no evidence referrer for this index")
    require(len(matches) == 1, "ambiguous Docker Hub evidence referrers")
    require(matches[0].get("mediaType") == MANIFEST, "invalid Docker Hub evidence media type")
    return matches[0]


def read_files(reader, index_digest, index_size, directory, expected_manifest=None):
    if reader.image == DESTINATION:
        ref = hub_evidence(reader, index_digest)
        raw = reader.manifest(ref["digest"])
        require(describe(raw) == ref["digest"] and len(raw) == ref["size"], "evidence referrer identity mismatch")
    else:
        raw = reader.manifest(location(index_digest))
    if expected_manifest is not None:
        require(raw == expected_manifest, "evidence manifest conflicts with the selected release")
    artifact = json.loads(raw, object_pairs_hook=unique_object)
    files = [{"name": layer["annotations"][TITLE], "bytes": layer["size"],
              "sha256": layer["digest"].removeprefix("sha256:")} for layer in artifact["layers"]]
    require(raw == manifest(index_digest, index_size, files), "evidence manifest has an unexpected subject or layout")
    require(reader.blob(artifact["config"], True) == EMPTY, "invalid evidence artifact config")
    for layer in artifact["layers"]:
        file = directory / layer["annotations"][TITLE]
        content = reader.blob(layer, True)
        require(len(content) == layer["size"] and describe(content) == layer["digest"], "damaged evidence layer")
        with file.open("xb") as destination:
            destination.write(content)
    return describe(raw)


def verify_files(reader, version, revision, index_digest, platforms, source_sha256, directory, *,
                 identity=None, oci_run=None):
    require(VERSION.fullmatch(version) and re.fullmatch("[0-9a-f]{40}", revision)
            and (source_sha256 is None or re.fullmatch("[0-9a-f]{64}", source_sha256)),
            "invalid release version, revision or source hash")
    index = reader.manifest(index_digest)
    require(check_index(index, index_digest) == platforms, "published platform digests differ")
    expected = receipt_manifest(identity) if identity is not None else None
    manifest_digest = read_files(reader, index_digest, len(index), directory, expected)
    archive = f"komodo-mcp-v{version}-source.tar.gz"
    runs = {scope: identity[scope + "_run"] if identity is not None else None for scope in stable_evidence.WORKFLOWS}
    native = stable_evidence.verify("native", directory, version, revision,
                                    {archive: source_sha256} if source_sha256 else None, run=runs["native"])
    source = {"name": archive, "digest": {"sha256": native["subjects"][archive]}, "uri": native["invocation"]}
    container = {"index_digest": index_digest, "platforms": {
        p: {"manifest_digest": d} for p, d in platforms.items()}}
    oci = stable_evidence.verify("oci", directory, version, revision, stable_evidence.subjects("oci", container),
                                 run=runs["oci"] or oci_run, source=source)
    return {"manifest_digest": manifest_digest, "native": native, "oci": oci}


def verify_mirror(reader, version, revision, index_digest, platforms, source_sha256=None, *,
                  directory=None, oci_run=None):
    """Authenticate both workflows and the source material connecting them using public registry evidence."""
    if directory is not None:
        require(not directory.exists(), "choose a new evidence output directory")
        directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory.parent if directory is not None else None) as tmp:
        files = Path(tmp) / "evidence"
        files.mkdir()
        result = verify_files(reader, version, revision, index_digest, platforms, source_sha256, files, oci_run=oci_run)
        if directory is not None:
            files.rename(directory)
        return result


def verify_main(reader, index_digest, source_sha256=None, *, directory=None, revision=None, version=None):
    raw = reader.manifest(index_digest)
    platforms = check_index(raw, index_digest)
    build = main_build(json.loads(raw, object_pairs_hook=unique_object))
    require((revision is None or build["revision"] == revision) and (version is None or build["version"] == version),
            "published main source or runtime version differs")
    for identifier in platforms.values():
        require(describe(reader.manifest(identifier)) == identifier, "published main platform manifest differs")
    proof = verify_mirror(reader, build["version"], build["revision"], index_digest, platforms, source_sha256,
                          directory=directory, oci_run=build)
    return {"build": build, "platforms": platforms, **proof}


def verify_public(reader, identity):
    reader = reader or Reader(SOURCE, {})
    container = identity["container"]
    source = stable_evidence.source_material(identity["distribution"])
    platforms = {p: d["manifest_digest"] for p, d in container["platforms"].items()}
    with tempfile.TemporaryDirectory() as tmp:
        return verify_files(reader, container["version"], container["revision"], container["index_digest"],
                            platforms, source["digest"]["sha256"], Path(tmp), identity=identity)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", choices=(SOURCE, DESTINATION), default=SOURCE)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--source", type=Path, help="also compare a local copy of the internal CI source bundle")
    parser.add_argument("--index-digest", required=True, help="The tested digest recorded for this release")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--main", action="store_true", help="verify the published main latest alias")
    mode.add_argument("--main-by-digest", action="store_true", help="verify a historical main image without reading latest")
    parser.add_argument("--output", type=Path, help="Retain all four verified files in a new directory")
    args = parser.parse_args(argv)
    require(digest(args.index_digest), "invalid image index digest")
    reader = Reader(args.registry, {})
    source_digest = sha256(args.source) if args.source else None
    if args.main or args.main_by_digest:
        if args.main:
            require(describe(reader.manifest("latest")) == args.index_digest, "latest differs from selected main digest")
        proof = verify_main(reader, args.index_digest, source_digest, directory=args.output,
                            revision=args.revision, version=args.version)
        if args.main:
            require(describe(reader.manifest("latest")) == args.index_digest, "published main latest changed during verification")
    else:
        tag = public_ref(args.version).rsplit(":", 1)[1]
        index = reader.manifest(tag if args.registry == SOURCE else tag[1:])
        platforms = check_index(index, args.index_digest)
        proof = verify_mirror(reader, args.version, args.revision, args.index_digest, platforms, source_digest,
                              directory=args.output)
    print(json.dumps(proof, indent=2))


if __name__ == "__main__":
    main()
