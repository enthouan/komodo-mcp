# Verify a stable release

From v1.0.0, the GitHub Release includes one uploaded file, `komodo-mcp-v<VERSION>-source.tar.gz`. This Corresponding Source archive contains the locked build inputs, offline build instructions, license and third-party notices. Use the image digest in the release notes to verify the same Linux amd64/arm64 image that passed Docker stdio and Compose HTTP checks.

The [installation guide](https://komodo-mcp.com/getting-started/) gives the verified image pin and Compose instructions.

## Verify the source and image

Use an empty working directory, Git, curl, Python 3.11+ and a GitHub CLI with `gh attestation verify --source-digest` support. The source, registry content and Sigstore trust roots are publicly readable. These steps work without an Actions artifact or registry login.

1. Open the [GitHub Releases](https://github.com/enthouan/komodo-mcp/releases) page and choose the version you want. Copy the full `sha256:…` index digest from its image pin.
2. Download the uploaded Corresponding Source archive and get the verifier at the exact commit named by the annotated tag. GitHub's automatically generated ZIP and tar links contain a snapshot of the tag tree. The command below downloads the vendored build archive.

   ```sh
   set -eu
   repo=enthouan/komodo-mcp
   version=1.0.0
   tag="v$version"
   archive="komodo-mcp-$tag-source.tar.gz"
   curl --fail --location --silent --show-error \
     "https://github.com/$repo/releases/download/$tag/$archive" -o "$archive"
   revision=$(git ls-remote "https://github.com/$repo.git" "refs/tags/$tag^{}" | awk '{print $1}')
   test "${#revision}" = 40
   git clone --quiet --depth 1 --branch "$tag" "https://github.com/$repo.git" verified-source
   test "$(git -C verified-source rev-parse HEAD)" = "$revision"
   ```

3. Replace the digest below with the full value you copied. Run the verifier before extracting the archive or running the image.

   ```sh
   index_digest='sha256:REPLACE_WITH_64_HEX_DIGITS'
   python3 verified-source/scripts/public_evidence.py \
     --registry "ghcr.io/$repo" --version "$version" --revision "$revision" \
     --source "$archive" --index-digest "$index_digest" --output ghcr-evidence
   ```

A successful result lists the evidence manifest digest and two verified workflow invocations. Check the source filename and hash in `native.subjects` and the index and both platform digests in `oci.subjects`. Use `ghcr.io/enthouan/komodo-mcp@sha256:…` with the verified index digest for installation. For a release whose notes list the verified Docker Hub mirror, repeat the command with `--registry "docker.io/$repo" --output hub-evidence`. Both results must identify the same evidence manifest, subjects and signing runs.

## Where the signatures and inventories live

The publisher attaches an OCI artifact to the image index. Its tag is `sha256-<64 hex digits of the index>.evidence` in the same repository as the image. For example, its GHCR reference is `ghcr.io/enthouan/komodo-mcp:sha256-<index hex>.evidence`. The verifier reads that tag, compares its subject to the exact index bytes and checks every file against the manifest descriptors. The four files in the output directory are:

| File | What it covers |
| --- | --- |
| `native.sbom.cdx.json` | Corresponding Source archive and its full locked crate inventory, toolchain runtime sources and CA inputs. |
| `native.provenance.sigstore.json` | The source workflow signature over the archive digest and its CycloneDX inventory. |
| `oci.sbom.cdx.json` | The index, both platform manifests, the compiled crate sets for their Linux executables and the runtime and CA inputs. |
| `oci.provenance.sigstore.json` | The container workflow signature over the index, both platform digests and their CycloneDX inventory. The signed build materials identify the same source archive and source workflow invocation. |

The verifier uses `gh attestation verify` on each inventory and its bundle. It requires a GitHub-hosted Actions signer for this repository's `native-distribution.yml` or `container-distribution.yml` workflow on `refs/heads/main`. It checks the source and signer commit, the run and attempt in the signing certificate, the provenance subjects, and the hashes in each inventory. Altering the downloaded archive or selecting a different index, platform, revision or workflow fails verification.

## Maintainer verification and recovery

The candidate workflows retain their unsigned input and signed output as separate Actions artifacts. The authorized publisher checks the immutable artifact identities and signatures, publishes the tested image by digest and records the source asset and evidence manifest identities in the v4 publication receipt. Use `scripts/release.py verify` with that receipt for independent read-back. A matching retry reuses already published evidence. A conflicting immutable evidence tag stops publication for inspection. The signed public files remain available in the registry when the workflow artifacts expire. Historical releases use their original receipts and asset sets. [Release procedure](https://github.com/enthouan/komodo-mcp/blob/main/.agents/skills/komodo-mcp-release/SKILL.md)
