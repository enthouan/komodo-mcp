"""Provide a disposable Komodo Core with one Stack visible to a read-only service user."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import time

from disposable_core_smoke import Api, CORE_VERSION, identity, poll, require


@contextmanager
def disposable_core(directory, docker):
    project = "komodo-runtime-core-" + secrets.token_hex(12)
    password = secrets.token_hex(32)
    template = Path(__file__).resolve().parents[1] / "tests/fixtures/disposable-core/compose.json"
    config = json.loads(template.read_text().replace("__DATABASE_PASSWORD__", secrets.token_hex(32))
                       .replace("__ADMIN_PASSWORD__", password).replace("__JWT_SECRET__", secrets.token_hex(32))
                       .replace("__OWNER__", project))
    config["services"] = {name: config["services"][name] for name in ("core", "mongo")}
    config["volumes"] = {name: config["volumes"][name] for name in ("mongo-data", "mongo-config", "keys", "backups")}
    del config["services"]["core"]["environment"]["KOMODO_PERIPHERY_PUBLIC_KEY"]
    compose_file = directory / "core.json"
    with os.fdopen(os.open(compose_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
        json.dump(config, stream)
    compose = ["compose", "--project-name", project, "--env-file", os.devnull, "-f", compose_file]
    try:
        docker(*compose, "up", "-d", timeout=360)
        endpoint = docker(*compose, "port", "core", "9120").stdout.decode().strip()
        address = "http://" + endpoint
        anonymous = Api(address)  # Requires a literal loopback endpoint.
        poll(lambda: anonymous.request("/auth/login", "GetLoginOptions"), "disposable Core readiness")
        login = anonymous.request("/auth/login", "LoginLocalUser", {"username": "smoke-provisioner", "password": password})
        admin = Api(address, {"authorization": login["data"]["jwt"]})
        require(admin.read("GetVersion")["version"] == CORE_VERSION, "unexpected Core version")
        # A saved Stack on a disabled fixture Server needs no Periphery or Docker socket.
        server = admin.write("CreateServer", {"name": "image-smoke-server", "config": {
            "address": "http://unused.invalid:8120", "enabled": False, "auto_prune": False}})
        stack = admin.write("CreateStack", {"name": "image-smoke-stack", "config": {
            "server_id": identity(server), "file_contents": "services: {}"}})
        user = admin.write("CreateServiceUser", {"username": "image-smoke-reader", "description": "Image verification"})
        user_id = identity(user)
        require(not user["admin"] and not user["super_admin"], "unexpected administrative fixture user")
        admin.write("UpdateUserBasePermissions", {"user_id": user_id, "enabled": True})
        admin.write("UpdatePermissionOnTarget", {"user_target": {"type": "User", "id": user_id},
                    "resource_target": {"type": "Stack", "id": identity(stack)}, "permission": {"level": "Read"}})
        keys = admin.write("CreateApiKeyForServiceUser", {"user_id": user_id, "name": "image-verification",
                            "expires": int(time.time() * 1000) + 3_600_000})
        reader = Api(address, {"x-api-key": keys["key"], "x-api-secret": keys["secret"]})
        caller = reader.request("/user")
        require(caller["enabled"] and not caller["admin"] and not caller["super_admin"], "unexpected runtime identity")
        yield reader, keys, identity(stack)
    finally:
        docker(*compose, "down", "--volumes", "--timeout", "10", timeout=120)
        for args in (("ps", "-aq"), ("network", "ls", "-q"), ("volume", "ls", "-q")):
            require(not docker(*args, "--filter", f"label=com.docker.compose.project={project}").stdout.strip(),
                    "disposable Core resources remain")
