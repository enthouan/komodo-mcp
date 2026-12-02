"""Exercise a recursive copy of a tested OCI candidate on a disposable native Linux runner."""
import argparse
import json
import os
from pathlib import Path
import platform
import secrets
import subprocess
import tempfile

from container_release import ARCHIVE, RECEIPT, check, describe, sha_file, validate_receipt


def copy_candidate(candidate, receipt, directory, target_platform, name):
    archive = candidate / ARCHIVE
    check(sha_file(archive) == receipt["archive"]["sha256"], "fixture archive differs from the tested candidate")
    source, copied = ("ocidir://" + str(directory / role) for role in ("source", "mirror"))
    config = directory / "regctl.json"
    config.write_text(json.dumps({"incDockerCred": False, "incDockerCert": False}))
    env = {"PATH": os.environ["PATH"], "REGCTL_CONFIG": str(config), "HOME": str(directory)}

    def regctl(*args):
        return subprocess.check_output(["regctl", *args], env=env, timeout=240)

    index = receipt["index_digest"]
    regctl("image", "import", source + ":candidate", archive)
    regctl("image", "copy", "--force-recursive", "--referrers", source + "@" + index, copied + ":version")
    index_bytes = regctl("manifest", "get", copied + ":version", "--format", "raw-body")
    check(describe(index_bytes) == index, "copied index differs from candidate")
    for item in json.loads(index_bytes)["manifests"]:
        raw = regctl("manifest", "get", copied + "@" + item["digest"], "--format", "raw-body")
        check(describe(raw) == item["digest"] and len(raw) == item["size"], "copied child manifest differs")
    exported = directory / "mirror.tar"
    regctl("image", "export", "--name", name, "--platform", target_platform, copied + "@" + index, exported)
    return exported


def exercise(candidate, revision, version, target_platform):
    from container_smoke import docker, exercise_image

    native = {"x86_64": "linux/amd64", "aarch64": "linux/arm64"}
    check(platform.system() == "Linux" and native.get(platform.machine()) == target_platform,
          "use a matching native Linux runner")
    receipt = validate_receipt(json.loads((candidate / RECEIPT).read_bytes()), revision=revision, version=version)
    check(receipt["schema_version"] == 2, "fixture needs a candidate tested on both transports and platforms")
    with tempfile.TemporaryDirectory() as tmp:
        name = "komodo-mcp-mirror-fixture:" + secrets.token_hex(12)
        exported = copy_candidate(candidate, receipt, Path(tmp), target_platform, name)
        try:
            docker("image", "load", "--input", exported)
            runtime = exercise_image(name, receipt, target_platform, tmp)
            check(runtime == receipt["runtime"][target_platform], "copied image runtime results differ from candidate")
        finally:
            docker("image", "rm", name, must_succeed=False)
    return runtime


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--platform", choices=("linux/amd64", "linux/arm64"), required=True)
    args = parser.parse_args()
    print(json.dumps(exercise(args.candidate, args.revision, args.version, args.platform), indent=2))
