# Verify reformatted historical release notes

The historical GitHub Release bodies use the shared release layout. Their
annotated tags, source commits, original publication dates, uploaded files and
original publication receipts keep their original identities. The tagged
`CHANGELOG.md` remains the source of the original `notes_sha256` in a receipt.

Use the updated tooling from [PR #171](https://github.com/enthouan/komodo-mcp/pull/171)
to verify these releases. Until that PR merges, default `main` and the verifier
inside each historical source tag still expect the old body and reject the
reformatted display. This does not indicate changed source or image bytes.

## Obtain the updated verifier

Review the PR and fetch its current head into a new checkout. These commands
read repository data and do not publish anything.

```sh
git clone https://github.com/enthouan/komodo-mcp.git komodo-release-verifier
cd komodo-release-verifier
git fetch origin refs/pull/171/head
git switch --detach FETCH_HEAD
git fetch --tags origin
```

After PR #171 merges, a current `main` checkout includes the same compatibility
records. Run verification from the newer tooling checkout and pass the original
release commit explicitly. Read-only verification does not require the checkout
itself to be at that old commit.

## Check the notes and annotated tag

For example, verify v0.9.0 without making a claim about its uploaded artifacts.
Python 3.11+, Git and GitHub CLI are required.

```sh
python3 scripts/release.py verify-notes --version 0.9.0 \
  --commit ebf42362d508767b6c3fcf1740172cf82194f257 \
  --output target/v0.9.0-notes-verification.json
```

The command reads the original manifest and changelog from the selected commit,
checks the exact annotated tag against GitHub and confirms the published body.
Its JSON reports `artifacts_verified: false`. `notes_sha256` is the original
tagged changelog hash; `display_notes_sha256` describes the current GitHub body.
Choose the commit recorded for the version in the
[historical note catalog](historical-notes/index.json).

## Verify the original artifact receipt

For v0.8.0 and v0.9.0, use the original publication receipt with the updated
tooling for the full asset and image checks.

```sh
python3 scripts/release.py verify --version 0.9.0 \
  --commit ebf42362d508767b6c3fcf1740172cf82194f257 \
  --receipt /absolute/path/to/original-v0.9.0-publication.json \
  --output target/v0.9.0-verification.json
```

Do not edit or regenerate the original receipt to match display text. Its note
hash, asset IDs and hashes, source identity and image evidence remain unchanged.
The original source-only releases use the same `verify` command without
`--receipt`. A notes-only check does not replace full artifact verification when
the original receipt is unavailable.

## How approved display changes are recognized

The catalog binds each display edit to a specific release ID, tag, source commit,
original changelog hash, creation timestamp and publication timestamp. It names
only the recorded pre-migration body and the reviewed formatted body. Both body
files must match their recorded hashes. Seven early releases already had shorter
public notes than their tagged changelogs; those observed bodies are recorded
explicitly as well.

The original tagged body remains valid. Other body edits, changed release
identities and edited approval files fail verification. Source, asset, registry
and receipt checks retain their existing behavior. Adding another approved
display requires a reviewed catalog change; there is no command-line override
that accepts arbitrary release prose.

The historical migration updates only the existing release body. Read back its
original release ID, dates, tag object, source commit, asset IDs and metadata,
prerelease/draft state and Latest selection after editing. GitHub's last-edited
timestamp can advance when prose changes. Never recreate a release or move its
tag to change formatting.
