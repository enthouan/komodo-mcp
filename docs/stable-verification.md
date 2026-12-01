# Verify a stable release

Docker stdio and Docker Compose use the same image index. The [installation guide](https://komodo-mcp.com/getting-started/) gives the verified image pin. For a v1 release, use its verification record to connect the image and the Corresponding Source archive to the same Git commit. The release page is the starting point for the source checksum, platform digests, signed provenance and bills of materials. [Project releases](https://github.com/enthouan/komodo-mcp/releases)

## Verify the Corresponding Source

Use a published v1 release and a new directory. Set `tag` to its exact tag and `source_sha256` to the 64-character source digest from its verification record. The uploaded archive includes the locked build inputs, license, notices and offline build instructions.

```sh
(
  set -eu
  : "${tag:?Set tag to the published release tag}"
  : "${source_sha256:?Set source_sha256 from the verified release record}"
  archive="komodo-mcp-${tag}-source.tar.gz"
  gh release download "$tag" --repo enthouan/komodo-mcp --pattern "$archive"
  printf '%s  %s\n' "$source_sha256" "$archive" > source.sha256
  if command -v sha256sum >/dev/null; then
    sha256sum -c source.sha256
  else
    shasum -a 256 -c source.sha256
  fi
)
```

Use the source attestation linked from that release to authenticate the archive and its build. Match its subject digest to the checksum above, and its repository, source commit and signing workflow to the release record. Follow the archive's build instructions to reproduce the executable from the included sources.

## Verify the container and its SBOM

Copy the full GHCR image reference from the guide, including `@sha256:…`, into `image`. Docker Buildx can read the pinned index before you run the software.

```sh
(
  set -eu
  : "${image:?Set image to the verified digest-pinned GHCR reference}"
  docker buildx imagetools inspect --raw "$image" > index.json
  jq -er '
    [.manifests[] | select(.platform.os == "linux") |
      {arch: .platform.architecture, digest}] |
    if (map(.arch) | sort) == ["amd64", "arm64"]
    then .[] | "linux/\(.arch) \(.digest)"
    else error("expected one linux/amd64 and one linux/arm64 manifest") end
  ' index.json
)
```

Compare both platform digests with the release record. Verify the signed image provenance and SBOM using the evidence and verification commands linked from that release. Check the index digest, both platform subjects, source commit and build identity. Use the verified index pin for either transport. Docker selects the manifest for the host's architecture.

## Maintainer runbook

The [release procedure](https://github.com/enthouan/komodo-mcp/blob/main/.agents/skills/komodo-mcp-release/SKILL.md) covers publication and independent verification. Enable a stable install pin after the source archive, public image and evidence have passed verification. The Docker Hub pin becomes available after a separate digest comparison against the verified GHCR image.
