# Stable support policy

Choose the row that matches the machine running Komodo MCP, its connection to the MCP client, and the versions of Core and Periphery you run. The supported upstream target is **Core 2.3.2 with Periphery 2.3.2**. A different Core version may answer the startup probe. That probe checks connectivity and reports the version. Individual tools can still fail against a different API.

## Platforms, transports and clients

Use the pinned Linux image for both Docker stdio and authenticated Streamable HTTP. It contains `linux/amd64` and `linux/arm64` variants. A desktop client needs access to a Docker engine running Linux containers.

| Package and transport | Evidence |
| --- | --- |
| Docker stdio | On native Linux amd64 and arm64, the client initialized, discovered the three selected tools and read a Stack visible to its scoped Core 2.3.2 account. Closing stdin ended the session and removed the container. [Image runtime checks](https://github.com/enthouan/komodo-mcp/actions/runs/46813861269/attempts/1) |
| Compose over authenticated Streamable HTTP | The same image passed the Compose health check, rejected missing and incorrect bearers, and returned the expected Stack over authenticated HTTP on both native architectures. The separate Core and Periphery study covers permissions, preview/apply and interrupted deployment recovery. [Runtime checks](https://github.com/enthouan/komodo-mcp/actions/runs/46813861269/attempts/1) · [Workflow study](v0-9-0-compatibility.md) |
| Named desktop and CLI clients | The Docker stdio configuration format is reviewed for Codex, Claude Code, Claude Desktop, VS Code and OpenCode. See the [client evidence table](https://komodo-mcp.com/getting-started/compatibility/) for each client's connection and first-read coverage. |

The [v0.9 compatibility study](v0-9-0-compatibility.md) records additional tests of the directly launched Linux and macOS executables. Keep those results associated with the named executable, transport and client. [Published v0.9.0 package evidence](https://github.com/enthouan/komodo-mcp/issues/145#issuecomment-7176096008)

## What clients can rely on

The v1 compatibility guarantee covers existing tool names, accepted inputs, documented result fields and their meanings, capability requirements, and the common application behavior on stdio and authenticated HTTP. Compatible 1.x additions can introduce tools and optional fields. Discover the enabled tools at connection time and tolerate additional fields in results. A change that breaks an existing documented call requires a new major version.

The frozen contract records schemas, annotations, discovery under 16 local grant combinations, direct-call restrictions and representative results, errors and bounds. CI runs the production executable over both transports and checks changes to that snapshot. Tool discovery reflects the local grants and tool selection. Core separately controls the resources and actions available to its account. All bearer tokens on an HTTP instance use that same Core identity. [Contract and change procedure](contracts/README.md) · [Machine-readable contract](contracts/v1.json)

Consult the coverage tables before depending on a particular upstream action. Each entry names the supported scope or the missing behavior, the relevant permission and the evidence. Timing measurements apply to the recorded workload and host. [Core API families](v0-9-0-api-coverage.md) · [Official km commands](v0-9-0-cli-coverage.md) · [Coverage issue #47](https://github.com/enthouan/komodo-mcp/issues/47)

## Getting help

For a v0.8.0 or v0.9.0 executable, see [Move a native client to Docker stdio](migrate-native.md). To change or restore the image used by a client or service, follow [Change or restore an image pin](upgrade-v1.md). For a compatibility or support issue, include the artifact identity, initialized server version, platform, Core/Periphery and client versions, transport and a sanitized failing call. Send security-sensitive findings privately. [Report a support issue](https://komodo-mcp.com/reference/reporting-issues/) · [Private vulnerability report](https://github.com/enthouan/komodo-mcp/security/advisories/new)
