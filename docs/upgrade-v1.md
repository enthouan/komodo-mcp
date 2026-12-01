# Change or restore an image pin

Docker stdio and Compose use the same multi-platform image. When choosing a new release, record its **index digest** and the version it should report at initialization. Keep the current digest and configuration until the new installation passes the checks below. [Installation guide](https://komodo-mcp.com/getting-started/) · [Stable support policy](stable-support.md)

## Record the working installation

1. Save the full `image@sha256:…` reference from the stdio client's Docker arguments or the Compose service's private environment file. Record the host platform and the `result.serverInfo.version` from a fresh MCP session.
2. Keep a private copy of the launch entry, environment file, any CA mount and the tool selection. For Compose, also save the service definition, overrides, project name, port, allowed origins and inbound bearer reference. Keep files containing credentials readable only by their owner.
3. Record the discovered tools and the name or ID from a bounded `list_stacks` call. Choose an account with Read on a Stack you can recognize.
4. Obtain the fully qualified image reference from the new release's verification record. Run `docker pull <verified-image-reference>` after replacing the placeholder. Docker selects the image for the host's architecture. [Image verification](container.md#verify-an-image)

## Docker stdio

Close the MCP session. In the client's Docker `args` (or OpenCode's `command` array), replace the final image reference with the verified pin. Keep the same absolute `--env-file` path and CA mount. Reconnect the client so it starts a new container, then run the checks below.

To restore the previous image, close the session, put the saved pin and configuration back in the launch entry, and reconnect. Check for the recorded version, tool list and Stack.

## Compose with authenticated Streamable HTTP

In the service directory, record the running container's configured image reference and platform-specific image ID. These commands display only identity fields.

```sh
service_id=$(docker compose --env-file .env ps -q komodo-mcp)
docker inspect --format '{{.Config.Image}} {{.Image}}' "$service_id"
```

Put the verified pin in `KOMODO_MCP_IMAGE` in the service's private `.env`. Use the same Compose project and overrides throughout. A shell export overrides the value in the env file, so check the effective reference before recreating the service.

```sh
docker compose --env-file .env config --images
docker compose --env-file .env config --quiet &&
  docker compose --env-file .env pull komodo-mcp &&
  docker compose --env-file .env up -d --no-deps --force-recreate --wait komodo-mcp
```

Inspect the container again. Its configured reference should contain the selected digest. Its image ID should equal the `Id` reported by `docker image inspect` for that reference. Connect to `/mcp` in a fresh session with the service's inbound bearer, then run the checks below.

To restore the previous image, restore the saved Compose configuration and pin in the same project. Repeat the pull, recreate and identity check. Verify the saved platform image ID, a healthy listener and the previous version in your MCP client.

## Check the connection after each restart

1. Initialize a fresh session. Confirm that `result.serverInfo.name` is `komodo-mcp` and `result.serverInfo.version` matches the release associated with the selected digest.
2. Call `tools/list`, following any discovery cursor. For the first-run settings, expect exactly `get_stack`, `list_stacks` and `stack_diagnose`. With your own settings, compare the list with your saved selection and grants.
3. Call `list_stacks` with the parameters below. Confirm the expected Stack is visible in `result.structuredContent.items`. A Core account with no visible Stacks returns an empty list.

   ```json
   {"name":"list_stacks","arguments":{"page":0,"page_size":1}}
   ```

A restart affects MCP sessions. Any action already submitted to Core continues independently. Use its update ID to [observe an interrupted operation](operator-quickstart.md#recover-an-interrupted-operation). [Troubleshooting](https://komodo-mcp.com/guides/troubleshooting/) · [Support and private security reporting](stable-support.md#getting-help)
