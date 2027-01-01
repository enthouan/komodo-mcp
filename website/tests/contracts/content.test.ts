import { readdir, readFile } from "node:fs/promises";
import { describe, expect, it } from "vitest";
import { parse as parseToml } from "smol-toml";
import { CATALOG_CATEGORIES, CATALOG_ENTRIES } from "../../src/data/catalog-search.js";
import { CLIENT_SETUPS, DOCKER_ENV_FILE_PLACEHOLDER, STARTER_ENV_FILE, VERIFY_PROMPT } from "../../src/data/clients.js";
import { CAPABILITY_VARIABLES, CONFIGURATION_VARIABLES } from "../../src/data/configuration.js";
import { checkPagesPublication } from "../../src/data/publication.js";
import { DOCKER_HUB_IMAGE, INSTALL_COMPOSE_URL, INSTALL_IMAGE, INSTALLATION_SOURCE_URL, RELEASE_IMAGE, installationSourceUrl } from "../../src/data/install.js";
import { installationCandidate, previewCandidate } from "../../src/data/installation-preview.js";
import { OPERATOR_GUIDES } from "../../src/data/operator-guides.js";
import {
  CORE_FIXTURE_VERSION,
  KOMODO_CLIENT_VERSION,
  PROJECT_LICENSE,
  PROJECT_VERSION,
  RELEASE_TAG,
  RELEASE_URL,
  RUST_TOOLCHAIN,
} from "../../src/data/project.js";
import { REPOSITORY_SECTIONS } from "../../src/data/repository-sections.js";
import { extractSection, rewriteRepositoryLinks } from "../../src/loaders/repository-markdown.js";
import { standaloneSchema } from "../../src/data/tool-catalog.js";
import summaries from "../../src/data/tool-results.json";
import { effectsFor, resultFor } from "../../src/data/tool-summary.js";
import { PUBLIC_ROUTES, TOOL_CATALOG } from "../support/site.js";
import { anchorHrefs, elements, normalizedVisibleText, readRoute, repositoryRoot, textContent } from "./html.js";

const repo = (path: string) => readFile(new URL(path, `file://${repositoryRoot}`), "utf8");

async function websiteSources() {
  const root = new URL("../../src/", import.meta.url);
  const files = (await readdir(root, { recursive: true })).filter((file) => /\.(?:mdx?|astro|ts)$/.test(file));
  return Promise.all(
    files.map(async (file) => ({ file, source: await readFile(new URL(file, root), "utf8") })),
  );
}

const TOOL_PREFIX =
  /^(?:list|get|preview|apply|deploy|start|stop|restart|run|cancel|wait|reconcile|stack|fleet|export|find|review|refresh|observe|diagnose|execute|test|clone|pull)_[a-z_]+$/;

it("classifies each registered tool once and preserves its declared behavior", () => {
  expect(CATALOG_ENTRIES.map(({ name }) => name).sort()).toEqual(Object.keys(TOOL_CATALOG.tools).sort());
  const usedCategories = new Set(CATALOG_ENTRIES.map(({ category }) => category));
  expect([...usedCategories].sort()).toEqual(CATALOG_CATEGORIES.map(({ id }) => id).sort());
  for (const { name, behavior } of CATALOG_ENTRIES) {
    const { readOnlyHint, destructiveHint } = TOOL_CATALOG.tools[name]!.annotations;
    const expected = readOnlyHint ? "read" : destructiveHint ? "destructive" : "write";
    expect(behavior, name).toBe(expected);
  }
  expect(CATALOG_ENTRIES.find(({ name }) => name === "fleet_health")?.category).toBe("fleet");
});

it("checks result fields, including nested observations and the terminal result exception", () => {
  expect(Object.keys(TOOL_CATALOG.tools).filter((name) =>
    TOOL_CATALOG.tools[name]!.outputSource === "resultType",
  )).toEqual(["execute_terminal"]);
  for (const { text, fields } of [...Object.values(summaries.results), ...Object.values(summaries.previews)]) {
    expect(text.trim()).not.toBe("");
    expect(fields.length).toBeGreaterThan(0);
    expect(CATALOG_ENTRIES.some(({ result }) => result.startsWith(text)), text).toBe(true);
  }
  const entry = (name: string) => CATALOG_ENTRIES.find((tool) => tool.name === name)!;
  expect(entry("list_stacks").result).toContain("service counts");
  expect(entry("list_containers").result).toContain("Container identities");
  expect(entry("get_container").result).toContain("restart count");
  expect(entry("execute_terminal").result).toContain("cleanup");
  expect(entry("preview_stack_create").result).toContain("preview ID");
  expect(entry("apply_stack_create").result).toContain("save outcome");

  const tool = TOOL_CATALOG.tools.get_container!;
  const output = structuredClone(standaloneSchema(TOOL_CATALOG, tool.outputSchema));
  const definitions = output.$defs as Record<string, { properties: Record<string, unknown> }>;
  delete definitions.ContainerDetail!.properties.restart_count;
  expect(() => resultFor("get_container", tool, output)).toThrow(/stale result summary/);
});

