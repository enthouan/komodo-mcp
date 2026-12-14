# Komodo MCP

Komodo MCP is a self-hosted Model Context Protocol server that connects your MCP client to a Komodo Core instance you can access. Ask “Which of my Stacks failed, and what did its last update report?” The server uses your scoped Core account to list Stacks and inspect the selected Stack’s status, updates and logs. It starts read-only.

**[Get started with Docker stdio or Docker Compose](https://komodo-mcp.com/getting-started/)**. Both paths use the same digest-pinned image and end with a read-only `list_stacks` call. With stdio, your MCP client starts the container. With Compose, it connects to a persistent HTTP endpoint using a separate bearer token.

## Operator guides

- [Tool catalog](https://komodo-mcp.com/reference/tools/) for tool inputs, outputs, permissions and effects.
- [First read and Stack diagnosis](docs/operator-quickstart.md) for an example using your own Stack IDs.
- [Stable support policy](docs/stable-support.md) for supported Core versions, platforms and transports. Check the [client requirements](https://komodo-mcp.com/getting-started/compatibility/#mcp-clients) before setup.
- [Change or restore an image pin](docs/upgrade-v1.md) for stdio and Compose.
- [Move a v0.8.0 or v0.9.0 native client to Docker stdio](docs/migrate-native.md) and restore the saved executable if needed.
- [Troubleshooting](https://komodo-mcp.com/guides/troubleshooting/) for connection, authentication and permission errors.
- [Security and data flow](https://komodo-mcp.com/guides/security/), [support](https://komodo-mcp.com/reference/reporting-issues/) and [private vulnerability reports](SECURITY.md).

## Development

See the [source build and fixture demo](docs/reference/building.md), [runtime configuration](docs/reference/runtime.md), [tool and error reference](docs/reference/tools.md), [benchmark results](benchmarks/results/README.md), [development checks](docs/reference/development.md) and [repository maintenance](docs/maintenance.md).

## License

Komodo MCP is licensed under [GPL-3.0-or-later](LICENSE). The image includes the license and third-party notices. Find the pinned image and matching source in the [installation guide](https://komodo-mcp.com/getting-started/), and the pinned dependency, runtime source and notice preparation steps in [Build from tagged source](docs/distribution.md#build-from-tagged-source).

The [Starlight patch notice](patches/starlight-LICENSE.txt) covers the website search component patch. The generated client icons carry their Font Awesome Free attribution in `client-icons.css`.
