# Docker Hub publishing

The manual release publisher builds the GitHub Release and promotes the tested image to GHCR.
The Docker Hub workflow publishes that image by its verified index digest, starting with
v1.0.0. If publishing to Docker Hub fails, you can retry it independently.

When the mirror is enabled for a release, add `--dockerhub-mirror` to the
primary `scripts/release.py publish` command. Its Installation appendix keeps
GHCR as the default and links Docker Hub beside the installation guide. Record
mirror publication as pending in the publication receipt and release tracking
record until this workflow confirms the public exact-version tag matches the
verified GHCR digest. The mirror run supplies the verified result separately;
record it on the release issue and enable the website link after read-back.
The primary release body stays identical during receipt-based recovery. A GHCR-only
release can precede the first selected mirror. Advance `latest` only after verifying
the newest eligible stable release. Prereleases publish their exact tag only.

| Tag or pin | Meaning |
| --- | --- |
| `ghcr.io/enthouan/komodo-mcp:v1.0.0` | Primary release image verified in #51 |
| `docker.io/enthouan/komodo-mcp:1.0.0` | Immutable copy of the same index |
| `docker.io/enthouan/komodo-mcp@sha256:…` | The tested image for Docker stdio and Compose HTTP |
| `docker.io/enthouan/komodo-mcp:sha256-<index hex>.evidence` | Source and image SBOMs and signed provenance for the index |
| `docker.io/enthouan/komodo-mcp:latest` | Most recent eligible published stable version |

## Enable the writer

