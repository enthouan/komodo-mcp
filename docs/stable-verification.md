# Verify a stable release

From v1.0.0, the GitHub Release has zero uploaded assets and offers GitHub's automatic `Source code (zip)` and `Source code (tar.gz)` downloads. Use the image digest in the release notes to verify the same Linux amd64/arm64 image that passed Docker stdio and Compose HTTP checks. The tagged source builds with pinned dependencies downloaded online; see [Build from tagged source](distribution.md#build-from-tagged-source).

The [installation guide](https://komodo-mcp.com/getting-started/) gives the verified image pin and Compose instructions.

## Verify the source and image

Use an empty working directory, Git, Python 3.11+ and a GitHub CLI with `gh attestation verify --source-digest` support. The source, registry content and Sigstore trust roots are publicly readable. These steps work without an Actions artifact or registry login.

1. Open the [GitHub Releases](https://github.com/enthouan/komodo-mcp/releases) page and choose the version you want. Copy the full `sha256:…` index digest from its image pin.
2. Get the verifier at the exact commit named by the annotated tag. GitHub's automatic ZIP and tar downloads contain that same source tree. Compare the resolved commit with the release notes before continuing.

   ```sh
   set -eu
   repo=enthouan/komodo-mcp
   version=1.0.0
   tag="v$version"
   revision=$(git ls-remote "https://github.com/$repo.git" "refs/tags/$tag^{}" | awk '{print $1}')
   test "${#revision}" = 40
   git clone --quiet --depth 1 --branch "$tag" "https://github.com/$repo.git" verified-source
   test "$(git -C verified-source rev-parse HEAD)" = "$revision"
   ```

3. Replace the digest below with the full value you copied. Run the verifier before running the image.

   ```sh
   index_digest='sha256:REPLACE_WITH_64_HEX_DIGITS'
   python3 verified-source/scripts/public_evidence.py \
     --registry "ghcr.io/$repo" --version "$version" --revision "$revision" \
     --index-digest "$index_digest" --output ghcr-evidence
   ```

A successful result lists the evidence manifest digest and two verified workflow invocations. The source filename and hash in `native.subjects` identify the internal vendored build input. GitHub generates its ZIP and tarball separately. Check the index and both platform digests in `oci.subjects`. Use `ghcr.io/enthouan/komodo-mcp@sha256:…` with the verified index digest for installation. Once a release's Docker Hub mirror has passed public verification, you can repeat this check with `--registry "docker.io/$repo" --output hub-evidence`. Both results must identify the same evidence manifest, subjects and signing runs.

The optional `--source` argument verifies a separately obtained internal build-input archive against its signed hash. It is unnecessary for normal image verification. [Recreate the source inputs and notices](distribution.md#recreate-the-images-source-inputs-and-notices) describes their pinned sources.

## Where the signatures and inventories live

The publisher attaches a single OCI artifact containing four files to the image index.
On GHCR, the verifier reads `ghcr.io/enthouan/komodo-mcp:sha256-<index hex>.evidence`.
On Docker Hub, it finds the same manifest by asking for the index's OCI referrers and
selecting the unique `application/vnd.komodo-mcp.release-evidence.v1+json` artifact.
This keeps the Docker Hub tag list for runnable images. The verifier checks the
manifest digest and size from the referrer, the exact index it describes and every
file against its descriptor. The four files in the output directory are listed below.

| File | What it covers |
| --- | --- |
| `native.sbom.cdx.json` | Internal source input and its full locked crate inventory, toolchain runtime sources and CA inputs. |
| `native.provenance.sigstore.json` | The source workflow signature over the internal input digest and its CycloneDX inventory. |
| `oci.sbom.cdx.json` | The index, both platform manifests, the compiled crate sets for their Linux executables and the runtime and CA inputs. |
| `oci.provenance.sigstore.json` | The container workflow signature over the index, both platform digests and their CycloneDX inventory. The signed build materials identify the same source archive and source workflow invocation. |

The verifier uses `gh attestation verify` on each inventory and its bundle. It requires a GitHub-hosted Actions signer for this repository's `native-distribution.yml` or `container-distribution.yml` workflow on `refs/heads/main`. It checks the source and signer commit, the run and attempt in the signing certificate, the provenance subjects, and the hashes in each inventory. Selecting a different index, platform, revision or workflow fails verification. When an internal source archive is supplied, its bytes must match the signed hash.

## Maintainer verification and recovery

The candidate workflows retain their unsigned input and signed output as separate Actions artifacts. The authorized publisher checks the immutable artifact identities and signatures, publishes the tested image by digest and records the source input and evidence manifest identities in the publication receipt. Use `scripts/release.py verify` with that receipt for independent read-back, including zero uploaded assets and both automatic downloads' embedded commit identities. A matching retry reuses already published evidence. A conflicting GHCR evidence tag or conflicting Docker Hub referrer stops publication for inspection. The signed public files remain available in the registry when the workflow artifacts expire. Historical releases use their original receipts and asset sets. [Release procedure](https://github.com/enthouan/komodo-mcp/blob/main/.agents/skills/komodo-mcp-release/SKILL.md)

See the [Docker Hub runbook](releases/dockerhub.md#verify-published-main) for the independent check of a published main build at `latest`.
