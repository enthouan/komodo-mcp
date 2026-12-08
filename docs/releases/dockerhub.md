# Docker Hub publishing

GHCR is the primary image registry. Successfully published builds of protected `main` supply
`latest` in both registries. The manual release publisher supplies exact version tags from
the independently verified release candidate. Both use the existing `dockerhub` workflow and
deployment environment for Docker Hub.

| Tag or pin | Meaning |
| --- | --- |
| `ghcr.io/enthouan/komodo-mcp:v1.0.0` | Primary release image verified in #51 |
| `ghcr.io/enthouan/komodo-mcp:1.0.0` and `docker.io/enthouan/komodo-mcp:1.0.0` | Exact stable aliases for the same verified release index |
| `docker.io/enthouan/komodo-mcp@sha256:…` | The tested image for Docker stdio and Compose HTTP |
| `docker.io/enthouan/komodo-mcp:sha256-<index hex>.evidence` | Source and image SBOMs and signed provenance for the index |
| `latest` on both registries | The published main build with commit-specific source and build instructions |

## Enable the writer

1. Sign in to Docker Hub as the owner of `enthouan`. Create or confirm the public `komodo-mcp` repository and check the namespace and repository name in its settings. Confirm the public [repository metadata](https://hub.docker.com/v2/namespaces/enthouan/repositories/komodo-mcp) independently while signed out. It returned HTTP 404 at the pre-cut inspection. To enforce the version-pin policy in Hub, select **Specific tags are immutable** and match version and evidence tags with `^([0-9]+[.][0-9]+[.][0-9]+([-_].*)?|sha256-[0-9a-f]{64}[.]evidence)$`. Keep `latest` mutable. [Docker Hub tag settings](https://docs.docker.com/docker-hub/repos/manage/hub-images/immutable-tags/)
2. Create a dedicated Docker Hub publishing token with repository Read and Write. Exclude Delete and unrelated access. Use repository-scoped access where available. For a personal namespace, a dedicated collaborator granted access only to this repository limits the reach of its personal access token. Enter the token privately in the `DOCKERHUB_TOKEN` secret of the `dockerhub` GitHub environment. Set the environment variable `DOCKERHUB_USERNAME` to the collaborator login when using one. It defaults to the namespace owner, `enthouan`; a personal token inherits its account's repository access within its selected permissions. [Docker token settings](https://docs.docker.com/security/access-tokens/personal-access-tokens/).
3. In the upstream repository's [environment settings](https://github.com/enthouan/komodo-mcp/settings/environments), confirm the protected-branch restriction, maintainer review, and disabled admin bypass for `dockerhub`. Confirm the live protection for `main` against [the repository policy](../maintenance.md). The workflow accepts protected `main` for both reviewed automation and manual dispatch. Review each preview and approve its deployment as appropriate. The unattended caller takes inputs directly from a successful trusted GHCR promotion. Manual recovery needs explicit owner authorization for the selected digest and uses the same protected reviewer gate. Keep that gate in place unless an authorized policy change provides an equivalent approval mechanism for manual writes.
4. Check that the GHCR package is public and grants this repository's Actions token write access. Reserve `latest` for the reviewed writers. GitHub serializes both alias writers through read-back, and registry writes have no cross-client compare-and-swap. Before enabling the main publisher, inspect any pending Docker Hub deployments and drain or reject any older writers that still carry the stable-release `latest` policy.

The main caller passes `DOCKERHUB_TOKEN` by name. The reusable workflow resolves its value in the protected writer's environment after review. Keep the credential in the `dockerhub` environment. [GitHub reusable workflow secrets](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows#using-inputs-and-secrets-in-a-reusable-workflow)

## Cutover

1. Land the reviewed workflows after approval. Keep the repository variable `PUBLISH_MAIN_IMAGES` unset during preparation. Confirm the owner setup above, including the reviewer and the private token.
2. Use [#51](https://github.com/enthouan/komodo-mcp/issues/51) to cut and independently verify v1.0.0. The primary receipt supplies the first public version for [#153](https://github.com/enthouan/komodo-mcp/issues/153). Review the preview before approving the exact-version writer. Use the public install checks below for [#52](https://github.com/enthouan/komodo-mcp/issues/52). The 0.x releases keep their original GHCR references.
3. With authorization for the main registry writes, set `PUBLISH_MAIN_IMAGES=true` in the upstream repository's Actions variables. The next successful Container distribution on protected `main` triggers promotion. To start on the current tip, dispatch `container-distribution.yml` on `main` with the run ID and attempt of a successful Native distribution for that exact commit. If a candidate attempt needs a rerun, rerun all jobs so the candidate, runtime and signing artifacts share one attempt.
4. Verify both public results below. Publish the reviewed overview and activate the website links after the advertised references pass. Keep #153 open through public verification.

## Verify published main

The protected publisher acquires the completed Container distribution attempt and its exact Native distribution inputs by immutable Actions artifact ID and digest. It authenticates both signatures, checks the platform images and all four runtime results, and stages the image and durable evidence on GHCR. A fresh protected-main check and the order of signed workflow runs and attempts govern the alias write. Once GHCR confirms the public alias, the `dockerhub` preview and protected writer receive the digest and evidence identity. A newer GHCR promotion supersedes a queued Hub copy. A failed later build leaves the last published GHCR digest eligible for Hub recovery.

Use the `revision`, runtime `version` and index `digest` for the currently published main build. Run from a checkout that has the verifier.

```sh
for registry in ghcr.io docker.io; do
  python3 scripts/public_evidence.py --main --registry "$registry/enthouan/komodo-mcp" \
    --revision "$revision" --version "$version" --index-digest "$digest"
done
```

Each command reads `latest`, the index and both platform manifests anonymously, verifies the signed native and OCI evidence and rechecks the alias. Record both platform digests, the matching evidence manifest digest, the two signing invocations, and the GHCR promotion and Hub preview/writer URLs. If GHCR advances during verification, start again with its new published digest.

### Retry the main copy

Rerun a failed Hub job or start a fresh preview on protected `main`. Use the `revision`, `digest`, `source_sha256` and `evidence_digest` from the GHCR promotion. The recovery remains eligible as long as GHCR still serves that exact index at `latest`. It uses the durable public evidence after Actions artifacts expire.

```sh
gh workflow run dockerhub.yml --repo enthouan/komodo-mcp --ref main \
  -f tag=latest -f revision="$revision" -f digest="$digest" \
  -f source_sha256="$source_sha256" -f evidence_digest="$evidence_digest" -f publish=false
```

After reviewing the plan and obtaining authorization, request `publish=true` on the same inputs and review the protected deployment. A completed matching retry performs zero registry writes.

## Publish or recover an exact version

For new stable releases starting at v1.0.0, the authorized `scripts/release.py publish`
sequence verifies the primary GitHub Release, `vX.Y.Z` image and signed evidence, then
adds the numeric GHCR tag from the same index. It queues the Hub preview and protected
writer and saves the dispatch result alongside the primary receipt as
`release-publication.dockerhub.json` when the receipt is named `release-publication.json`.
Independent primary verification and preview review precede deployment approval. The
writer's read-back log records the mirror outcome. If the dispatch response is uncertain,
inspect Actions and use the original receipt for Hub-only recovery.

Stable releases and version recovery publish only their exact image reference and evidence.
A v1+ prerelease can opt into its exact copy with `--dockerhub-mirror`. Older receipts use
their original note and tag contract.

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
The writer rechecks the original annotated tag, published release and source evidence,
then recursively copies the tested image by digest with `--referrers`. It copies the evidence manifest by digest to its matching evidence tag and verifies both signed bundles against Hub's anonymously read graph. Both registries carry the original build's bytes. Record the mirror result separately from the primary receipt.

| Observed result | Recovery |
| --- | --- |
| Exact tag and evidence already match | Record the anonymous verification result. A complete matching retry performs zero registry writes. |
| Version or evidence tag absent, or matching version has confirmed missing content | Preview the original inputs and rerun the protected copy. |
| Lost response | Inspect read-back of the immutable tag, graph and evidence. A retry starts with the observed state. |
| Conflicting version or evidence tag, digest mismatch or inconclusive read | Investigate the reported identities and credentials. Preserve the existing tags. |

## Rehearse with a candidate

The Container distribution workflow downloads the tested candidate and copies it between two temporary OCI layouts using the same recursive copy flags as the Hub writer. The two native Linux runners each execute their copied platform image through Docker stdio and authenticated Compose HTTP against a disposable Core. Each job compares initialization, discovery, the bounded read and transport-specific results to the original candidate receipt. The jobs run without Docker Hub writer credentials.

To repeat the rehearsal, download the matching `komodo-mcp-oci-<commit>` Actions artifact to `candidate/` and use a clean native Linux Docker host with regctl v0.11.7, Python 3.11+, OpenSSL and Docker Compose. Check out the tested revision for the rehearsal.

```sh
python3 scripts/dockerhub_runtime.py --candidate ./candidate \
  --revision "$revision" --version "$version" --platform linux/amd64
```

Use `linux/arm64` on its native runner. The JSON result includes the index and platform digests, initialized version, scoped tool list, stdio EOF and removal, Compose health and bearer checks, and each transport's `list_stacks` outcome.

## Verify the public v1.0.0 mirror and installation

Use the verified #51 receipt. Read `v1.0.0` and `1.0.0` on GHCR and `1.0.0` on Docker Hub anonymously. Compare the index and both Linux platform digests and verify the same signed evidence using the [stable verifier](../stable-verification.md). Record the preview and writer URLs and attempts, release commit, source and destination index, both platform manifest digests, and referrer and provenance results on #153. Repeat once with the same verified inputs to confirm a zero-write result.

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