it("distinguishes repeat reads, private reviews, single-use changes and new operations", () => {
  const effects = (name: string) => effectsFor(name, TOOL_CATALOG.tools[name]!);
  expect(effects("list_stacks").repeat).toContain("without changing Core");
  for (const name of ["preview_resource_delete", "preview_tag_delete", "review_resource_sync_pending"]) {
    expect(effects(name)).toMatchObject({ behavior: "read", repeat: expect.stringContaining("new private review") });
  }
  expect(effects("apply_tag_create")).toMatchObject({ behavior: "write", repeat: expect.stringContaining("once") });
  expect(effects("apply_tag_delete").behavior).toBe("destructive");
  expect(effects("test_alerter").repeat).toContain("second notification");
  expect(effects("execute_terminal").repeat).toContain("fresh session");
  expect(effects("deploy_stack").repeat).toContain("another operation");
  const tool = TOOL_CATALOG.tools.list_stacks!;
  const annotations = { ...tool.annotations };
  delete annotations.idempotentHint;
  expect(() => effectsFor("list_stacks", { ...tool, annotations })).toThrow(/effect annotations/);
});

describe("configuration accuracy", () => {
  it("shows one structured startup failure in each built example and links the fix", async () => {
    const reference = "/reference/configuration/#startup-diagnostics-and-hidden-tools";
    const examples = [
      ["/docs/mock-stdio/", {
        setting: "KOMODO_API_SECRET", reason: "missing", message: "is required; set this environment variable",
      }],
      ["/reference/configuration/", {
        setting: "KOMODO_DISABLED_TOOLS", position: 2, reason: "blank",
        message: "is blank. Supply an exact tool name or unset the variable",
      }],
    ] as const;
    for (const [route, issue] of examples) {
      const { document } = await readRoute(route);
      const records = elements(document, (element) => element.tagName === "pre")
        .map(textContent).filter((code) => code.includes('"configuration_error"'));
      expect(records, route).toHaveLength(1);
      expect(JSON.parse(records[0]!), route).toEqual({
        timestamp: expect.stringMatching(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z$/),
        level: "error", event: "configuration_error", issues: [issue],
      });
    }
    const mock = (await readRoute("/docs/mock-stdio/")).document;
    expect(normalizedVisibleText(mock)).toContain("exits with status 1");
    expect(normalizedVisibleText(mock)).toContain("Stdout stays empty");
    expect(anchorHrefs(mock)).toContain(reference);
    expect(anchorHrefs((await readRoute("/guides/troubleshooting/")).document)).toContain(reference);
    const text = normalizedVisibleText((await readRoute("/reference/configuration/")).document);
    for (const token of ["issues[].setting", "issues[].reason", "one-based", "missing", "invalid", "blank", "unknown"]) {
      expect(text).toContain(token);
    }
  });

  it("documents exactly the variables in .env.example and src/config.rs", async () => {
    const example = await repo(".env.example");
    const config = await repo("src/config.rs");
    const exampleNames = [...example.matchAll(/^(?:# )?([A-Z_]+)=/gm)].map((match) => match[1]);
    expect(CONFIGURATION_VARIABLES.map(({ name }) => name).sort()).toEqual([...exampleNames].sort());
    for (const { name } of CONFIGURATION_VARIABLES) expect(config).toContain(`"${name}"`);
  });

  it("keeps every capability grant default-off and strictly boolean", async () => {
    const example = await repo(".env.example");
    const capabilities = await repo("src/capabilities.rs");
    expect(capabilities).toContain('None | Some("false") => Ok(false)');
    expect(capabilities).toContain('Some("true") => Ok(true)');
    for (const variable of CAPABILITY_VARIABLES) {
      expect(variable.defaultValue).toBe("false");
      expect(example).toContain(`${variable.name}=false`);
    }
  });

  it("never claims the executable loads .env files", async () => {
    const config = await repo("src/config.rs");
    const main = await repo("src/main.rs");
    expect(`${config}${main}`).not.toMatch(/dotenv/i);
    const sources = await websiteSources();
    for (const { file, source } of sources) {
      const claims = source
        .split("\n")
        .filter((line) => /(?:loads?|reads?) (?:the |a |your )?\.env files?/i.test(line))
        .filter((line) => !/\b(?:not|never|no)\b/i.test(line));
      expect(claims, file).toEqual([]);
    }
  });
});

describe("installation and client accuracy", () => {
  it("keeps transport requirements and setup without publishing app verification statuses", async () => {
    const routes = ["/", "/getting-started/clients/", "/getting-started/compatibility/", "/docs/stable-support/", "/docs/v0-9-0-compatibility/"];
    for (const route of routes) {
      const { document } = await readRoute(route);
      expect(normalizedVisibleText(document), route).not.toMatch(
        /configuration syntax reviewed|recipe reviewed|connection and discovery.*read evidence|client evidence table|discovery unverified/i,
      );
    }
    const requirements = (await readRoute("/getting-started/compatibility/")).document;
    expect(anchorHrefs(requirements)).toContain("/getting-started/clients/#docker-stdio");
    expect(anchorHrefs(requirements)).toContain("/getting-started/clients/#streamable-http");
    expect(normalizedVisibleText(requirements)).toContain("Authorization: Bearer");
  });

  it("gives both transports the same verified image and version-matched Compose file", async () => {
    const guide = await readRoute("/getting-started/");
    const text = normalizedVisibleText(guide.document);
    expect(INSTALL_IMAGE).toMatch(/@sha256:[0-9a-f]{64}$/);
    expect(text).toContain(`KOMODO_TRANSPORT=stdio ${INSTALL_IMAGE}`);
    expect(text).toContain(`KOMODO_MCP_IMAGE=${INSTALL_IMAGE}`);
    expect(text).toContain(INSTALL_COMPOSE_URL);
    expect(INSTALL_COMPOSE_URL).toContain(`/${previewCandidate?.revision ?? RELEASE_TAG}/compose.yaml`);
    expect(text).toContain("openssl rand -hex 32");
    const hasDockerHubLink = anchorHrefs(guide.document).some(
      (href) => href === "https://hub.docker.com/r/enthouan/komodo-mcp",
    );
    expect(hasDockerHubLink).toBe(Boolean(DOCKER_HUB_IMAGE));
    if (DOCKER_HUB_IMAGE) {
      expect(text).toContain(`docker pull ${DOCKER_HUB_IMAGE}`);
      const container = await repo("docs/container.md");
      expect(container).toContain(`docker pull ${RELEASE_IMAGE}`);
      expect(container).toContain(`docker pull ${DOCKER_HUB_IMAGE}`);
      expect(container).toContain(INSTALL_COMPOSE_URL);
      const overview = await repo("docs/releases/dockerhub-overview.md");
      expect(overview).toContain(`docker pull docker.io/enthouan/komodo-mcp:${RELEASE_TAG.slice(1)}\n`);
      expect(overview).toContain(`docker pull docker.io/enthouan/komodo-mcp@${RELEASE_IMAGE.split("@")[1]}`);
    }
    expect(text).toContain(`Komodo Core ${CORE_FIXTURE_VERSION} with Periphery ${CORE_FIXTURE_VERSION}`);
    if (previewCandidate) {
      expect(INSTALL_IMAGE).toBe(`komodo-mcp-candidate@${previewCandidate.indexDigest}`);
      expect(text).toContain(previewCandidate.archiveSha256);
    } else {
      expect(INSTALL_IMAGE).toBe(RELEASE_IMAGE);
      expect(text).toContain(`docker pull ${RELEASE_IMAGE}`);
      expect(anchorHrefs(guide.document)).toContain(INSTALLATION_SOURCE_URL);
      expect(INSTALLATION_SOURCE_URL).toBe(installationSourceUrl(RELEASE_TAG));
    }
  });

  it("links new release source tags and retains historical source bundles", () => {
    const repository = "https://github.com/enthouan/komodo-mcp";
    expect(installationSourceUrl("v1.0.0")).toBe(`${repository}/tree/v1.0.0`);
    expect(installationSourceUrl("v1.1.0-rc.1")).toBe(`${repository}/tree/v1.1.0-rc.1`);
    for (const tag of ["v0.8.0", "v0.9.0"]) {
      expect(installationSourceUrl(tag)).toBe(`${repository}/releases/download/${tag}/komodo-mcp-${tag}-source.tar.gz`);
    }
  });

  it("allows installation previews and requires verified publication on the production branch", () => {
    const production = { CF_PAGES: "1", CF_PAGES_BRANCH: "main" };
    const preview = { CF_PAGES: "1", CF_PAGES_BRANCH: "antoine/beta-site" };
    expect(() => checkPagesPublication(preview, "v1.1.0", "v1.0.0")).not.toThrow();
    expect(() => checkPagesPublication(production, "v1.1.0", "v1.0.0")).toThrow("verified published release");
    expect(() => checkPagesPublication(production, "v1.1.0", "v1.1.0")).not.toThrow();
    expect(() => checkPagesPublication({ CF_PAGES: "1" })).toThrow("deployment branch");
  });

  it("exposes rehearsal packages only on the documentation review deployment", () => {
    expect(installationCandidate({})).toBeUndefined();
    expect(installationCandidate({ CF_PAGES: "1", CF_PAGES_BRANCH: "main" })).toBeUndefined();
    expect(installationCandidate({ CF_PAGES: "1", CF_PAGES_BRANCH: "antoine/unrelated" })).toBeUndefined();
    const build = installationCandidate({ CF_PAGES: "1", CF_PAGES_BRANCH: "antoine/stable-operator-docs" });
    expect(build?.revision).toMatch(/^[0-9a-f]{40}$/);
    expect(build?.indexDigest).toMatch(/^sha256:[0-9a-f]{64}$/);
    expect(build?.archiveSha256).toMatch(/^[0-9a-f]{64}$/);
  });

  it("uses the pinned toolchain and the locked release build", async () => {
    expect((await repo("rust-toolchain.toml")).includes(`channel = "${RUST_TOOLCHAIN}"`)).toBe(true);
    expect(await repo(".tool-versions")).toContain(`rust ${RUST_TOOLCHAIN}`);
    expect(normalizedVisibleText((await readRoute("/getting-started/stdio/")).document)).toContain("cargo build --locked --release --bin komodo-mcp");
    expect(await repo(".github/workflows/ci.yml")).toContain("cargo build --locked --release --bin komodo-mcp");
  });

  it("launches one digest over Docker stdio in every client with credentials in a private file", () => {
    const expectedArgs = [
      "run", "--rm", "-i",
      "--env-file", DOCKER_ENV_FILE_PLACEHOLDER,
      "--env", "KOMODO_TRANSPORT=stdio", INSTALL_IMAGE,
    ];
    expect(STARTER_ENV_FILE.split("\n")).toContain("KOMODO_ENABLED_TOOLS=list_stacks,get_stack,stack_diagnose");
    for (const { name } of CAPABILITY_VARIABLES) expect(STARTER_ENV_FILE.split("\n")).toContain(`${name}=false`);
    expect(CLIENT_SETUPS.map(({ key }) => key)).toEqual(["codex", "claude-code", "claude-desktop", "vscode", "opencode"]);
    for (const { key, code } of CLIENT_SETUPS) {
      if (key === "codex") {
        expect(parseToml(code)).toMatchObject({ mcp_servers: { komodo: { command: "docker", args: expectedArgs } } });
      } else if (key === "opencode") {
        expect(JSON.parse(code).mcp.servers.komodo.command).toEqual(["docker", ...expectedArgs]);
      } else {
        expect(JSON.parse(code).mcpServers.komodo).toMatchObject({ command: "docker", args: expectedArgs });
      }
      expect(code, key).not.toMatch(/KOMODO_API_(?:KEY|SECRET)|KOMODO_HTTP_TOKENS/);
    }
  });

  it("makes listing stacks the first verification read", () => {
    expect(VERIFY_PROMPT).toContain("list_stacks");
    expect(VERIFY_PROMPT).toMatch(/page 0 and page_size 1/);
    expect(VERIFY_PROMPT).toMatch(/do not change anything/i);
  });

  it("names only tools registered by the production router", async () => {
    const tools = new Set(Object.keys(TOOL_CATALOG.tools));
    const unknown = new Set<string>();
    for (const { file, source } of await websiteSources()) {
      for (const match of source.matchAll(/[`"]([a-z]+(?:_[a-z]+)+)[`"]/g)) {
        const name = match[1] ?? "";
        if (TOOL_PREFIX.test(name) && !tools.has(name)) unknown.add(`${file}: ${name}`);
      }
      for (const chain of source.matchAll(/`([a-z_]+(?: → [a-z_]+)+)`/g)) {
        for (const name of (chain[1] ?? "").split(" → ")) {
          if (!tools.has(name)) unknown.add(`${file}: ${name}`);
        }
      }
    }
    expect([...unknown]).toEqual([]);
    expect(tools.has("list_stacks")).toBe(true);
    expect(tools.has("stack_diagnose")).toBe(true);
  });

  it("keeps release download URLs and image tags versioned", async () => {
    for (const { file, source } of await websiteSources()) {
      expect(source, file).not.toMatch(/releases\/latest\/download|ghcr\.io\/enthouan\/komodo-mcp:latest\b|MCP_AUTH_TOKEN/);
    }
  });
});

describe("canonical documentation sources", () => {
  it("keeps the native migration and rollback on the same website deployment", async () => {
    const guide = await readRoute("/docs/migrate-native/");
    const links = anchorHrefs(guide.document);
    expect(links).toContain("/getting-started/#prepare-the-image-and-credentials");
    expect(links).toContain("/getting-started/clients/");
    expect(links).toContain("/docs/container/#trust-a-private-core-ca");
    expect(links).toContain("/docs/upgrade-v1/");
    expect(normalizedVisibleText(guide.document)).toContain("Roll back to the native executable");
  });

  it("registers every repository guide exactly once except the GitHub installation stub", async () => {
    const files = (await readdir(new URL("docs/", `file://${repositoryRoot}`)))
      .filter((file) => file.endsWith(".md"))
      .map((file) => file.replace(/\.md$/, ""))
      .sort();
    const slugs = OPERATOR_GUIDES.map(({ slug }) => slug);
    expect(new Set(slugs).size).toBe(slugs.length);
    expect(files).toContain("self-hosted-beta");
    expect([...slugs].sort()).toEqual(files.filter((slug) => slug !== "self-hosted-beta"));
  });

  it("renders each guide from its versioned Markdown", async () => {
    for (const { slug } of OPERATOR_GUIDES) {
      const source = await repo(`docs/${slug}.md`);
      const title = source.split("\n")[0]?.replace(/^#\s+/, "") ?? "";
      const { document } = await readRoute(`/docs/${slug}/`);
      const text = normalizedVisibleText(document);
      expect(text).toContain(title);
      const firstHeading = source.match(/^## (.+)$/m)?.[1];
      if (firstHeading) expect(text).toContain(firstHeading.replace(/`/g, ""));
    }
  });

  it("keeps the three-tool walkthrough scoped and its examples tied to the incident fixture", async () => {
    const guide = await repo("docs/operator-quickstart.md");
    const fixture = JSON.parse(await repo("tests/fixtures/core-2.3.2/incident.json"));
    const parts = guide.split(/^## /m);
    const selection = (section: string) =>
      section.match(/^KOMODO_ENABLED_TOOLS=(.+)$/m)?.[1]?.split(",") ?? [];
    const triage = selection(parts.find((section) => section.startsWith("Discover and diagnose")) ?? "");
    const staging = selection(parts.find((section) => section.startsWith("Staging deployment")) ?? "");
    expect(triage).toEqual(["list_stacks", "get_stack", "stack_diagnose"]);
    expect(staging).toEqual(expect.arrayContaining([...triage, "deploy_stack", "get_update", "wait_for_update", "reconcile_operation"]));
    for (const name of staging) expect(TOOL_CATALOG.tools, name).toHaveProperty(name);
    for (const name of triage) expect(TOOL_CATALOG.tools[name]?.grantSets, name).toEqual([[]]);

    const calls = guide.split("\n").map((line) => line.trim())
      .filter((line) => line.startsWith('{"name"')).map((line) => JSON.parse(line));
    const args = Object.fromEntries(calls.map((call) => [call.name, call.arguments]));
    expect(triage).not.toContain("list_deployments");
    expect(args.list_deployments).toEqual({});
    expect(args.get_stack.id).toBe(fixture.stack.id);
    expect(args.stack_diagnose.id).toBe(args.get_stack.id);
    expect(args.deploy_stack.target.id).toBe(args.get_stack.id);
    expect(args.wait_for_update.id).toBe(fixture.update.id);
    expect(args.reconcile_operation.target.id).toBe(args.deploy_stack.target.id);
    expect(args.reconcile_operation.requested_scope).toEqual(args.deploy_stack.scope);
    expect(args.reconcile_operation.submission_window).toEqual({
      started_ts: fixture.update.start_ts,
      ended_ts: fixture.update.end_ts,
    });
  });

  it("finds every embedded repository section and rewrites its links", async () => {
    for (const section of REPOSITORY_SECTIONS) {
      const extracted = extractSection(await repo(section.file), section.heading, section.file, {
        stopAtSubheading: "stopAtSubheading" in section && section.stopAtSubheading,
      });
      expect(extracted.length).toBeGreaterThan(50);
      const rewritten = rewriteRepositoryLinks(extracted, section.file, repositoryRoot);
      expect(rewritten).not.toMatch(/\]\((?!https?:|\/|#)/);
    }
  });

  it("rejects links to missing repository paths", () => {
    expect(() => rewriteRepositoryLinks("[x](docs/missing.md)", "README.md", repositoryRoot)).toThrow(
      /missing repository path/,
    );
  });

  it("states versions and the license from Cargo metadata", async () => {
    expect(PROJECT_LICENSE).toBe("GPL-3.0-or-later");
    expect(await repo("LICENSE")).toContain("GNU GENERAL PUBLIC LICENSE");
    const { document, source } = await readRoute("/reference/");
    const text = normalizedVisibleText(document);
    expect(text).toContain(`Package version on main ${PROJECT_VERSION}`);
    expect(text).toContain(`Latest release ${RELEASE_TAG}`);
    expect(source).toContain(`href="${RELEASE_URL}"`);
    expect(text).toContain(`komodo_client ${KOMODO_CLIENT_VERSION}`);
  });

  it("distinguishes the client dependency from the tested Core and Periphery versions", async () => {
    const compatibility = normalizedVisibleText((await readRoute("/getting-started/compatibility/")).document);
    expect(compatibility).toContain(`komodo_client ${KOMODO_CLIENT_VERSION}`);
    expect(compatibility).toContain(`Komodo Core ${CORE_FIXTURE_VERSION}`);
    const faq = normalizedVisibleText((await readRoute("/guides/faq/")).document);
    expect(faq).toContain(`Komodo Core ${CORE_FIXTURE_VERSION} with Periphery ${CORE_FIXTURE_VERSION}`);
    const troubleshooting = normalizedVisibleText((await readRoute("/guides/troubleshooting/")).document);
    expect(troubleshooting).toContain(`komodo_client ${KOMODO_CLIENT_VERSION}`);
    expect(troubleshooting).toContain(`fixtures represent Komodo Core ${CORE_FIXTURE_VERSION}`);
  });
});

describe("visitor-facing output", () => {
  it("interpolates every build-time value", async () => {
    for (const route of PUBLIC_ROUTES) {
      const text = normalizedVisibleText((await readRoute(route)).document);
      // `${NAME}` is client substitution syntax shown deliberately; a bare `{NAME}` is a missed MDX expression.
      expect(text.match(/(?<!\$)\{[A-Z][A-Z0-9_]{2,}\}/g) ?? [], route).toEqual([]);
    }
  });

  it("contains no copied reference-project identity, claims, or license", async () => {
    for (const route of PUBLIC_ROUTES) {
      const { source } = await readRoute(route);
      expect(source, route).not.toMatch(/trello|simplelogin|atlassian|proton/i);
      expect(source, route).not.toMatch(/MIT License|MIT licensed/);
      expect(source, route).not.toMatch(/\bTested over\b/);
    }
  });

  it("introduces komodo-mcp as independent and makes stacks the first read", async () => {
    const text = normalizedVisibleText((await readRoute("/")).document);
    expect(text).toContain("not an official Komodo product");
    expect(text).toContain("A self-hosted Model Context Protocol (MCP) server for Komodo Core users.");
    expect(text).toContain("List Stacks, check server health, and diagnose failed rollouts from a server you run.");
    expect(text).toContain("Start by listing your stacks");
    expect(text).toContain("stack_diagnose");
  });

  it("takes GitHub readers and homepage visitors to the same complete guide", async () => {
    expect(await repo("README.md")).toContain("https://komodo-mcp.com/getting-started/");
    const home = anchorHrefs((await readRoute("/")).document);
    expect(home).toContain("/getting-started/");
    for (const anchor of ["docker-stdio", "docker-compose"]) {
      expect(home).toContain(`/getting-started/#${anchor}`);
    }
    const page = normalizedVisibleText((await readRoute("/getting-started/")).document);
    expect(page).toContain("tools/list");
    expect(page).toContain("list_stacks");
    expect(page).toContain("Authorization: Bearer");
    expect(page).toContain("up -d --wait komodo-mcp");
    expect(page).toContain("KOMODO_TRANSPORT=stdio");
  });
});