1. Sign in to Docker Hub as the owner of `enthouan`. Create or confirm the public `komodo-mcp` repository and check the namespace and repository name in its settings. Confirm the public [repository metadata](https://hub.docker.com/v2/namespaces/enthouan/repositories/komodo-mcp) independently while signed out. An anonymous 404 requires owner inspection. To enforce the version-pin policy in Hub, select **Specific tags are immutable** and match version and evidence tags with `^([0-9]+[.][0-9]+[.][0-9]+([-_].*)?|sha256-[0-9a-f]{64}[.]evidence)$`. This leaves `latest` mutable. [Docker Hub tag settings](https://docs.docker.com/docker-hub/repos/manage/hub-images/immutable-tags/).
2. Create a dedicated Docker Hub publishing token with repository Read and Write. Exclude Delete and unrelated access. Use repository-scoped access where available. For a personal namespace, a dedicated collaborator granted access only to this repository limits the reach of its personal access token. Enter the token privately in the `DOCKERHUB_TOKEN` secret of the `dockerhub` GitHub environment. Set the environment variable `DOCKERHUB_USERNAME` to the collaborator login when using one. It defaults to the namespace owner, `enthouan`; a personal token inherits its account's repository access within its selected permissions. [Docker token settings](https://docs.docker.com/security/access-tokens/personal-access-tokens/).
3. In the upstream repository's [environment settings](https://github.com/enthouan/komodo-mcp/settings/environments), check that `dockerhub` restricts deployments to protected branches, requires the maintainer's review and disables admin bypass. The dispatch accepts only `main`. Reserve changes to the version and latest tags for this serialized workflow. Registry tag writes lack a cross-client compare-and-swap.

## Preview or recover

Run the publisher's receipt-based verification first. Record its release tag, full commit,
verified GHCR index digest and two platform digests on the release issue. Set `version` and
`revision` from that record. Keep the original publication receipt for every recovery. The maintainer’s GitHub CLI session needs
Actions write access to dispatch the workflow.

```sh
python3 scripts/release.py dockerhub --version "$version" --commit "$revision" \
  --receipt target/release-publication.json
```

Inspect the preview log. It identifies the annotated tag object on main, release, current
Hub digests, platform and referrer digests and proposed writes. It requires zero uploaded GitHub assets and checks both automatic source downloads against the release commit, reads the evidence tag derived from the index digest and verifies both inventories and both signed provenance bundles against the GHCR graph. A reader streams the
configurations and layers and verifies their sizes and digests with anonymous registry access.
The [pinned registry client](https://github.com/regclient/regclient/releases/tag/v0.11.7)
discovers additional OCI referrers. GitHub access for release metadata and proof verification
uses the workflow's read-only token.

After release authorization, request the same preview followed by the protected writer
by adding `--authorized` to the same command. Review the preview in that run before approving its deployment.
The writer rechecks the original annotated tag, release eligibility and source evidence,
then recursively copies the tested image by digest with `--referrers`. It copies the evidence manifest by digest to its matching evidence tag and verifies both signed bundles against Hub’s anonymously read graph. It advances `latest` only
for the current highest eligible stable release, after reading back the immutable pin.
Both registries carry the original build's bytes.

| Observed result | Recovery |
| --- | --- |
| Version and latest already match policy | Record the anonymous verification result. A complete matching retry performs zero registry writes. |
| Version or evidence tag absent, or matching version has confirmed missing content | Preview the original inputs and rerun the protected copy. |
| Lost response | Inspect read-back of the immutable tag, graph and latest. A retry starts with the observed state. |
| Conflicting version or evidence tag, unknown latest owner, digest mismatch or inconclusive read | Investigate the reported identities and credentials. Preserve the existing tags. |
| Older or prerelease retry | Verify its exact tag and preserve the current latest. |

## Rehearse with a candidate

The Container distribution workflow downloads the tested candidate and copies it between two temporary OCI layouts using the same recursive copy flags as the Hub writer. The two native Linux runners each execute their copied platform image through Docker stdio and authenticated Compose HTTP against a disposable Core. Each job compares initialization, discovery, the bounded read and transport-specific results to the original candidate receipt. The jobs run without Docker Hub writer credentials.

To repeat the rehearsal, download the matching `komodo-mcp-oci-<commit>` Actions artifact to `candidate/` and use a clean native Linux Docker host with regctl v0.11.7, Python 3.11+, OpenSSL and Docker Compose. Check out the tested revision for the rehearsal.

```sh
python3 scripts/dockerhub_runtime.py --candidate ./candidate \
  --revision "$revision" --version "$version" --platform linux/amd64
```

Use `linux/arm64` on its native runner. The JSON result includes the index and platform digests, initialized version, scoped tool list, stdio EOF and removal, Compose health and bearer checks, and each transport's `list_stacks` outcome.

## Public acceptance

After successful read-back, record the preview and writer URLs and attempts, release commit,
source and destination index, both platform manifest digests, referrer and provenance results
on #153. Repeat once with the same verified inputs to confirm a zero-write result.

Follow the live [first-install guide](https://komodo-mcp.com/getting-started/) against a disposable Core with a scoped read-only account. Use a fresh Docker configuration for anonymous pulls. Set `digest` to the full verified Hub index from read-back, and obtain `compose.yaml` from the release tag.

```sh
export DOCKER_CONFIG="$(mktemp -d)"
export KOMODO_MCP_IMAGE="docker.io/enthouan/komodo-mcp@${digest}"
docker pull "docker.io/enthouan/komodo-mcp:$version"
docker pull "$KOMODO_MCP_IMAGE"
docker image inspect "$KOMODO_MCP_IMAGE" --format '{{.Os}}/{{.Architecture}}'
```

- For a local client, set its command to `docker` and its arguments to `run --rm -i --env-file /absolute/private/komodo.env IMAGE_PIN`, replacing the path and `IMAGE_PIN` with the verified Hub pin. Preserve any private CA mount from the guide. Initialize MCP, discover the enabled tools and call `list_stacks` with `{"page":0,"page_size":1}`. Close the client input, confirm a successful stdio exit and verify that Docker removed the container.
- For Compose, configure the scoped Core credentials and a separate inbound bearer, then run `docker compose up -d --wait komodo-mcp`. Confirm health, reject a missing and an incorrect bearer with HTTP 401, initialize with the valid bearer, list the tools and perform the same bounded read. Run `docker compose down` and discard the temporary configuration.

Record both outcomes, platform and index digests, actual version, guide URL, tools, first reads and cleanup on #52 and link the evidence on #153. Independently repeat the [signed source and image check](../stable-verification.md) against Docker Hub.

Publish the [overview draft](dockerhub-overview.md) after replacing its placeholder with the verified Hub index digest. Inspect the public overview, exact tag, latest tag, source, license and verification links signed out. Activate the verified Hub links on the website and check them from the live guide.
