# komodo-mcp

A self-hosted [Model Context Protocol](https://modelcontextprotocol.io/) server for
[Komodo](https://komo.do/), written in Rust. Use your MCP client to check server health,
diagnose failed Stack rollouts, review pending changes, and deploy workloads through Komodo Core.

> **komodo-mcp is an independent, community-maintained project.** It is not affiliated with,
> endorsed by, or sponsored by the Komodo project.

## At a glance

- **[Docker stdio](#docker-stdio)** lets your MCP client start a container for each session
  without opening a network port.
- **[Docker Compose](#docker-compose)** runs a persistent Streamable HTTP service on loopback
  by default. Each client connects with its own bearer token.
- **[Read-only access](#configuration)** is the default. You can investigate failures without
  granting permission to restart or deploy workloads.
- **[Try it without a Core instance](#development)** using the included demo and synthetic data.

## Documentation

- [Get started with the pinned Docker image](https://komodo-mcp.com/getting-started/)
- [Create a Komodo Core API key and secret](https://komodo-mcp.com/getting-started/komodo-credentials/)
- [Set up your MCP client](https://komodo-mcp.com/getting-started/clients/)
- [Browse the tool catalog](https://komodo-mcp.com/reference/tools/)
- [Follow the workflow guides](https://komodo-mcp.com/guides/workflows/)
- [Operate a running deployment](https://komodo-mcp.com/guides/operations/)
- [Change or restore an image pin](docs/upgrade-v1.md)
- [Move a v0.8.0 or v0.9.0 native client to Docker stdio](docs/migrate-native.md)

## Tools

- **Inventory and diagnostics.** List Servers, Stacks, and Deployments, inspect
  [Docker containers](docs/docker.md) and [Swarm services](docs/swarms.md), and read recent logs.
- **Configuration.** [Preview a Stack update](docs/configuration.md), review the proposed changes,
  and apply the approved edit with the single-use reference from the preview.
- **Operations.** Deploy or restart a workload, run a saved [Build](docs/builds.md) or
  [Procedure](docs/procedures.md), and follow its progress in Core.

The [tool catalog](https://komodo-mcp.com/reference/tools/) lists inputs, results, required
permissions, and side effects for each tool. The [tool and error reference](docs/reference/tools.md)
explains pagination, resource IDs, and error handling.

## Common workflows

The [starter configuration](#install-and-run) includes the three tools for Stack diagnosis.
For the other workflows, [enable the additional tools](#configuration) you need.

### Diagnose a failed rollout

> The last deploy of `alpha-web` failed. Is it healthy now? What do the logs show?

Use `list_stacks` to find the Stack, confirm its target with `get_stack`, then pass its ID to
`stack_diagnose`. It compares current service health with recent updates, alerts, and log excerpts.
The [diagnosis walkthrough](docs/operator-quickstart.md) shows how to identify the affected
services and any gaps in the evidence.

### Check fleet health

> Which servers and workloads need attention? Flag any missing health checks.

Use `fleet_health` to check Servers, Stacks, and Deployments together. Follow `next_page` to
cover the rest of the fleet. The results distinguish unhealthy workloads from those Core
couldn't check.

### Review a ResourceSync

> Which resources would the staging sync create, update, or delete? Leave the changes pending.

Use `get_resource_sync_pending` to inspect Core's cached plan. Then use
`review_resource_sync_pending` to check a specific selection without applying it.

### Deploy a staging Stack

> Show me the staging Stack and its target. Wait for my approval before deploying it.

Deployment requires `KOMODO_ALLOW_OPERATE=true` and Core Execute permission on the Stack.
Confirm the Stack ID and scope before approving `deploy_stack`. Save the returned update ID,
follow it with `wait_for_update`, and check service health with `stack_diagnose`. If the client
disconnects, [check the original operation](docs/operator-quickstart.md#recover-an-interrupted-operation)
before submitting another deploy.

## Install and run

### Prerequisites

- Docker running Linux containers on amd64 or arm64, plus Docker Compose v2 for HTTP.
- [Komodo Core 2.3.2 and Periphery 2.3.2](docs/stable-support.md) with a dedicated, non-admin
  Core account that has Read access to a Stack you recognize.
- An [MCP client](https://komodo-mcp.com/getting-started/compatibility/#mcp-clients) that can
  launch Docker or send a bearer token over Streamable HTTP.

### Prepare the image and credentials

Both options use the same digest-pinned image. Pull it with the command in the
[installation guide](https://komodo-mcp.com/getting-started/), then create a private directory
outside your checkout for the server settings.

```sh
mkdir -m 700 komodo-mcp && cd komodo-mcp && (umask 077 && touch komodo.env)
```

Edit `komodo.env` with your [Core credentials](https://komodo-mcp.com/getting-started/komodo-credentials/).
Use a Core URL the container can reach. Inside the container, `localhost` points back to the
container itself.

```dotenv
KOMODO_ADDRESS=https://core.example.test
KOMODO_API_KEY=replace-with-your-api-key
KOMODO_API_SECRET=replace-with-your-api-secret
KOMODO_ENABLED_TOOLS=list_stacks,get_stack,stack_diagnose
KOMODO_ALLOW_OPERATE=false
KOMODO_ALLOW_CONFIGURATION_EDIT=false
KOMODO_ALLOW_PRUNE=false
KOMODO_ALLOW_TERMINAL=false
```

### Docker stdio

The [client setup guide](https://komodo-mcp.com/getting-started/clients/#docker-stdio) has
recipes for Codex, Claude Code, Claude Desktop, VS Code, and OpenCode.

For Claude Code, add this entry to `.mcp.json`. Substitute the absolute path to `komodo.env`
and the full image reference you pulled.

```json
{
  "mcpServers": {
    "komodo": {
      "type": "stdio",
      "command": "docker",
      "args": [
        "run", "--rm", "-i", "--no-healthcheck",
        "--env-file", "/absolute/path/to/komodo.env",
        "--env", "KOMODO_TRANSPORT=stdio",
        "<digest-pinned image reference>"
      ]
    }
  }
}
```

Start a new session and approve the server. Docker removes the container when the session ends.

### Docker Compose

1. Download the [matching Compose file](https://komodo-mcp.com/getting-started/#docker-compose)
   as `compose.yaml` beside `komodo.env`.
2. Run `cp -p komodo.env .env`. In `.env`, set `KOMODO_MCP_IMAGE` to the full image reference
   you pulled.
3. Generate a separate bearer token with `openssl rand -hex 32`. Save it in your client's
   credential store and set `KOMODO_HTTP_TOKENS` to the same value in `.env`.

Start the service from that directory.

```sh
docker compose --env-file .env config --quiet &&
  docker compose --env-file .env up -d --wait komodo-mcp
docker compose --env-file .env ps komodo-mcp
```

Connect your [Streamable HTTP client](https://komodo-mcp.com/getting-started/clients/#streamable-http)
on the same host to `http://127.0.0.1:3000/mcp`. Send `Authorization: Bearer <token>` on every
request. For remote clients, use a trusted HTTPS reverse proxy.

### Verify your first read

Open your client's tool list. You should see `list_stacks`, `get_stack`, and `stack_diagnose`.
Try this prompt in a fresh chat.

> Use `list_stacks` with `page` 0 and `page_size` 1. Show me the Stack's name, ID, and state.

Compare the result with Core. Use the returned ID to [diagnose that Stack](#diagnose-a-failed-rollout).

## Configuration

The server reads its environment at startup. Add the tools you need to `KOMODO_ENABLED_TOOLS`
in `komodo.env` for stdio or `.env` for Compose. Restart the stdio session or recreate the
Compose service after editing the file. Core checks the account's permissions on each resource.

| Variable | Purpose |
| --- | --- |
| `KOMODO_ENABLED_TOOLS` | Limit the server to a comma-separated list of exact tool names. |
| `KOMODO_DISABLED_TOOLS` | Exclude specific tools from discovery and direct calls. |
| `KOMODO_ALLOW_OPERATE` | Allow operations such as deploying a Stack or restarting a Deployment. |
| `KOMODO_ALLOW_CONFIGURATION_EDIT` | Enable configuration previews and edits. Updating a Stack requires Core Write. |
| `KOMODO_ALLOW_PRUNE` | Allow Docker pruning when operations are also enabled. |
| `KOMODO_ALLOW_TERMINAL` | Allow one command per terminal session when operations are also enabled. |

All four `KOMODO_ALLOW_*` settings default to `false`. See the
[configuration reference](https://komodo-mcp.com/reference/configuration/) for required grants,
HTTP settings, and tool selection.

## Troubleshooting

- **The server exits during startup.** Check stderr for a missing setting or a failed
  `GetVersion` request. Verify that the container can reach the Core URL.
- **The HTTP client gets a `401`.** Check that its bearer token matches a value in
  `KOMODO_HTTP_TOKENS` on the server.
- **The first page of Stacks is empty.** Check the API key owner's Read access in Core.

See the [troubleshooting guide](https://komodo-mcp.com/guides/troubleshooting/) for more
diagnostics or [report an issue](https://komodo-mcp.com/reference/reporting-issues/).

## Security

Keep Core credentials and bearer tokens out of prompts, logs, issues, and version control.
All HTTP clients on one instance share its Core account. Run separate instances with different
Core accounts when clients need different access.

Review [Security & Data](https://komodo-mcp.com/guides/security/) before sharing workload logs.
Report vulnerabilities privately through [SECURITY.md](SECURITY.md).

## Development

With the [pinned Rust toolchain](rust-toolchain.toml), run the
[synthetic Core demo](docs/reference/building.md) from the repository root. It starts the
compiled server over stdio and lists the Stacks on `fixture-server` without real credentials.

```sh
cargo build --locked --release --bin komodo-mcp
cargo run --locked --example stacks_on_server -- ./target/release/komodo-mcp
```

Run the [development checks](docs/reference/development.md) before opening a pull request.

```sh
cargo fmt --all -- --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked --all-targets
```

See [how the server works](https://komodo-mcp.com/guides/how-it-works/),
[runtime configuration](docs/reference/runtime.md), and [benchmark results](benchmarks/results/README.md).

## Contributing

Pull requests are welcome. Keep changes focused and use synthetic Core data in tests and examples.
See the [contributing guide](https://komodo-mcp.com/reference/contributing/) for website checks
and [repository maintenance](docs/maintenance.md) for CI and dependency updates.

## License

Komodo MCP is licensed under [GPL-3.0-or-later](LICENSE). The image includes the license and third-party notices. Find the pinned image and matching source in the [installation guide](https://komodo-mcp.com/getting-started/), and the pinned dependency, runtime source and notice preparation steps in [Build from tagged source](docs/distribution.md#build-from-tagged-source).

The [Starlight patch notice](patches/starlight-LICENSE.txt) covers the website search component patch. The generated client icons carry their Font Awesome Free attribution in `client-icons.css`.
