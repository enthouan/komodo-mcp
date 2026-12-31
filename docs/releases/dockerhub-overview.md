# ![Komodo MCP](https://komodo-mcp.com/komodo-mcp-wordmark.svg)

Connect your MCP client to Komodo Core with a scoped service account. Local clients launch the image over Docker stdio. For a persistent endpoint, run the same image through Compose with authenticated Streamable HTTP. Both paths support Linux amd64 and arm64. [Get started](https://komodo-mcp.com/getting-started/)

## Pull v1.0.0

```sh
docker pull docker.io/enthouan/komodo-mcp:1.0.0
docker pull docker.io/enthouan/komodo-mcp@sha256:edd59265ec79239312186d87da2e50c5e5795278c140b6ee4426a56f04864010
```

The version tag is immutable and uses the same digest as GHCR's numeric version tag. `latest` tracks the successfully published build of protected `main`. Use the verified stable digest pin in your MCP client entry or set it as `KOMODO_MCP_IMAGE` in Compose.

## Verify the image and source

GHCR is the default registry in the installation guide. Docker Hub serves the same index, platform manifests, configurations and layers. The release's signed source and image inventories are attached to the image index as an OCI referrer. The public verifier finds them by image digest, checks both workflow signatures and binds the build inputs and image to the release commit. [Verify a stable release](https://github.com/enthouan/komodo-mcp/blob/v1.0.0/docs/stable-verification.md)

Komodo MCP is licensed under GPL-3.0-or-later. The image includes `LICENSE` and `THIRD-PARTY-NOTICES` in `/usr/share/doc/komodo-mcp/`. GitHub supplies the release's source ZIP and tarball. The tagged build instructions describe compiling with pinned online dependencies and recreating the image's runtime sources and notices. [License](https://github.com/enthouan/komodo-mcp/blob/v1.0.0/LICENSE) · [Tagged source](https://github.com/enthouan/komodo-mcp/tree/v1.0.0) · [Build from tagged source](https://github.com/enthouan/komodo-mcp/blob/v1.0.0/docs/distribution.md#build-from-tagged-source) · [Release notes and digest](https://github.com/enthouan/komodo-mcp/releases/tag/v1.0.0)
