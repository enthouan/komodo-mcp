---
name: komodo-mcp-release
description: Prepare, publish, verify, or recover milestone and patch releases of enthouan/komodo-mcp, including Cargo/MCP version alignment, release PR review, exact merged-commit validation, annotated tags, GitHub Releases, and tracking closure.
---

# komodo-mcp release

## Scope and authorization

Every release has an annotated Git tag and a GitHub Release titled exactly
`vX.Y.Z`, with notes from `CHANGELOG.md`. Starting with the v0.8.0 series,
including its prereleases, publication requires packaged artifacts and the matching
two-platform GHCR image. The v0.8 and v0.9 publications retain their original
native downloads. For v1.0.0 and later, GitHub provides the automatic ZIP and tarball for the tag.
The Releases API must report zero uploaded assets. GHCR is the default image registry.
The authoritative publisher is
`python3 scripts/release.py publish`; there is no automatic release workflow.
Candidate builds use read-only permissions. Separate jobs sign on protected
main and, for recovery only, dispatch the publisher after signing. The trusted
main promotion job publishes the verified commit-addressed image at GHCR
`latest`. Run one authorized exact-version publication sequence at a time.

Honor the user's existing authorization for the exact release:

- Readiness only or an earlier user-defined checkpoint: complete only the
  authorized implementation/readiness work. When approval is required before
  creating the release PR, stop and wait at that point.
- Preparation only: stop at an open, non-draft, reviewed, merge-ready PR.
- Merge only: complete the authorized merge and validation, then stop before
  tag push or Release publication.
- Complete release authorization: continue through merge, exact-commit
  validation, tag push, Release publication, independent verification, evidence,
  and closure of completed tracking. Do not add another normal approval step.

Passing checks or automated review does not grant authorization. History
rewrites, moving/deleting published tags, and replacing conflicting published
state require separate explicit authorization. Preserve repository visibility.

When user feedback establishes a reusable release convention, update the
relevant instruction in this skill during the same task. Keep authorization
for a particular merge or publication in that session's evidence.

### Docker Hub publishing

