# Move a native client to Docker stdio

If your MCP client launches the v0.8.0 or v0.9.0 `komodo-mcp` executable, you can keep the same Core account and tools when you switch to Docker. The client will start a container for each session. Reserve a few minutes to close and reopen the client and check one Stack you recognize. For a first installation, start with [Install and run](https://komodo-mcp.com/getting-started/).

## Save the working client

1. With the native client still connected, record its initialized `serverInfo.version`, the tools returned by `tools/list` across all pages, and a Stack ID or name returned by `list_stacks` with `{"page":0,"page_size":1}`. If the client intentionally excludes that tool, use a permitted read and repeat it throughout the migration.
2. Find the absolute executable path in the client's launch entry. Save the executable, that entry, its arguments, and its environment or secret references. If a wrapper supplies settings, save it too. Keep the original executable at its working path. Store copies privately, outside the repository. For example, set `native_bin` and `client_config` to the two actual paths in your private shell and run:

   ```sh
   (
     set -eu
     umask 077
     backup_dir=$(mktemp -d "$HOME/komodo-mcp-native.XXXXXXXX")
     cp -p "${native_bin:?Set the absolute native executable path}" "$backup_dir/komodo-mcp"
     cp "${client_config:?Set the client configuration file path}" "$backup_dir/client-config"
     printf 'Saved native installation in %s\n' "$backup_dir"
   )
   ```

3. Record how the native process trusts Core's TLS certificate. Keep the trusted CA file or identify the private root in the host trust store so you can supply it to the container. Close the native MCP session after recording these details.

## Switch the launch entry

1. On the client machine, follow **Prepare the image and credentials** in [Install and run](https://komodo-mcp.com/getting-started/#prepare-the-image-and-credentials). Use its verified image pin and private `komodo.env` file. Copy the *effective values from the working client* for `KOMODO_API_KEY`, `KOMODO_API_SECRET`, local grants, and any enabled or disabled tool lists. Preserve omitted settings as omitted. The three-tool example in the fresh-install guide is a separate configuration.
2. Set `KOMODO_ADDRESS` to a Core URL reachable from inside the container. Keep the HTTPS hostname covered by Core's certificate. If the native entry used loopback, select the address the container can use to reach the same Core. For a private CA, mount the trusted PEM bundle read-only at `/etc/ssl/certs/ca-certificates.crt`. A path in the host environment or a certificate installed in the host keychain alone does not provide container trust. [Private CA mount](container.md#trust-a-private-core-ca)
3. Edit only the Komodo MCP entry in your client. Replace the executable command and its native arguments with the **Docker stdio** entry for [your client](https://komodo-mcp.com/getting-started/clients/). Give Docker the absolute path to your private env file. Place any CA mount before the pinned image argument. The launch uses `docker run --rm -i`, without a TTY or published port.
4. Start a new session. Check the version for the selected pin, compare the discovered tools with your saved list, and repeat the bounded Stack read. Confirm the same Core identity can see the expected resource. Close the session to let the container exit on stdin EOF.

## Roll back to the native executable

Close the Docker MCP session. Restore the saved Komodo client entry, including its executable path, arguments, secret references and original Core address. Restore only that entry if other client settings have changed. If the executable was moved or replaced, copy the saved binary back to its original path with `cp -p`. Restore its original CA configuration.

Restart the client. Confirm the original v0.8.0 or v0.9.0 version, compare discovery with the saved list, and repeat the same read against Core. You can keep the Docker pin and private environment file for a later attempt.

For subsequent Docker upgrades, [Change or restore an image pin](upgrade-v1.md) covers both stdio clients and persistent Compose services.
