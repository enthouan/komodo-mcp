# Corresponding Source and historical native packages

A v1 release contains one uploaded archive, `komodo-mcp-v<VERSION>-source.tar.gz`. Use its [signed verification record](stable-verification.md) to match the source hash and image pin before rebuilding. Docker stdio and Compose run the same Linux image.

For a new installation, follow the [Docker stdio and Compose guide](https://komodo-mcp.com/getting-started/).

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

The source includes the exact Git tree, `Cargo.lock`, every locked registry dependency, applicable patches, build and install instructions, and the pinned sources of bundled runtime components. OpenSSL, AWS-LC and other native crate sources ship inside `vendor/`. `third-party-sources/` contains toolchain runtime sources, patches, the matching CA materials and supplemental crate license records. `DISTRIBUTION-INFO.json` identifies the source revision. The archive-root `.cargo/config.toml` directs Cargo to the included dependencies.

Install Python 3.11+, the Rust version in `rust-toolchain.toml` (currently 1.99.1), and the matching Rust target before going offline. Building requires a C/C++ toolchain, Perl 5, CMake and Make. Linux additionally needs native `musl-gcc`, `readelf` and the native development tools (on Ubuntu 24.04, `build-essential musl-tools binutils cmake ninja-build perl`). On macOS, install Xcode Command Line Tools and CMake. Allow the compiler to execute programs and the smoke test to bind loopback on the build host.

For a v1 release, authenticate the source archive using [the release verification procedure](stable-verification.md). For an archived v0.8 or v0.9 release, check the source archive against the matching entry in its `SHA256SUMS`. Set `version` and `target` for your build, then extract into an empty directory and follow the instructions from the archive.

```sh
rustup target add --toolchain 1.99.1 "$target"
tar -xzf "komodo-mcp-v$version-source.tar.gz"
cd "komodo-mcp-v$version-source"
python3 scripts/distribution_build.py --target "$target" --output ../rebuilt
```

The build script checks the native OS and CPU, compiles with Cargo's frozen offline mode and a new, empty Cargo home, and statically builds the vendored OpenSSL version. On Linux it checks the ELF machine, absence of an interpreter and absence of dynamic library requirements. On macOS it inspects Mach-O load commands for the deployment target and permits only system libraries and frameworks. It packages the executable, extracts it again, and launches it over MCP with a disposable loopback Core fixture. The check verifies the reported MCP version, reads fixture inventory, and closes both processes. The rebuilt archive and its native execution receipt appear in `../rebuilt`. Different compiler tools or SDK revisions can produce different binary hashes.

## Candidate and release identities

The current **Native distribution** workflow produces the versioned Corresponding Source and two internal Linux inputs from the exact pull-request head or main commit. The single uploaded v1 release asset is `komodo-mcp-v<VERSION>-source.tar.gz`. Its contents include the license, notices, offline build instructions and vendored dependencies. GitHub also lists its automatic archive links for the tag.

The amd64 and arm64 jobs each rebuild the same archive in a network namespace with only loopback available and an empty Cargo cache. They launch the resulting executable, read fixture inventory and check clean shutdown. The container build consumes both Linux executables from the verified same-commit workflow run.

The Actions artifact `komodo-mcp-distribution-<full-commit>` includes the source archive and internal image inputs. Its manifest records the repository, commit, version, workflow run and attempt, filenames, sizes and hashes. The container receipt identifies that immutable input artifact and records the tested image digest and both platform results. Both workflows can produce pre-cut candidates at the previous Cargo version. Use the exact commit and run IDs for a handoff.

For releases starting at v1.0.0, follow [Verify a stable release](stable-verification.md) to authenticate an archive, its SBOM and the exact source revision.
