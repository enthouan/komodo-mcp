"""Anonymous OCI graph inspection for Docker Hub publishing."""

import hashlib
import json
import subprocess
from urllib import error, parse, request

from container_release import INDEX, MANIFEST, MAX_LAYER, REPOSITORY, TARGETS, check, describe, digest, verify_config
from distribution import unique_object

SOURCE = "ghcr.io/" + REPOSITORY
DESTINATION = "docker.io/" + REPOSITORY
MAX_MANIFEST = 4 * 1024 * 1024


class Missing(Exception):
    """The registry explicitly reported a missing manifest or blob."""


class Redirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check(parse.urlsplit(newurl).scheme == "https", "insecure registry redirect")
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected:
            redirected.remove_header("Authorization")
        return redirected


def repository_public():
    url = "https://hub.docker.com/v2/namespaces/enthouan/repositories/komodo-mcp"
    with request.urlopen(url, timeout=30) as response:
        item = json.load(response)
    check(item["namespace"] == "enthouan" and item["name"] == "komodo-mcp" and item["is_private"] is False,
          "confirm the public Docker Hub repository before publishing")


class Reader:
    def __init__(self, image, anonymous_env):
        self.image = image
        self.env = anonymous_env
        self.opener = request.build_opener(Redirect())
        if image == SOURCE:
            self.host, self.service, self.auth = "ghcr.io", "ghcr.io", "https://ghcr.io/token"
        elif image == DESTINATION:
            self.host, self.service, self.auth = "registry-1.docker.io", "registry.docker.io", "https://auth.docker.io/token"
        else:
            raise ValueError("unexpected registry for Docker Hub publishing")
        self.token = None

    def open(self, kind, reference):
        url = f"https://{self.host}/v2/{REPOSITORY}/{kind}/{reference}"
        for attempt in range(2):
            if not self.token:
                params = parse.urlencode({"service": self.service, "scope": f"repository:{REPOSITORY}:pull"})
                with self.opener.open(self.auth + "?" + params, timeout=30) as response:
                    self.token = json.load(response)["token"]
            accept = {"manifests": f"{INDEX}, {MANIFEST}", "referrers": INDEX}.get(kind, "*/*")
            req = request.Request(url, headers={"Accept": accept})
            req.add_unredirected_header("Authorization", "Bearer " + self.token)
            try:
                return self.opener.open(req, timeout=90)
            except error.HTTPError as failure:
                with failure:
                    if failure.code == 401 and attempt == 0:
                        self.token = None
                        continue
                    if kind in ("manifests", "blobs") and failure.code == 404 and failure.geturl() == url:
                        body = json.loads(failure.read(8192)).get("errors", [])
                        codes = {entry.get("code") for entry in body}
                        if codes == {"NAME_UNKNOWN"} and self.image == DESTINATION and kind == "manifests":
                            # A public, provisioned Hub repo can lack its Distribution namespace until the first push.
                            repository_public()
                            raise Missing(f"{self.image} has no published tags") from None
                        if codes == ({"MANIFEST_UNKNOWN"} if kind == "manifests" else {"BLOB_UNKNOWN"}):
                            raise Missing(f"{self.image} is missing {kind}/{reference}") from None
                    raise RuntimeError(f"{self.image} {kind}/{reference}: HTTP {failure.code}") from None

    def manifest(self, ref):
        with self.open("manifests", ref) as response:
            raw = response.read(MAX_MANIFEST + 1)
            check(len(raw) <= MAX_MANIFEST and response.headers.get("Docker-Content-Digest") == describe(raw),
                  "manifest content digest or size mismatch")
        return raw

    def blob(self, desc, capture):
        identifier, size = descriptor(desc, MAX_LAYER)
        buf = bytearray()
        hashed = hashlib.sha256()
        length = 0
        with self.open("blobs", identifier) as response:
            while chunk := response.read(256 * 1024):
                length += len(chunk)
                check(length <= size, "oversized registry blob")
                hashed.update(chunk)
                if capture:
                    check(length <= MAX_MANIFEST, "oversized image config")
                    buf.extend(chunk)
        check(identifier == "sha256:" + hashed.hexdigest() and size == length, "blob identity mismatch")
        return bytes(buf)

    def referrers(self, identifier):
        if self.image == DESTINATION:
            # Public verification needs no regctl installation or fallback tags on Hub.
            check(digest(identifier), "invalid referrers subject")
            with self.open("referrers", identifier) as response:
                check(response.status == 200 and not response.headers.get("Link"),
                      "incomplete Docker Hub referrers response")
                raw = response.read(MAX_MANIFEST + 1)
            check(len(raw) <= MAX_MANIFEST, "oversized Docker Hub referrers response")
            index = json.loads(raw, object_pairs_hook=unique_object)
            check(isinstance(index, dict) and index.get("schemaVersion") == 2 and index.get("mediaType") == INDEX
                  and isinstance(index.get("manifests"), list), "invalid Docker Hub referrers index")
            for item in index["manifests"]:
                descriptor(item, MAX_MANIFEST)
            return index["manifests"]
        result = subprocess.run(["regctl", "artifact", "list", self.image + "@" + identifier,
                                 "--format", "{{json .Descriptors}}"], check=True,
                                capture_output=True, env=self.env, timeout=120)
        found = json.loads(result.stdout)
        check(isinstance(found, list), "invalid referrers response")
        return found


