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
| Docker Hub OCI referrer attached to the index digest | Source and image SBOMs and signed provenance, discoverable without an extra Hub tag |
| `ghcr.io/enthouan/komodo-mcp:sha256-<index hex>.evidence` | Durable GHCR copy of the same signed evidence |
| `latest` on both registries | The published main build with commit-specific source and build instructions |

## Enable the writer

1. Sign in to Docker Hub as the owner of `enthouan`. Create or confirm the public `komodo-mcp` repository and check the namespace and repository name in its settings. Confirm the public [repository metadata](https://hub.docker.com/v2/namespaces/enthouan/repositories/komodo-mcp) independently while signed out. To enforce the version-pin policy in Hub, select **Specific tags are immutable** and match version tags with `^[0-9]+[.][0-9]+[.][0-9]+([-_].*)?$`. Keep `latest` mutable. [Docker Hub tag settings](https://docs.docker.com/docker-hub/repos/manage/hub-images/immutable-tags/)
2. Create a dedicated Docker Hub publishing token with repository Read and Write. Exclude Delete and unrelated access. Use repository-scoped access where available. For a personal namespace, a dedicated collaborator granted access only to this repository limits the reach of its personal access token. Enter the token privately in the `DOCKERHUB_TOKEN` secret of the `dockerhub` GitHub environment. Set the environment variable `DOCKERHUB_USERNAME` to the collaborator login when using one. It defaults to the namespace owner, `enthouan`; a personal token inherits its account's repository access within its selected permissions. [Docker token settings](https://docs.docker.com/security/access-tokens/personal-access-tokens/).
3. In the upstream repository's [environment settings](https://github.com/enthouan/komodo-mcp/settings/environments), confirm the `dockerhub` branch restriction to protected `main`, disabled administrator bypass and the existing required reviewer. Check the live protection against [the repository policy](../maintenance.md). **Keep the reviewer until the authorized cutover below.** Leave `DOCKERHUB_ALLOW_MANUAL_RECOVERY` unset. Verify that no repository or organization variable supplies it and that no higher-scope secret supplies the Hub token.
4. Check that the GHCR package is public and grants this repository's Actions token write access. Reserve `latest` for the reviewed writers. GitHub serializes both alias writers through read-back, and registry writes have no cross-client compare-and-swap. Before enabling the main publisher, inspect any pending Docker Hub deployments and drain or reject any older writers that still carry the stable-release `latest` policy.

The main caller passes `DOCKERHUB_TOKEN` by name. Keep the credential in the
`dockerhub` environment. Only the reconciliation step uses it, after deployment
protection and the writer's first-step checks.
[GitHub reusable workflow secrets](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows#using-inputs-and-secrets-in-a-reusable-workflow)

## Cutover

1. Land the guarded workflows on protected `main` with the reviewer in place.
   `PUBLISH_MAIN_IMAGES=true` enables promotion and the Dependabot coordinator.
   Inspect the preview and review any deployment for the intended digest.
2. Inventory prior `dockerhub.yml` dispatches and `main-image.yml` callers, including
   queued, waiting and in-progress attempts. Finish or reject old writers under
   review. [GitHub permits reruns for 30 days from the original run and retains its SHA and ref](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs).
   Rerunning old code can bypass the new guard. Check the actual run history
   again at activation. Keep review until all old runs capable of unguarded
   writes have aged out and any attempts started before expiry have drained.
   [Run 48430478053](https://github.com/enthouan/komodo-mcp/actions/runs/48430478053)
   is a pre-cutover caller. Never retry an old writer to repair a missing image.
3. With separate owner authorization, verify the flag is absent, no manual
   writer is pending, branch protection and environment restrictions are intact,
   and administrator bypass is disabled. Remove the reviewer only then. Read
   back the settings and [verify both public results](#verify-published-main).
   Restore review first if rolling back to an older writer or if any check fails.

After cutover, the `latest` job runs unattended for a verified `main-image.yml`
promotion or exact-revision recovery. It checks the original caller and SHA
even when the event is `workflow_dispatch`. Direct `dockerhub.yml` previews
remain read-only. Direct writes use a separate job that fails before checkout
or registry credentials unless the environment flag is exactly `true`.
Both writers require a successful preview and share the GHCR writer lock.

### Manual publication window

Use this window for **every direct write**, including initial stable release
publication, opted-in prerelease mirrors, exact-version retries and direct
`latest` repair. Prefer [main image recovery](#recover-a-missing-main-image)
for the current tip. A read-only preview needs no window.

1. Obtain owner authorization for the exact release or repair. Record the
   reviewed workflow revision, source revision, tag and available receipt and
   digest. Check for other queued writers. The reviewer affects routine main
   publication during the window too.
2. Before running `scripts/release.py publish` for a mirrored release or
   requesting any direct write, require **enthouan** as the `dockerhub`
   reviewer, allow self-review for the owner and keep administrator bypass
   disabled. Verify the reviewer and protected-main restriction. Only then set
   the **environment** variable `DOCKERHUB_ALLOW_MANUAL_RECOVERY=true`.
3. Run the authorized command. Verify the GHCR receipt, signed evidence and
   preview in that run before approving only the expected pending deployment.
   For an initial release, obtain the receipt from the primary publication.
4. On completion, failure or cancellation, remove the variable and confirm it
   is absent. Check queued, waiting and running writers, including retries.
   Drain or reject outstanding manual attempts under review. Restore the
   previous reviewer policy only after those checks and the cutover conditions
   above hold. Recheck the branch rule and disabled bypass. Record the
   anonymous verification and deployment outcome.

## Recover a missing main image

Ordinary merges start the normal push builds. For an
[eligible Dependabot squash](../maintenance.md#automatic-squash-and-publication),
GitHub suppresses the usual push workflow when the built-in token performs
the merge. A separate **Dependabot Auto-Merge** job with `actions: write`
immediately [dispatches the publisher with that token](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow#triggering-a-workflow-from-a-workflow).
Its summary records the confirmed squash SHA and the returned publication run.
The `dockerhub` preview always runs for a selected digest. Review applies
until cutover and during manual publication windows.

If dispatch fails or its response is lost, inspect the merged PR and existing
**Publish main image** runs first. For an authorized recovery set `revision`
to the **full 40-character merge commit** from the PR. Confirm it is still
the protected upstream tip and that `PUBLISH_MAIN_IMAGES=true`.

```sh
gh workflow run main-image.yml --repo enthouan/komodo-mcp --ref main -f revision="$revision"
```

The [dispatch ref selects a branch or tag](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event).
The automated caller checks the protected tip immediately before dispatch and
always supplies the confirmed squash SHA. The publisher and requested builds
also compare the captured SHA with the actual checkout and live protected tip.
If `main` advances during this handoff, the old request stops. Protected-tip
signing cannot guarantee an image for every superseded commit. Follow the
newer commit's own publication and recover it separately if needed. Never
substitute a newer SHA for the requested squash or roll back `latest`.

Supply only `revision` for manual recovery. Leave `distribution`,
`distribution_run` and `distribution_attempt` empty. Recovery builds are named
`Recover main image <SHA>`. Follow each dispatch link through to the final
publication and mirror results. A green dispatch means the request succeeded.
If a dispatch response is lost, inspect the runs for that SHA and repeat the
revision-only request so selection accounts for work already started.
Retrying just the dispatch job increments the attempt without regenerating
its signed artifacts. Use the revision-only request or rerun all build jobs
so the signatures and artifacts belong to the same attempt.

| Observed state | What happens |
| --- | --- |
| GHCR already serves the signed revision | Reuse the index, signed source hash, evidence manifest and both original invocations, even after Actions retention. The read-only Hub preview verifies the graph and evidence. Complete parity skips deployment and all registry writes. |
| Hub image, alias or evidence is incomplete | The protected `latest` job reconciles the verified GHCR inputs under the active environment rules. Matching indexes with a missing evidence referrer still need repair. |
| GHCR needs promotion | Verify the retained main OCI attempt and the exact native bundle identified by its receipt. Reuse the signed, tested index. |
| A required artifact is absent or expired | Select the newest usable signed native attempt for this SHA, or dispatch Native distribution. Its successful recovery completion continues with the exact run ID and attempt. Container distribution exercises both Linux platforms over both transports and triggers promotion. |
| Another build is running | Follow that build's completion. Retry the same request if it fails. Duplicate requests queue per revision. Conflicting identities, unverifiable signatures and inconclusive reads require investigation. |

Recovery uses [explicit workflow dispatches](https://docs.github.com/en/actions/concepts/security/github_token)
with the built-in token. After signing, each distribution calls
`continue-main-image.yml` to request the publisher again with its exact SHA,
workflow, run ID and attempt. Only that separate job can dispatch the next step.
It checks the protected tip and has no checkout, signing or registry credentials.
The publisher queues behind the distribution in the same per-commit concurrency
group. No runner waits for a build. The publisher requires the successful
attempt and verifies its artifacts and signatures. A missing or expired input
on this path fails the run instead of launching the same build again.

Ordinary pushes and standalone container builds still publish through the
Container distribution `workflow_run` event. The publisher ignores recovery
completions on that path. All paths use the same Docker Hub preview and writer.

Recovery builds only the signed `main` OCI variant, with the same amd64 and
arm64 stdio and authenticated HTTP checks. It supplies no versioned release
candidate. Ordinary protected-main pushes and standalone container dispatches
retain both variants. Standalone native dispatch remains available without
`recovery_revision`. To intentionally produce a new container candidate,
dispatch `container-distribution.yml`
on `main` with both `native_run` and `native_attempt` for that exact commit. Leave
the recovery fields empty. Rerun all build jobs together to keep artifacts on one
attempt. Use the [exact-version procedure](#publish-or-recover-an-exact-version)
for releases.

### Verifying the next automated squash

Record the PR, check attempts, merge response, dispatch run, triggering SHA,
build attempts, promotion, preview and deployment. Check that exactly one
`assemble (main)` job ran the `Validate native inputs and assemble the scratch OCI archive`
step. Verify both public tags and confirm that no review was required.
For an authorized retry test, repeat the revision-only request and confirm
that it creates no build, write or deployment.

## Verify published main

The protected publisher acquires the completed Container distribution attempt and its exact Native distribution inputs by immutable Actions artifact ID and digest. It authenticates both signatures, checks the platform images and all four runtime results, and stages the image and durable evidence on GHCR. A fresh protected-main check and the order of signed workflow runs and attempts govern the alias write. Once GHCR confirms the public alias, the `dockerhub` preview and protected writer receive the digest and evidence identity. A newer GHCR promotion supersedes a queued Hub copy. A failed later build leaves the last published GHCR digest eligible for Hub recovery.

Use the confirmed merge SHA as `revision`, the package `version` from that commit’s
`Cargo.toml`, and the verified index `digest` from promotion or recovery. Run from
a checkout that has the verifier. Inspect each command’s result independently.
Require both outputs to match the expected revision and index, and compare
`platforms.linux/amd64`, `platforms.linux/arm64`, `manifest_digest`, the native
source subject hash and both signed invocation URLs across registries.

```sh
(
  verification_status=0
  for registry in ghcr.io docker.io; do
    python3 scripts/public_evidence.py --main --registry "$registry/enthouan/komodo-mcp" \
      --revision "$revision" --version "$version" --index-digest "$digest" || {
        printf 'Verification failed for %s\n' "$registry" >&2
        verification_status=1
      }
  done
  exit "$verification_status"
)
```

Each command reads `latest`, the index and both platform manifests anonymously, verifies the signed native and OCI evidence and rechecks the alias. Record both platform digests, the matching evidence manifest digest, the two signing invocations, and the GHCR promotion and Hub preview/writer URLs. If GHCR advances during verification, start again with its new published digest.

### Retire legacy Docker Hub evidence tags

The Hub writer publishes only image tags. It copies the signed evidence by digest and
requires Docker Hub's [OCI Referrers API](https://github.com/opencontainers/distribution-spec/blob/main/spec.md#listing-referrers)
to identify it by the image index. The GHCR evidence tag remains in use. Run the updated
verifier for earlier main builds, since older checkouts read the Hub tag directly.

1. Wait for the updated publisher to verify a main build. Check for older queued writers.
   Inventory only Hub tags matching `^sha256-[0-9a-f]{64}[.]evidence$`. Record each tag's
   manifest digest and the image index digest encoded in its name.
2. For each index, run the two commands above with `--main-by-digest` in place of
   `--main` and the original commit, version and index digest. Require identical results
   and a `manifest_digest` matching the Hub tag. Retain the files with `--output` in
   separate, new directories. Stop on a missing, ambiguous or conflicting referrer.
3. With explicit owner approval, recheck the tag digest and remove only that tag in
   [Docker Hub Tags](https://hub.docker.com/repository/docker/enthouan/komodo-mcp/tags).
   Start with one old build. Leave image manifests, referrers, `latest`, versions and GHCR
   intact. Keep deletion permission out of the publisher.
4. Confirm the tag is gone and repeat the digest checks before continuing. If discovery
   or verification fails, stop and preserve the GHCR copy and recorded identities for
   recovery. Recheck both current `latest` aliases with `--main` after cleanup.

### Retry the main copy

For the protected tip, use the one-dispatch recovery above. For a direct preview on protected `main`, use the `revision`, `digest`, `source_sha256` and `evidence_digest` from the GHCR promotion. The recovery remains eligible as long as GHCR still serves that exact index at `latest`. It uses the durable public evidence after Actions artifacts expire.

```sh
gh workflow run dockerhub.yml --repo enthouan/komodo-mcp --ref main \
  -f tag=latest -f revision="$revision" -f digest="$digest" \
  -f source_sha256="$source_sha256" -f evidence_digest="$evidence_digest" -f publish=false
```

For a direct repair, open the [manual publication window](#manual-publication-window)
before requesting `publish=true` on those same inputs. A completed matching
retry performs zero registry writes.

## Publish or recover an exact version

**Before the first v1.0.0 publication and every mirrored release thereafter**,
open the [manual publication window](#manual-publication-window) before the
[release helper's publish command](../../.agents/skills/komodo-mcp-release/SKILL.md#docker-hub-publishing).
It directly dispatches `dockerhub.yml` with `publish=true`. This exact-version
deployment requires owner review even after unattended main cutover.
Use [#51](https://github.com/enthouan/komodo-mcp/issues/51) for the release,
[#153](https://github.com/enthouan/komodo-mcp/issues/153) for public verification
and [#52](https://github.com/enthouan/komodo-mcp/issues/52) for install checks.
Keep the original 0.x references. Activate public links only after verification.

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
Hub digests, platform and referrer digests and proposed writes. It requires zero uploaded GitHub assets and checks both automatic source downloads against the release commit, reads the GHCR evidence tag derived from the index digest and verifies both inventories and both signed provenance bundles against the GHCR graph. A reader streams the
configurations and layers and verifies their sizes and digests with anonymous registry access.
The [pinned registry client](https://github.com/regclient/regclient/releases/tag/v0.11.7)
discovers additional OCI referrers. GitHub access for release metadata and proof verification
uses the workflow's read-only token.

For authorized recovery, open the manual publication window and add `--authorized`
to the same command. Review that run's preview before approving its deployment.
Close the window even if publication fails.
The writer rechecks the original annotated tag, published release and source evidence,
then recursively copies the tested image by digest with `--referrers`. If necessary it copies the evidence separately to the same manifest digest on Hub. It checks that exactly one Komodo evidence referrer matches the GHCR manifest and verifies both signed bundles against Hub's anonymously read graph. Both registries carry the original build's bytes. Record the mirror result separately from the primary receipt.

| Observed result | Recovery |
| --- | --- |
| Exact tag and evidence already match | Record the anonymous verification result. A complete matching retry performs zero registry writes. |
| Version tag or evidence referrer absent, or matching version has confirmed missing content | Preview the original inputs and rerun the protected copy. |
| Lost response | Inspect read-back of the immutable tag, graph and evidence. A retry starts with the observed state. |
| Conflicting version, ambiguous evidence, digest mismatch or inconclusive read | Investigate the reported identities and credentials. Preserve the existing tags. |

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

After verifying the Hub index, update the version, digest and tagged links in the [Docker Hub overview](dockerhub-overview.md) and publish it to the repository on Docker Hub. Inspect the public overview, exact tag, latest tag, source, license and verification links signed out. Activate the verified Hub links on the website and check them from the live guide.
