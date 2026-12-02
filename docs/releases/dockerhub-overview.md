# Komodo MCP

Connect your MCP client to Komodo Core with a scoped service account. Local clients launch the image over Docker stdio. For a persistent endpoint, run the same image through Compose with authenticated Streamable HTTP. Both paths support Linux amd64 and arm64. [Get started](https://komodo-mcp.com/getting-started/)

## Pull v1.0.0

```sh
docker pull docker.io/enthouan/komodo-mcp:1.0.0
docker pull docker.io/enthouan/komodo-mcp@VERIFIED_INDEX_DIGEST
```

The version tag is immutable. `latest` tracks the newest eligible stable release. Use the verified digest pin in your MCP client entry or set it as `KOMODO_MCP_IMAGE` in Compose.

## Verify the image and source

GHCR and Docker Hub serve the same index, platform manifests, configurations and layers. The release's signed source and image inventories are available under `docker.io/enthouan/komodo-mcp:sha256-<index hex>.evidence`. The public verifier checks both workflow signatures and binds the downloaded archive and image to the release commit. [Verify a stable release](https://github.com/enthouan/komodo-mcp/blob/v1.0.0/docs/stable-verification.md)

Komodo MCP is licensed under GPL-3.0-or-later. The image includes `LICENSE` and `THIRD-PARTY-NOTICES` in `/usr/share/doc/komodo-mcp/`. Both files are also in the vendored source archive, with the offline build instructions. [License](https://github.com/enthouan/komodo-mcp/blob/v1.0.0/LICENSE) · [Corresponding Source](https://github.com/enthouan/komodo-mcp/releases/download/v1.0.0/komodo-mcp-v1.0.0-source.tar.gz) · [Release notes and digest](https://github.com/enthouan/komodo-mcp/releases/tag/v1.0.0)
