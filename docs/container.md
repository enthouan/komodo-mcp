# Run Komodo MCP in Docker

Both supported connections use the same digest-pinned Linux image on amd64 or arm64. [Install the image and connect your MCP client](https://komodo-mcp.com/getting-started/).

With Docker stdio, the client starts `docker run --rm -i` with its private environment file and `--env KOMODO_TRANSPORT=stdio`. Docker attaches stdin and stdout to the client. The MCP server exits on stdin EOF and Docker removes the container. In v1, the HTTP health check runs only in Compose.

Use the verified [v1.0.0 image](https://github.com/enthouan/komodo-mcp/releases/tag/v1.0.0) from GHCR for either transport.

```sh
docker pull ghcr.io/enthouan/komodo-mcp:v1.0.0@sha256:edd59265ec79239312186d87da2e50c5e5795278c140b6ee4426a56f04864010
```

The [Docker Hub mirror](https://hub.docker.com/r/enthouan/komodo-mcp) serves the same image under the numeric tag `1.0.0`. Use either pin as the last argument to `docker run` or as `KOMODO_MCP_IMAGE` with the [tagged Compose file](https://raw.githubusercontent.com/enthouan/komodo-mcp/v1.0.0/compose.yaml). The `latest` tag follows successful builds of `main`.

```sh
docker pull docker.io/enthouan/komodo-mcp:1.0.0@sha256:edd59265ec79239312186d87da2e50c5e5795278c140b6ee4426a56f04864010
```

## Run the Compose service

The [installation guide](https://komodo-mcp.com/getting-started/#docker-compose) provides the matching Compose file and verified image pin. Use an owner-readable env file for the service.

| Setting | Value |
| --- | --- |
| `KOMODO_ADDRESS` | HTTPS address of your Core, reachable from the container. |
| `KOMODO_API_KEY`, `KOMODO_API_SECRET` | A dedicated Core credential with Read on the resources you intend to inspect. |
| `KOMODO_HTTP_TOKENS` | An independently generated bearer for each MCP client, comma-separated. Generate each with `openssl rand -hex 32`. |
| `KOMODO_MCP_IMAGE` | An exact image reference, or the local image reference for the workflow run you are testing. |

Keep the env file readable only by its owner. The Compose service forwards
values at runtime. Anyone with Docker administrator access can inspect them.
Use `KOMODO_ENABLED_TOOLS=list_stacks,get_stack,stack_diagnose` for a three-tool
triage client. Configure `KOMODO_HTTP_ALLOWED_ORIGINS` with exact origins when
using a browser client. See [HTTP transport](reference/runtime.md#authenticated-streamable-http) for authentication and
client configuration.

With the settings exported, run the following in the directory containing
`compose.yaml`. For a private env file, add `--env-file /path/to/file`
immediately after `docker compose` on each command.

```sh
docker compose config --quiet
docker compose up -d --wait komodo-mcp
docker compose ps komodo-mcp
```

The default endpoint is `http://127.0.0.1:3000/mcp`. Set `KOMODO_HTTP_PORT`
to change the host port. The container listens on port 3000 inside its Docker
network. The built-in `--healthcheck` probes the local listener with a
two-second deadline and expects its Bearer challenge. Initialize your MCP
client with its bearer, check the server version, list the tools and call
`list_stacks` to verify Core access. Shut the service down with
`docker compose down`.

## Trust a private Core CA

The server uses the trust bundle at `/etc/ssl/certs/ca-certificates.crt`. For a Core behind a private CA, prepare a combined PEM file with the public and private roots you trust. Make it readable by the container user (UID and GID 65532). Use a Core URL whose hostname matches the certificate.

For stdio, insert the following two arguments **before the image reference** in your client's Docker configuration. Replace the host path with the absolute path to your bundle.

```text
--mount
type=bind,src=/absolute/path/to/core-ca-bundle.pem,dst=/etc/ssl/certs/ca-certificates.crt,readonly
```

For Compose, put the mount in `compose.override.yaml` beside `compose.yaml` and recreate the service.

```yaml
services:
  komodo-mcp:
    volumes:
      - type: bind
        source: /absolute/path/to/core-ca-bundle.pem
        target: /etc/ssl/certs/ca-certificates.crt
        read_only: true
```

## Verify an image

Use the full digest-pinned image reference from the [installation guide](https://komodo-mcp.com/getting-started/). The index digest identifies the image across platforms. The platform manifest identifies the variant Docker selects for your host. [Verify the index, platform digests, provenance and SBOM](stable-verification.md#verify-the-source-and-image).

Every image contains its matching `LICENSE`, `THIRD-PARTY-NOTICES`, CA attribution
and `SOURCE.txt` under `/usr/share/doc/komodo-mcp/`. The OCI labels and
`SOURCE.txt` point to the exact source tag for v1 and later releases, with
the build instructions for the pinned dependencies and runtime inputs. Historical
v0.8/v0.9 images point to their uploaded source bundles. The executable and these files can be copied out with `docker cp` from
a container created with `docker create`.

Find the public image and matching source in the [installation guide](https://komodo-mcp.com/getting-started/#release-files). New releases offer GitHub's automatic ZIP and tarball and have zero uploaded assets. The release verification record identifies the tested index digest and its platform manifests.

The source workflow builds the two Linux executables from the same vendored archive. Both native runners exercise the resulting image over stdio and authenticated HTTP against disposable Core. The release receipt connects those workflow runs to the source hash, runtime version, index digest and both platform manifests. [Build and rebuild details](distribution.md)
