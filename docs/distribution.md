# Corresponding Source and historical native packages

A v1 release has zero uploaded GitHub assets. GitHub provides `Source code (zip)` and `Source code (tar.gz)` for the exact tag. Docker stdio and Compose run the same Linux image; its labels, notices and release notes identify the matching source tag and commit. Use the [signed verification record](stable-verification.md) to check the image and build inputs.

For a new installation, follow the [Docker stdio and Compose guide](https://komodo-mcp.com/getting-started/).

## Build from a main revision

Get the full commit SHA from the image's `org.opencontainers.image.revision` label or its signed verification record. Download the source ZIP or tarball from that commit's GitHub tree. You can also fetch the exact commit with Git.

```sh
git init verified-source
git -C verified-source fetch --depth 1 https://github.com/enthouan/komodo-mcp.git "$revision"
git -C verified-source checkout --detach FETCH_HEAD
test "$(git -C verified-source rev-parse HEAD)" = "$revision"
```

Use the Rust toolchain, build commands and fixture below from that source root. To regenerate the pinned inputs and notices from the checkout, run `python3 scripts/distribution_prepare.py source --revision "$revision" --output ../komodo-source-inputs`.

## Build from tagged source

Download either automatic source archive from the release and extract it into an empty directory, or clone its exact tag. Install the Rust toolchain selected by `rust-toolchain.toml` and the native build tools for your host. From the source root, run:

```sh
cargo build --locked --release --bin komodo-mcp
cargo run --locked --example stacks_on_server -- ./target/release/komodo-mcp
```

The first build fetches the pinned dependencies over the network. The fixture starts the compiled executable over stdio, checks the MCP protocol and reads synthetic inventory. Configure the resulting executable using [Build and launch](reference/building.md#build-and-launch). No Git metadata is needed when building an extracted source archive.

### Recreate the image's source inputs and notices

The exact tag includes the lockfile, patches, runtime and CA source pins, and the scripts used to prepare the image's build inputs. To retrieve those dependencies and generate `THIRD-PARTY-NOTICES`, clone that tag and run the preparation script with Python 3.11+, Git and the pinned Rust toolchain available. Set `version` to the selected release and use a new output directory.

```sh
git clone --branch "v$version" --depth 1 https://github.com/enthouan/komodo-mcp.git verified-source
cd verified-source
python3 scripts/distribution_prepare.py source \
  --revision "$(git rev-parse HEAD)" --output ../komodo-source-inputs
```

The generated input archive includes the locked crate sources, native runtime and CA sources, notices and distribution build instructions. The image also contains its matching notices under `/usr/share/doc/komodo-mcp/`. These generated inputs are used internally by the image workflows; users download the ordinary tagged source from the GitHub Release.

## Historical native packages

Each archived v0.8/v0.9 distribution contains one archive per exercised native target, a matching source archive, `SHA256SUMS`, `LICENSE` and `THIRD-PARTY-NOTICES`. The native filename is `komodo-mcp-v<VERSION>-<TARGET>.tar.gz`. The source filename is `komodo-mcp-v<VERSION>-source.tar.gz`. Each archive extracts into a directory with the same name as the archive minus `.tar.gz`.

| OS | Processor | Rust target | System requirements |
| --- | --- | --- | --- |
| Linux | x86-64 | `x86_64-unknown-linux-musl` | A 64-bit Linux kernel. The binary is statically linked. |
| Linux | ARM64 | `aarch64-unknown-linux-musl` | A 64-bit Linux kernel. The binary is statically linked. |
| macOS | Intel | `x86_64-apple-darwin` | macOS 15 or later. |
| macOS | Apple silicon | `aarch64-apple-darwin` | macOS 15 or later. |

On Linux, HTTPS connections to Core use the machine's trust configuration. Supply a trusted CA bundle with `SSL_CERT_FILE` when your Core uses a private CA. macOS uses its platform trust configuration.

## Verify and install

For a GitHub Release that lists binary assets, obtain the executable archive and `SHA256SUMS` from that release. For a candidate, take both files from the same Native distribution workflow artifact. Earlier source-only releases provide the tagged project source. Use a separate, empty directory for these downloads. Replace the example version and target with the release version and the exact target for your machine.

```sh
version=0.9.0
target=x86_64-unknown-linux-musl
archive="komodo-mcp-v$version-$target.tar.gz"
(
  set -eu
  awk -v f="$archive" '$2 == f {print; n++} END {if (n != 1) exit 1}' SHA256SUMS > "$archive.sha256"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum -c "$archive.sha256"
  else
    shasum -a 256 -c "$archive.sha256"
  fi
  tar -xzf "$archive"
)
```

Configure the MCP client to launch the extracted `komodo-mcp` executable by absolute path. Its private environment needs `KOMODO_ADDRESS`, `KOMODO_API_KEY` and `KOMODO_API_SECRET`. Receiving an MCP `initialize` response reports the binary's version in `serverInfo.version`.

## Rebuild from the source archive

This section applies to the uploaded source bundles in historical v0.8/v0.9 releases.

The source includes the exact Git tree, `Cargo.lock`, every locked registry dependency, applicable patches, build and install instructions, and the pinned sources of bundled runtime components. OpenSSL, AWS-LC and other native crate sources ship inside `vendor/`. `third-party-sources/` contains toolchain runtime sources, patches, the matching CA materials and supplemental crate license records. `DISTRIBUTION-INFO.json` identifies the source revision. The archive-root `.cargo/config.toml` directs Cargo to the included dependencies.

Install Python 3.11+, the Rust version in `rust-toolchain.toml` (currently 1.99.1), and the matching Rust target before going offline. Building requires a C/C++ toolchain, Perl 5, CMake and Make. Linux additionally needs native `musl-gcc`, `readelf` and the native development tools (on Ubuntu 24.04, `build-essential musl-tools binutils cmake ninja-build perl`). On macOS, install Xcode Command Line Tools and CMake. Allow the compiler to execute programs and the smoke test to bind loopback on the build host.

Check the source archive against the matching entry in its release's `SHA256SUMS`. Set `version` and `target` for your build, then extract into an empty directory and follow the instructions from the archive.

```sh
rustup target add --toolchain 1.99.1 "$target"
tar -xzf "komodo-mcp-v$version-source.tar.gz"
cd "komodo-mcp-v$version-source"
python3 scripts/distribution_build.py --target "$target" --output ../rebuilt
```

The build script checks the native OS and CPU, compiles with Cargo's frozen offline mode and a new, empty Cargo home, and statically builds the vendored OpenSSL version. On Linux it checks the ELF machine, absence of an interpreter and absence of dynamic library requirements. On macOS it inspects Mach-O load commands for the deployment target and permits only system libraries and frameworks. It packages the executable, extracts it again, and launches it over MCP with a disposable loopback Core fixture. The check verifies the reported MCP version, reads fixture inventory, and closes both processes. The rebuilt archive and its native execution receipt appear in `../rebuilt`. Different compiler tools or SDK revisions can produce different binary hashes.

## Candidate and release identities

The current **Native distribution** workflow produces a vendored source input and two internal Linux inputs from the exact pull-request head or main commit. Its source input includes the license, notices, build instructions and vendored dependencies. These Actions artifacts are separate from the GitHub Release's two automatic source downloads.

The amd64 and arm64 jobs each rebuild the same archive in a network namespace with only loopback available and an empty Cargo cache. They launch the resulting executable, read fixture inventory and check clean shutdown. The container build consumes both Linux executables from the verified same-commit workflow run.

The Actions artifact `komodo-mcp-distribution-<full-commit>` includes the source archive and internal image inputs. Its manifest records the repository, commit, version, workflow run and attempt, filenames, sizes and hashes. The container receipt identifies that immutable input artifact and records the tested image digest and both platform results. Both workflows can produce pre-cut candidates at the previous Cargo version. Use the exact commit and run IDs for a handoff.

Container distribution also builds a separate candidate on protected `main`. The index, platform labels and bundled `SOURCE.txt` identify the exact Git revision and its build instructions before the image is exercised and signed. The run publishes this candidate to Actions as `komodo-mcp-oci-main-<commit>-<attempt>`. The versioned candidate and its source tag links continue to supply the manual release publisher. [Main image promotion and verification](releases/dockerhub.md)

For releases starting at v1.0.0, follow [Verify a stable release](stable-verification.md) to authenticate the image, its build-input inventories and the exact source revision. The publisher also checks both automatic GitHub downloads against that revision and requires zero uploaded assets.