def descriptor(item, limit):
    check(isinstance(item, dict) and digest(item.get("digest")) and type(item.get("size")) is int
          and 0 <= item["size"] <= limit,
          "invalid OCI descriptor")
    return item["digest"], item["size"]


def tag_digest(reader, tag):
    try:
        return describe(reader.manifest(tag))
    except Missing:
        return None


def graph(reader, identifier, version, revision, *, evidence_digest=None, main=False):
    """Verify the index, its descriptor closure and the attached OCI referrers, including their blobs."""
    roots = reader.manifest(identifier)
    check(describe(roots) == identifier, "index digest mismatch")
    root = json.loads(roots)
    check(root["mediaType"] == INDEX and root["schemaVersion"] == 2, "expected an OCI index")
    platforms = {}
    for item in root["manifests"]:
        platform = item.get("platform", {})
        name = f"{platform.get('os')}/{platform.get('architecture')}"
        if name in TARGETS:
            check(name not in platforms, "duplicate Linux platform")
            platforms[name] = item["digest"]
    check(set(platforms) == set(TARGETS) and len(set(platforms.values())) == len(TARGETS), "wrong Linux platforms")

    by_digest = {value: key for key, value in platforms.items()}

    def config_check(key, raw):
        verify_config(json.loads(raw), version, revision, by_digest[key], main=main)

    closure = manifest_closure(reader, roots, identifier, configs=by_digest, check_config=config_check,
                               separate_evidence=evidence_digest)
    return {"index_digest": identifier, "platforms": platforms, **closure}


def evidence_graph(reader, identifier, index_digest):
    raw = reader.manifest(identifier)
    check(describe(raw) == identifier, "evidence digest differs from release")
    artifact = json.loads(raw)
    check(artifact["schemaVersion"] == 2 and artifact["mediaType"] == MANIFEST,
          "expected release evidence manifest")
    index = reader.manifest(index_digest)
    check(describe(index) == index_digest and artifact.get("subject") == {
        "mediaType": INDEX, "digest": index_digest, "size": len(index)}, "unexpected release evidence subject")
    closure = manifest_closure(reader, raw, identifier, external_subject=(index_digest, len(index)))
    return {"manifest_digest": identifier, **closure}


def manifest_closure(reader, raw, identifier, *, configs=(), check_config=None,
                     separate_evidence=None, external_subject=None):
    """Hash every referenced manifest and blob, checking referrer subjects in both directions."""
    seen = {}
    blobs = set()
    refs = {}
    subjects = {}

    def walk(raw, key):
        if key in seen:
            return
        check(len(seen) < 512, "oversized OCI graph")
        seen[key] = len(raw)
        node = json.loads(raw)
        if "subject" in node:
            subjects[key] = descriptor(node["subject"], MAX_MANIFEST)
        children = []
        if node["mediaType"] == INDEX:
            children.extend(node["manifests"])
        else:
            check(node["mediaType"] == MANIFEST and node["schemaVersion"] == 2, "unsupported child manifest")
            for pos, desc in enumerate([node["config"], *node["layers"]]):
                blob_key = descriptor(desc, MAX_LAYER)
                capture = pos == 0 and key in configs
                if capture or blob_key not in blobs:
                    data = reader.blob(desc, capture)
                    if capture:
                        check_config(key, data)
                    blobs.add(blob_key)
        attachments = reader.referrers(key)
        if key == identifier and separate_evidence is not None:
            # Evidence is independently walked by digest, even if GHCR omits its referrer edge.
            attachments = [item for item in attachments if item["digest"] != separate_evidence]
        refs[key] = {item["digest"] for item in attachments}
        for desc in children + attachments:
            child, size = descriptor(desc, MAX_MANIFEST)
            if child in seen:
                check(seen[child] == size, "manifest size mismatch")
                continue
            data = reader.manifest(child)
            check(describe(data) == child and len(data) == size, "child manifest identity mismatch")
            walk(data, child)

    walk(raw, identifier)
    # Some registries additionally advertise in-index attestations through the referrers API.
    # The manifest bytes establish the subject relationship in both representations.
    for parent, attachments in refs.items():
        for child in attachments:
            check(subjects.get(child) == (parent, seen[parent]), "referrers API points at the wrong subject")
    for child, (parent, size) in subjects.items():
        if child == identifier and (parent, size) == external_subject:
            continue
        check(seen.get(parent) == size, "artifact subject is outside the verified graph")
        refs[parent].add(child)
    return {"referrers": {key: sorted(values) for key, values in refs.items()}, "blob_count": len(blobs)}