Before `publish` for any stable v1+ release **including v1.0.0**, an opted-in
prerelease or a direct mirror repair, arrange the owner-authorized
[manual publication window](../../../docs/releases/dockerhub.md#manual-publication-window).
Verify the `dockerhub` reviewer, protected main and disabled administrator
bypass before enabling the environment variable
`DOCKERHUB_ALLOW_MANUAL_RECOVERY=true`. The helper dispatches `dockerhub.yml`
directly. Its initial version write requires the same gate as recovery.

For new stable v1+ releases, `publish` verifies the release's exact GHCR index
and evidence, adds the numeric GHCR version tag and dispatches the `dockerhub`
preview and protected writer. The writer publishes the matching exact Hub tag
from that index. A v1+ prerelease can opt into its exact mirror with
`--dockerhub-mirror`. The primary receipt records the mirror as pending, and a
separate dispatch record identifies the Hub workflow. Independently verify the
primary receipt and review the preview before approving the deployment. Publish
Hub installation instructions after anonymous verification.

Use the same release helper to preview or recover an exact Hub version from its
original publication receipt.

```sh
python3 scripts/release.py dockerhub --version X.Y.Z --commit CAPTURED_MERGED_SHA \
  --receipt target/release-publication.json
```

Read-only previews work with the flag unset. For authorized recovery within the
window, add `--authorized`. The writer in the protected
`dockerhub` environment receives the dedicated Hub credential after reviewer
approval. Record its publication result independently from the primary receipt.
On success, failure or cancellation, remove the variable, drain or reject
pending manual writers under review and verify the previous protections.
Keep review until safe cutover. The main publication workflow owns both
`latest` aliases and supplies its verified digest to a separate Hub job that
needs no manual flag. See [the Docker Hub runbook](../../../docs/releases/dockerhub.md)
for owner setup, cutover, recovery and public acceptance.

Keep Docker Hub tags for runnable images. Mirror the signed evidence by digest
as an OCI referrer and verify its discovery and exact identity anonymously.
Keep the durable `sha256-<index hex>.evidence` tag on GHCR. For an older main
build use the updated verifier with `--main-by-digest` and the original inputs.
Retiring legacy Hub evidence tags requires explicit owner approval and the
[per-build checks](../../../docs/releases/dockerhub.md#retire-legacy-docker-hub-evidence-tags).

## Tools and initial inspection

Use Git, Python 3.11+ (standard library only), the repository's pinned Rust
with Cargo/rustfmt/Clippy, and authenticated GitHub CLI `gh`. Preparation needs
branch/PR/comment write and Actions read access. Publication needs Git tag push
and GitHub Contents write access, including visibility of draft releases. Packaged
publication also needs Actions read access and authenticated GHCR access for
this package. Use the container adapter’s registry credentials and its documented
client prerequisites. Recovery grants Actions write access only to the
separate dispatch job in each distribution workflow.
Tracking closure needs Issues/Projects write access. Node/npm are needed for
the existing benchmark, not the MCP version verifier. Never print credentials.

Read the release issue and comments and repository instructions. Preserve
unrelated work; use an isolated worktree when needed. Refresh live state:

```sh
git status --short --branch
git remote -v
git fetch --no-tags origin
git log -8 --oneline origin/main
git ls-remote --heads --tags origin
gh issue view RELEASE_ISSUE --repo enthouan/komodo-mcp --comments
gh issue list --repo enthouan/komodo-mcp --state all --limit 300 \
  --json number,title,state,milestone,projectItems,url
gh pr list --repo enthouan/komodo-mcp --state open --json number,title,url,headRefName,isDraft
gh api 'repos/enthouan/komodo-mcp/milestones?state=all' --paginate
gh run list --repo enthouan/komodo-mcp --branch main --limit 20 \
  --json name,headSha,status,conclusion,url
gh api repos/enthouan/komodo-mcp/releases --paginate
gh api repos/enthouan/komodo-mcp/branches/main
gh api repos/enthouan/komodo-mcp/branches/main/protection
gh api repos/enthouan/komodo-mcp/rulesets --paginate
```

Inspect Project membership **and field values** through GraphQL or `gh project`.
Check existing implementations, branches, PRs, tags, releases and drafts before
creating overlapping work. An explicit `Branch not protected` 404, combined
with the branch response and rulesets, differs from inaccessible repository or
authentication state. Never copy another repository's protections, labels,
publishing identities, or approval policy. Recheck rules before merge.

The reviewed main policy is documented in `docs/maintenance.md` and
`.github/main-protection.json`; verify hosted read-back rather than assuming the
file is active. It requires PRs, up-to-date branches, resolved conversations,
and GitHub Actions app `15368` checks named `check` and `benchmark-smoke`.
These are the jobs in **CI** and **Inventory benchmark**, whose workflow titles
remain the publisher's main-run identities. The policy includes administrators
and provides no bypass; never use `--admin` to land a release.
Zero required approving reviews supports the solo maintainer's own PRs;
requested code/security reviews still must complete and findings be resolved.
The branch rule applies to `main`; recheck tag rules before authorized tag
publication. Normal reviewed squash merges and the existing manual tag
publisher remain the release path.

For v0.1.0, #1–#5 must be complete. Release tracking issue #58 stays open until
publication is verified and is intentionally exempt from the prerequisite
issue-closure gate. Do not require zero open milestone issues before publishing.

## Version and reviewed notes

Select the version from shipped changes, previous verified releases and SemVer
impact. v0.1.0 is the first release even though Cargo already says `0.1.0`; do
not bump solely because metadata has that version.

Align only `[package].version` in `Cargo.toml` and the source-less root
`komodo-mcp` package in `Cargo.lock`. Preserve unrelated dependency resolutions.
Keep runtime derivation from `CARGO_PKG_VERSION` in `src/server.rs`. The MCP
protocol, `komodo_client`, and observed/fixture Core versions are independent.
Tag and Release title are `v` plus the exact application version. SemVer
prereleases (for example `0.2.0-rc.1`) use `--prerelease` and never become Latest;
build metadata alone does not imply prerelease.

Read the [shared release skill (v0.1.1)](https://github.com/enthouan/skills-mcp/blob/v0.1.1/release/SKILL.md) when preparing release notes or cutting a release.

For an explicitly authorized historical formatting update, use
[the historical note migration and verification procedure](../../../docs/releases/historical-notes.md).
Preserve the original annotated tag, source, publication dates, uploaded assets
and receipt. The reviewed display-note catalog binds only specific replacement
bodies to those identities; the receipt's `notes_sha256` continues to identify
the original tagged changelog. Use updated verification tooling before editing
historical display prose, then read back the original identities and dates.

For the first release, explicitly summarize shipped scope from history and
completed issues; do not invent a previous tag. Later releases use the previous
**verified published** release's annotated tag and target through the intended
candidate:

```sh
git log --oneline PREVIOUS_VERIFIED_TAG..CANDIDATE_SHA
git diff --stat PREVIOUS_VERIFIED_TAG..CANDIDATE_SHA
python3 scripts/release.py metadata --version X.Y.Z --notes-file target/release-notes.md
```

Review user-facing changes and PR links in the notes. Record distribution
evidence and validation limits in the supporting docs and tracker. Earlier
releases retain their original asset-free contract. The v0.8.0 series adds
four exercised native targets, checksums, license, notices, Corresponding
Source and the versioned GHCR image. The adapter from #41 must be present
before a packaged release can be published. For v1.0.0 and later the publisher appends
`### Installation` with the versioned GHCR command, platforms, installation, client
and source guides, followed by `### Verification` with the verified image digest,
source tag, commit and verification guide. Preserve the original release body
when verifying or recovering an archived receipt. The
SHA-256 of the reviewed changelog section and the resulting public body belong
in the verification record.

## Release PR and completed review

Create a dedicated release preparation commit using the changelog cut, even
when Cargo already has the target version or a general tooling PR added the
notes earlier. Reuse an existing correct release-cut commit; do not manufacture
an empty duplicate.

Use `antoine/release-vX.Y.Z` from fresh `origin/main`, keeping related release
work in one PR. The release preparation commit, PR title, and final squash
commit subject are exactly the release name `vX.Y.Z`. This repository convention
takes precedence over ordinary imperative commit subjects for release cuts.
Inspect the full diff, stage only release work, and omit agent attribution.
Describe version alignment, the changelog cut, notes, artifact scope, validation,
and remaining authorization. Include release tooling or skill changes when they
are part of the diff. Use `Tracks #58` (or the applicable tracking issue), never
a closing reference before verified publication.

Run the complete local gate on the exact clean candidate commit:

```sh
release_sha="$(git rev-parse HEAD)"
python3 scripts/release.py validate --version X.Y.Z --commit "$release_sha" \
  --evidence target/release-validation.json
```

This runs:

```sh
cargo fmt --all -- --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked --all-targets
cargo build --locked --release --bin komodo-mcp
cargo build --locked --examples
cargo run --locked --example stacks_on_server -- ./target/release/komodo-mcp
python3 -m unittest discover -s scripts -v
cargo run --locked --example release_version -- ./target/release/komodo-mcp X.Y.Z
```

The final command launches the selected executable with the official rmcp
client and synthetic mock Core, initializes MCP, checks `serverInfo.version`
against the requested version and the computed inventory oracle (`alpha-web`,
`gamma-jobs`, `zeta-metrics`; three pages/six visible stacks), and checks clean
child/mock shutdown. It reuses bounded exchanges, concurrent stderr draining
and failure cleanup. No production `--version` flag is assumed. Evidence records
the commit, notes hash, executable SHA-256, observed version, command results
and timestamp. The helper adds `--message-format=json` to the release build to
require Cargo's actual executable output to match the path it probes; a stale
executable in another target directory cannot pass. Use default layout; remove inherited
`CARGO_TARGET_DIR`/build-target overrides or use a clean build environment.

Run `python3 -m unittest discover -s benchmarks -v` as appropriate and require
**CI** and **Inventory benchmark** on the final head. Do not regenerate baselines
unless relevant code or measured claims change. Recovery tests use temporary
Git repositories and API stubs, never disposable public releases or real tags.

Push and open/update the non-draft PR. Request Codex through the repository's
supported mechanism (currently a PR comment containing `@codex review`). Wait
for all requested, queued and running reviews, not just an eyes reaction. Inspect
submitted reviews, top-level feedback and inline threads. Fix actionable findings,
rerun affected checks, push, resolve addressed threads with evidence, and obtain
follow-up review after substantive changes. Recheck exact head/base, CI and
review state after every new head. A pending review or actionable finding blocks
merge readiness. If authorization is missing, present the concrete reviewed PR
and request only the missing authorization as the final step.

## Authorized merge and exact-commit validation

Immediately before merge, recheck rules, head/base, mergeability, approvals,
checks and threads. Merge through GitHub with an inspected head SHA guard,
respecting any required approvals/queue; never bypass rules. For permitted squash:

```sh
gh pr merge PR_NUMBER --repo enthouan/komodo-mcp --squash \
  --match-head-commit REVIEWED_HEAD_SHA --subject vX.Y.Z
gh pr view PR_NUMBER --repo enthouan/komodo-mcp --json state,mergedAt,mergeCommit,url
git fetch --no-tags origin main
```

Capture the **actual merged SHA** from the PR read-back, require ancestry in
fetched main, and confirm its commit subject is exactly `vX.Y.Z`. Do not assume
a squash/rebase preserves the PR head. Use a clean
checkout/worktree detached at that exact SHA, check metadata and notes, and
rerun `validate` above. Wait for **CI** and **Inventory benchmark** main-push
runs at that exact commit, plus any other applicable required checks/statuses.
Record run URLs/results. Preserve the captured SHA if main advances; do not
silently substitute the newer tip.

## Authoritative publication and read-back

After authorization for the exact version, work from its validated checkout.
For v0.8.0 and later, select green runs of `native-distribution.yml` and
`container-distribution.yml` on the exact captured main commit. Exclude
`Recover main image <SHA>` container runs because they omit the versioned
candidate. Before a mirrored release, confirm the [Docker Hub publishing](#docker-hub-publishing)
window is active. Record both
numeric run IDs and attempts. Use the same output file for every publication
or recovery of that candidate. Preserve the file and its SHA-256 in the
release record. It records the original candidates before publication as
well as each subsequently observed remote identity.

For packaged releases, supply the GitHub login in `GHCR_USERNAME` and its
token in `GHCR_TOKEN` together through the release process environment.
When both variables are unset, the helper uses the login and token from
`gh` for `github.com`. The account needs access to
`ghcr.io/enthouan/komodo-mcp`. For a classic personal access token,
`read:packages` permits authenticated inspection and `write:packages`
permits publication and read-back. The final visibility check uses an
anonymous registry token. [GitHub Container Registry authentication](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry#authenticating-with-a-personal-access-token-classic).

```sh
python3 scripts/release.py publish --version X.Y.Z --commit CAPTURED_MERGED_SHA \
  --evidence target/release-validation.json --authorized \
  --native-run NATIVE_RUN_ID --oci-run OCI_RUN_ID \
  --output target/release-publication.json
python3 scripts/release.py verify --version X.Y.Z --commit CAPTURED_MERGED_SHA \
  --receipt target/release-publication.json --output target/release-verification.json
```

The helper checks the workflow path, repository, main branch, revision and
successful run, downloads each exact immutable Actions artifact by ID,
compares the artifact archive digest, then binds the embedded run attempt
and version to the verified files. The OCI receipt must identify the same
native workflow run, attempt, artifact ID and outer digest selected for
publication, plus the tested Linux executable hashes. An earlier rehearsal at the previous
application version cannot supply release artifacts. The archived receipt
allows read-only verification after Actions retention ends.

Before the first remote write, the helper checks the GitHub tag, drafts, uploaded
assets and authenticated registry state. For v1.0.0 and later, create or resume
the draft with zero uploaded assets. After publishing it, anonymously read both
GitHub-generated source downloads and check their embedded Git revision before
promoting the image. Confirm the documented source build from a clean candidate
snapshot. The tagged build guide explains how to fetch locked dependencies and
pinned runtime and CA sources. The image contains the actual license and notices.

The v0.8 and v0.9 releases retain their four native archives, source bundle,
checksums, license and notices. Their publisher uploads only missing files with
their original bytes and verifies the original asset IDs, URLs and hashes.

Require both trusted main signing jobs and both Linux architectures' runtime
results on the exact commit. Each must initialize, discover the expected tools
and read one page of Stacks against disposable Core through Docker stdio and
authenticated Compose HTTP. Check stdin EOF, successful container removal,
Compose health, and rejection of missing and incorrect bearers. Promote the
tested index by digest. Read back the index and the two platform digests anonymously.

The receipt binds the tagged source links, mirror selection, signed internal build
input hash, actual runtime version, image index, platform digests and workflow
runs to the release commit. New v6 stable receipts also record the verified numeric
GHCR alias. The public OCI
artifact at `ghcr.io/enthouan/komodo-mcp:sha256-<index hex>.evidence` carries
both CycloneDX SBOMs and both signed provenance bundles. Verify its subject,
manifest and layer digests, then authenticate each signed scope against its
expected GitHub-hosted main workflow, revision, run and subjects. Read back
the release with the original receipt and public registry data after Actions
retention expires. Record the immutable evidence manifest digest alongside
the image digest. [Independent verification](../../../docs/stable-verification.md)

For a pre-cut handoff, use the observed package version and exact successful
main runs. This read-only command verifies the candidates without tagging or
publishing a release.

```sh
python3 scripts/release.py candidate --version OBSERVED_VERSION --commit MAIN_SHA \
  --native-run SOURCE_RUN_ID --oci-run OCI_RUN_ID --output target/candidate.json
```

Give #155 and #153 the commit, four runtime outcomes, source hash, index and
platform digests, observed version, run links and verification command. Rebuild
and validate the final versioned release commit under #51.

For a historic asset-free release, use the original commands:

```sh
python3 scripts/release.py publish --version X.Y.Z --commit CAPTURED_MERGED_SHA \
  --evidence target/release-validation.json --authorized \
  --output target/release-publication.json
python3 scripts/release.py verify --version X.Y.Z --commit CAPTURED_MERGED_SHA \
  --output target/release-verification.json
```

`--authorized` asserts existing user authorization; it does not acquire approval.
The helper checks clean exact source, evidence/executable hash, origin identity,
green main workflows and main ancestry, and inspects remote tags and all
releases (including drafts) before writes. For an asset-free release, its conditional publication commands are:

```sh
git tag --no-sign -a vX.Y.Z CAPTURED_MERGED_SHA -m vX.Y.Z
git push --no-follow-tags origin refs/tags/vX.Y.Z:refs/tags/vX.Y.Z
gh release create vX.Y.Z --repo enthouan/komodo-mcp --verify-tag \
  --title vX.Y.Z --notes-file REVIEWED_NOTES_FILE --latest=true
```

`--no-follow-tags` prevents a maintainer's `push.followTags=true` configuration
from publishing unrelated local annotated tags. Prereleases add
`--prerelease --latest=false`. Older stable recovery selects
`--latest=false` when a newer stable release exists and verifies the previous
Latest designation was preserved. A matching published release is never edited
just to alter Latest. Every completed-state recovery and read-only verification
also checks Latest: the newest stable release must be Latest, an older release
must leave Latest with a newer stable release, and a prerelease cannot be Latest.
A mismatch is reported without editing published state. A matching draft uses `gh release edit vX.Y.Z --draft=false
--latest=...` after identity, notes and classification checks. No Actions
publisher is involved; this process does not rely on tag-trigger behavior or
`GITHUB_TOKEN` event chaining.

The helper independently reads `ls-remote` tag/peeled refs, fetches the tag
object without replacing local tags, requires type `tag`, annotation exactly
`vX.Y.Z`, a direct target equal to the captured commit, and accepted main ancestry.
It reads the Release's exact tag/title, notes, published/non-draft state,
stable/prerelease classification and publication timestamp. `target_commitish`
alone is never identity evidence. Unexpected assets require scope review.

### Authorized editorial note updates

An explicit request to revise published release notes authorizes a body-only
edit, without republishing. Save the original and approved replacement notes
and their hashes in an edit record. Update only the existing Release body, then
independently read it back and verify unchanged Release identity, tag objects,
publication state, assets and Latest designation.

The normal verifier compares notes with the original tagged changelog and will
report a notes mismatch after such an edit. Verify the approved replacement
against the edit record and current changelog instead; keep the original tag
and publication evidence, and never relax the publisher's conflict checks.

## Recovery and completion

Inspect remote state before retrying. Successful empty remote/list responses
confirm absence; authentication, authorization, rate-limit, server and transport
failures do not. The helper makes at most four read-back attempts after uncertain
writes and never blindly retries a write. Identity conflicts stop immediately.

| Observed state | Normal authorized action |
| --- | --- |
| No tag or Release | Validate, create annotated tag, push only it, verify, publish Release, read back. |
| Matching local annotated tag, unpushed | Verify and reuse its annotation, target and object; push without recreation. |
| Matching remote annotated tag, no Release | Verify/reuse its original object; publish only the missing Release. |
| Matching draft Release and remote tag | Verify identity/notes/classification; publish that draft. |
| Matching published Release and tag | Verify completed state; no publication writes. Finish evidence/tracking only. |
| Lightweight/wrong-target/wrong-annotation tag, conflicting local/remote objects or Release, or Release without expected tag | Report observed/expected identities and stop before changing anything. |

Retain the original publication receipt through each retry and reuse its tag
object, Release ID, candidate runs and mirror selection. For v1+, an unexpected
uploaded asset or a mismatched source snapshot blocks promotion. Recover the
v0.8/v0.9 asset set by its original IDs. A partial draft or mutable published
release may receive missing original files when the recorded identities agree.
An immutable incomplete release, a conflicting digest or an incomplete upload
requires inspection. The helper
reads back each uncertain write and stops after bounded attempts. Never
clobber an asset or repoint a registry tag. The OCI tag write assumes a
single authorized publisher. Registry protocols do not provide a general
cross-publisher compare-and-swap for tags.

Recover the **original** commit from durable validation or the verified tag even
when main advanced. Validate that checkout again if evidence/executable is
missing, then rerun the same `publish` command. Later reviewed tooling can repair
operations while still reading metadata/notes from the original commit. Never
invent a version to bypass a conflict, force-push, recreate tags or replace
Releases. Inconclusive verification leaves tracking open with a precise next step.

After publication, run `verify` again and confirm unchanged tag object/Release
identity. Record durably in the tracking issue/release record: Release and PR
URLs, tag, annotated object SHA/annotation, exact commit, observed MCP version,
executable hash, validation commands/results, main workflow URLs, notes hash,
rerun result, fixture limits and any recovery. Copy/attach JSON evidence there;
do not change the release commit to insert its own SHA.

For v0.8.0, also record the candidate workflow and artifact IDs, attempts,
archive and extracted binary hashes, release asset IDs and public source URL,
GHCR index and child digests, and independent anonymous access. Complete
#42’s clean rebuild from the downloaded public source and #41’s anonymous
platform pulls before closing those issues. #45 exercises both installation
paths from the live site before the beta announcement.

Only after all acceptance criteria pass, add evidence to #58, update the eventual
PR body with the exact line `Fixes #58`, and explicitly close #58. Recheck every
milestone issue; close milestone 1 only when all remaining work is complete.
Update applicable Project status to Done when accessible. Never close unrelated
work to clear a milestone. For later releases substitute their tracking issue
and milestone; a patch release need not close a milestone. Report verified
remote state, not just command success.

## Official command references

[Git annotated tags](https://git-scm.com/docs/git-tag),
[explicit tag push](https://git-scm.com/docs/git-push),
[GitHub tag objects](https://docs.github.com/en/rest/git/tags),
[GitHub refs](https://docs.github.com/en/rest/git/refs),
[Release creation flags](https://cli.github.com/manual/gh_release_create),
[draft publication flags](https://cli.github.com/manual/gh_release_edit), and
[Release API/Latest behavior](https://docs.github.com/en/rest/releases/releases).
