"""Exercise a registry-free candidate on its native Linux Docker host against a disposable TLS Core."""

import argparse
import asyncio
import collections
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
from pathlib import Path
import platform
import secrets
import ssl
import subprocess
import tempfile
import threading
import tomllib

from candidate_clients import HttpMcp, StdioMcp
from container_core import disposable_core
from disposable_core_smoke import Failure, poll
from container_release import ARCHIVE, CA, MAIN_IMAGE, RECEIPT, ROOT, check, sha_file, validate_receipt

TOOLS = {"list_stacks", "get_stack", "stack_diagnose"}


def tls_fixture(directory, gateway, reader, keys):
    cert, private = directory / "ca.pem", directory / "ca-key.pem"
    leaf, leaf_key, request = directory / "leaf.pem", directory / "leaf-key.pem", directory / "leaf.csr"
    extensions = directory / "extensions"
    extensions.write_text(
        "basicConstraints=critical,CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\nsubjectAltName=DNS:fixture-core\n"
    )

    def openssl(*args):
        subprocess.run(["openssl", *args], check=True, capture_output=True, timeout=20)

    openssl(
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-sha256",
        "-nodes",
        "-days",
        "1",
        "-subj",
        "/CN=Ephemeral fixture CA",
        "-addext",
        "basicConstraints=critical,CA:TRUE",
        "-addext",
        "keyUsage=critical,keyCertSign,cRLSign",
        "-keyout",
        private,
        "-out",
        cert,
    )
    openssl(
        "req",
        "-new",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-subj",
        "/CN=fixture-core",
        "-keyout",
        leaf_key,
        "-out",
        request,
    )
    openssl(
        "x509",
        "-req",
        "-days",
        "1",
        "-in",
        request,
        "-CA",
        cert,
        "-CAkey",
        private,
        "-CAcreateserial",
        "-extfile",
        extensions,
        "-out",
        leaf,
    )
    cert.chmod(0o644)
    observed = collections.Counter()

    class Core(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            supplied = self.headers.get("x-api-key"), self.headers.get("x-api-secret")
            length = int(self.headers.get("Content-Length", "0"))
            if self.path != "/read" or supplied != (keys["key"], keys["secret"]) or not 0 < length <= 65536:
                self.send_error(403)
                return
            request = json.loads(self.rfile.read(length))
            name = request.get("type")
            if name not in ("GetVersion", "ListStacks"):
                self.send_error(404)
                return
            try:
                data = json.dumps(reader.read(name, request.get("params"))).encode()
            except Failure:
                self.send_error(502)
                return
            observed[name] += 1
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer((gateway, 0), Core)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(leaf, leaf_key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    return server, cert, observed


async def check_read(client, stack):
    async with client:
        listing = await client.rpc("tools/list", {})
        check({tool["name"] for tool in listing["tools"]} == TOOLS, "unexpected tool selection")
        read = await client.tool("list_stacks", {"page": 0, "page_size": 1})
        check(read["page_size"] == 1 and [item["id"] for item in read["items"]] == [stack],
              "bounded Core read did not return the disposable Stack")


def docker(*args, env=None, timeout=120, must_succeed=True):
    result = subprocess.run(["docker", *args], env=env, capture_output=True, timeout=timeout)
    if must_succeed:
        check(result.returncode == 0, "Docker command failed: " + str(args[0]))
    return result


def check_running(running, selected):
    descriptor = running.get("ImageManifestDescriptor", {}).get("digest")
    check(descriptor == selected["manifest_digest"] if descriptor else running["Image"] == selected["config_digest"],
          "running container image differs from the verified candidate")


async def check_stdio(ref, selected, platform, ca, env, version, stack):
    name = "komodo-stdio-" + secrets.token_hex(12)
    command = ["docker", "run", "--rm", "-i", "--pull=never", "--name", name, "--platform", platform,
               "--add-host", "fixture-core:host-gateway", "--mount", f"type=bind,source={ca},target={CA},readonly"]
    for key in ("KOMODO_ADDRESS", "KOMODO_API_KEY", "KOMODO_API_SECRET", "KOMODO_ENABLED_TOOLS"):
        command.extend(["--env", key])
    command.append(ref)
    try:
        client = await StdioMcp.start_process(command, env, version, [env["KOMODO_API_KEY"], env["KOMODO_API_SECRET"]])
        try:
            running = json.loads(docker("inspect", name).stdout)[0]
            check_running(running, selected)
            check(not running["Config"]["Tty"] and not running["HostConfig"]["PortBindings"]
                  and running["HostConfig"]["AutoRemove"] and not running["Config"].get("Healthcheck"),
                  "stdio container has unexpected terminal, ports, health check or cleanup policy")
            await check_read(client, stack)
        finally:
            await client.close()
        poll(lambda: not docker("ps", "-aq", "--filter", f"name=^/{name}$").stdout.strip(),
             "Docker stdio container removal after EOF", seconds=10)
    except BaseException:
        docker("rm", "--force", name, must_succeed=False)
        raise


def run(candidate, expected_platform, runner_temp):
    native = {"x86_64": "linux/amd64", "aarch64": "linux/arm64"}
    check(
        platform.system() == "Linux" and native.get(platform.machine()) == expected_platform,
        "candidate runtime checks require the matching native Linux runner",
    )
    version = tomllib.loads((ROOT / "Cargo.toml").read_text())["package"]["version"]
    revision = subprocess.check_output(["git", "-C", ROOT, "rev-parse", "HEAD"], text=True).strip()
    receipt = json.loads((candidate / RECEIPT).read_bytes())
    validate_receipt(receipt, revision=revision, version=version, allow_pending=True, main=receipt["image"] == MAIN_IMAGE)
    archive = candidate / ARCHIVE
    check(sha_file(archive) == receipt["archive"]["sha256"], "downloaded candidate archive differs")
    docker("image", "load", "--input", archive)
    ref = "komodo-mcp-candidate:git-" + revision
    return exercise_image(ref, receipt, expected_platform, runner_temp)


def exercise_image(ref, receipt, expected_platform, runner_temp):
    """Run an already-loaded, digest-verified image from either candidate or mirror."""
    version, revision = receipt["version"], receipt["revision"]
    selected = receipt["platforms"][expected_platform]
    image = json.loads(docker("image", "inspect", "--platform", expected_platform, ref).stdout)[0]
    descriptor = image.get("Descriptor", {}).get("digest")
    check(
        descriptor == selected["manifest_digest"]
        if descriptor
        else image["Id"] == selected["config_digest"],
        "loaded Docker platform differs from the verified candidate",
    )
    # Use the runner's Docker bridge, keeping the temporary authenticated fixture off its public interfaces.
    bridge = json.loads(docker("network", "inspect", "bridge").stdout)[0]
    gateway = next(
        item["Gateway"]
        for item in bridge["IPAM"]["Config"]
        if ipaddress.ip_address(item["Gateway"]).version == 4
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith(("KOMODO_", "COMPOSE_"))}
    bearer = secrets.token_urlsafe(32)
    env.update(
        KOMODO_HTTP_TOKENS=bearer,
        KOMODO_MCP_IMAGE=ref,
        KOMODO_ENABLED_TOOLS=",".join(sorted(TOOLS)),
    )
    with tempfile.TemporaryDirectory(dir=runner_temp) as tmp, disposable_core(Path(tmp), docker) as (reader, keys, stack):
        directory = Path(tmp)
        env.update(KOMODO_API_KEY=keys["key"], KOMODO_API_SECRET=keys["secret"])
        server, ca, observed = tls_fixture(directory, gateway, reader, keys)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        env["KOMODO_ADDRESS"] = f"https://fixture-core:{port}"
        hosts = ["fixture-core:host-gateway", "wrong-core:host-gateway"]
        overlay = directory / "fixture.json"
        overlay.write_text(json.dumps({"services": {"komodo-mcp": {"extra_hosts": hosts}}}))
        project = "komodo-candidate-" + secrets.token_hex(6)
        compose = [
            "compose",
            "--project-name",
            project,
            "--env-file",
            os.devnull,
            "-f",
            ROOT / "compose.yaml",
            "-f",
            overlay,
        ]
        try:
            model = json.loads(docker(*compose, "config", "--format", "json", env=env).stdout)["services"][
                "komodo-mcp"
            ]
            check(
                len(model["ports"]) == 1
                and model["ports"][0]["host_ip"] == "127.0.0.1"
                and str(model["ports"][0]["published"]) == "3000",
                "default port is not loopback-only",
            )
            env["KOMODO_HTTP_PORT"] = "0"
            result = docker(
                *compose,
                "run",
                "--rm",
                "--no-deps",
                "-T",
                "komodo-mcp",
                env=env,
                must_succeed=False,
                timeout=30,
            )
            check(result.returncode != 0 and not observed, "private CA was accepted by default")
            overlay.write_text(
                json.dumps(
                    {"services": {"komodo-mcp": {"extra_hosts": hosts, "volumes": [f"{ca}:{CA}:ro"]}}}
                )
            )
            result = docker(
                *compose,
                "run",
                "--rm",
                "--no-deps",
                "-T",
                "-e",
                f"KOMODO_ADDRESS=https://wrong-core:{port}",
                "komodo-mcp",
                env=env,
                must_succeed=False,
                timeout=30,
            )
            check(
                result.returncode != 0 and not observed, "fixture with incorrect TLS hostname was accepted"
            )
            asyncio.run(check_stdio(ref, selected, expected_platform, ca, env, version, stack))
            check(observed["ListStacks"] >= 1, "missing stdio read at Core")
            observed.clear()
            docker(
                *compose,
                "up",
                "--pull",
                "never",
                "-d",
                "--wait",
                "--wait-timeout",
                "60",
                "komodo-mcp",
                env=env,
            )
            cid = docker(*compose, "ps", "--quiet", "komodo-mcp", env=env).stdout.decode().strip()
            running = json.loads(docker("inspect", cid).stdout)[0]
            check_running(running, selected)
            check(
                running["Config"]["User"] == "65532:65532"
                and running["HostConfig"]["ReadonlyRootfs"]
                and running["State"]["Health"]["Status"] == "healthy",
                "container runtime/health mismatch",
            )
            exposed = docker(*compose, "port", "komodo-mcp", "3000", env=env).stdout.decode().strip()
            host, host_port = exposed.rsplit(":", 1)
            check(host == "127.0.0.1", "unexpected Compose port")
            async def check_http():
                client = await HttpMcp.start(endpoint=f"http://127.0.0.1:{host_port}/mcp", bearer=bearer, version=version)
                await check_read(client, stack)

            asyncio.run(check_http())
            check(
                observed["GetVersion"] >= 1 and observed["ListStacks"] >= 1,
                "Core did not observe authenticated reads",
            )
        finally:
            try:
                docker(*compose, "down", "--remove-orphans", env=env)
            finally:
                server.shutdown()
                thread.join(timeout=5)
                server.server_close()
    return {"platform": expected_platform, "index": receipt["index_digest"], "manifest": selected["manifest_digest"],
            "version": version, "revision": revision, "tools": sorted(TOOLS),
            "stdio": {"read": "list_stacks", "eof": True, "removed": True},
            "http": {"read": "list_stacks", "healthy": True, "missing_bearer": 401, "incorrect_bearer": 401}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--platform", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = run(args.candidate, args.platform, os.environ.get("RUNNER_TEMP"))
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))
