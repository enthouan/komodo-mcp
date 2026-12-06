import { INSTALL_IMAGE, STDIO_RUN_ARGS } from "./install.js";

export type ClientKey = "codex" | "claude-code" | "claude-desktop" | "vscode" | "opencode";
export type ClientIcon = "openai" | "claude" | "vscode" | "opencode";
export type RecipeLanguage = "json" | "jsonc" | "toml";

export interface ClientSetup {
  key: ClientKey;
  icon: ClientIcon;
  label: string;
  description: string;
  configLocation: string;
  configTitle: string;
  httpSection: string;
  language: RecipeLanguage;
  code: string;
  reload: string;
  secretNote: string;
  docsLabel: string;
  docsUrl: string;
  /** Date the configuration syntax was last compared with the client's documentation. */
  reviewed: string;
}

export const DOCKER_ENV_FILE_PLACEHOLDER = "/absolute/path/to/komodo.env";

export const STARTER_ENV_FILE = `KOMODO_ADDRESS=https://core.example.test
KOMODO_API_KEY=<scoped Core key>
KOMODO_API_SECRET=<scoped Core secret>
KOMODO_ENABLED_TOOLS=list_stacks,get_stack,stack_diagnose
KOMODO_ALLOW_OPERATE=false
KOMODO_ALLOW_CONFIGURATION_EDIT=false
KOMODO_ALLOW_PRUNE=false
KOMODO_ALLOW_TERMINAL=false`;

export const DOCKER_STDIO_ARGS = [
  ...STDIO_RUN_ARGS,
  "--env-file", DOCKER_ENV_FILE_PLACEHOLDER, "--env", "KOMODO_TRANSPORT=stdio", INSTALL_IMAGE,
];

export const STDIO_SHELL_COMMAND = `docker ${STDIO_RUN_ARGS.join(" ")} --env-file "$PWD/komodo.env" --env KOMODO_TRANSPORT=stdio ${INSTALL_IMAGE}`;

function dockerClientConfig(entry: Record<string, unknown>) {
  return JSON.stringify({ mcpServers: { komodo: entry } }, null, 2);
}

export const PORTABLE_STDIO_CONFIG = dockerClientConfig({
  type: "stdio", command: "docker", args: DOCKER_STDIO_ARGS,
});

export const VERIFY_PROMPT =
  "Use list_stacks once with page 0 and page_size 1. Show me the Stack’s name and state. Do not change anything.";

export const VERIFY_EXPECTED =
  "Approve the single list_stacks call. Expect up to one Stack that your Core account can read. Check its name and state against Core. An empty list is a successful read when the account has no visible Stacks.";

/** Example first page using the inventory in the repository’s synthetic mock Core. */
export const VERIFY_EXAMPLE = `{
  "items": [
    {
      "id": "000000000000000000000002",
      "name": "alpha-web",
      "template": false,
      "state": "running",
      "target": {
        "kind": "server",
        "id": "000000000000000000000001",
        "name": "fixture-server"
      },
      "service_count": 2
    }
  ],
  "page": 0,
  "page_size": 1,
  "has_more": true,
  "next_page": 1
}`;

// Claude Code and the VS Code Copilot harness both accept this portable HTTP configuration.
export const PORTABLE_HTTP_CONFIG = `{
  "mcpServers": {
    "komodo": {
      "type": "http",
      "url": "http://127.0.0.1:3000/mcp",
      "headers": {"Authorization": "Bearer \${KOMODO_MCP_BEARER}"}
    }
  }
}`;

const REVIEWED = "2026-12-01";
const PRIVATE_ENV_NOTE = "Keep komodo.env readable only by your user. The client configuration contains its absolute path and the pinned image reference.";

export const CLIENT_SETUPS = [
  {
    key: "codex",
    icon: "openai",
    label: "Codex",
    description: "Codex launches Docker as a local stdio MCP server. Put the image and the path to your private environment file in the arguments array.",
    configLocation: "Add this table to ~/.codex/config.toml (or .codex/config.toml in a trusted project).",
    configTitle: "~/.codex/config.toml",
    httpSection: "codex-over-http",
    language: "toml",
    code: `[mcp_servers.komodo]
command = "docker"
args = ${JSON.stringify(DOCKER_STDIO_ARGS, null, 2)}`,
    reload: "Start a new Codex session and run codex mcp list or /mcp to check the connection.",
    secretNote: PRIVATE_ENV_NOTE,
    docsLabel: "Codex MCP documentation",
    docsUrl: "https://learn.chatgpt.com/docs/extend/mcp",
    reviewed: REVIEWED,
  },
  {
    key: "claude-code",
    icon: "claude",
    label: "Claude Code",
    description: "Claude Code launches the container from a project-scoped .mcp.json.",
    configLocation: "Add this entry to .mcp.json at the project root. Claude Code asks you to approve project-scoped servers.",
    configTitle: ".mcp.json",
    httpSection: "claude-code-and-vs-code-over-http",
    language: "json",
    code: PORTABLE_STDIO_CONFIG,
    reload: "Start a new Claude Code session, approve the project server and open /mcp.",
    secretNote: PRIVATE_ENV_NOTE,
    docsLabel: "Claude Code MCP documentation",
    docsUrl: "https://code.claude.com/docs/en/mcp",
    reviewed: REVIEWED,
  },
  {
    key: "claude-desktop",
    icon: "claude",
    label: "Claude Desktop",
    description: "Claude Desktop starts Docker as a local server. Docker must be running when the desktop app opens.",
    configLocation: "Open Settings → Developer → Edit Config and add this entry to claude_desktop_config.json.",
    configTitle: "claude_desktop_config.json",
    httpSection: "claude-desktop-over-https",
    language: "json",
    code: dockerClientConfig({ command: "docker", args: DOCKER_STDIO_ARGS }),
    reload: "Fully quit and reopen Claude Desktop, then open Connectors → Manage connectors and select komodo. Desktop writes server diagnostics to mcp-server-komodo.log.",
    secretNote: PRIVATE_ENV_NOTE,
    docsLabel: "MCP local-server guide",
    docsUrl: "https://modelcontextprotocol.io/docs/develop/connect-local-servers",
    reviewed: REVIEWED,
  },
  {
    key: "vscode",
    icon: "vscode",
    label: "VS Code",
    description: "VS Code’s Copilot harness accepts the portable stdio configuration below.",
    configLocation: "Add this entry to ~/.copilot/mcp-config.json ($COPILOT_HOME/mcp-config.json when set), or use MCP: Add Server → Global → Copilot Global.",
    configTitle: "~/.copilot/mcp-config.json",
    httpSection: "claude-code-and-vs-code-over-http",
    language: "json",
    code: PORTABLE_STDIO_CONFIG,
    reload: "Run MCP: List Servers, select komodo and start it. Verify the connection from a chat.",
    secretNote: PRIVATE_ENV_NOTE,
    docsLabel: "VS Code MCP configuration reference",
    docsUrl: "https://code.visualstudio.com/docs/agents/reference/mcp-configuration",
    reviewed: REVIEWED,
  },
  {
    key: "opencode",
    icon: "opencode",
    label: "OpenCode",
    description: "OpenCode puts the Docker command and its arguments together in one array.",
    configLocation: "Add this entry to the project’s opencode.jsonc, or use opencode mcp add --global for every project.",
    configTitle: "opencode.jsonc",
    httpSection: "opencode-over-http",
    language: "jsonc",
    code: JSON.stringify({
      $schema: "https://opencode.ai/config.json",
      mcp: { servers: { komodo: { type: "local", command: ["docker", ...DOCKER_STDIO_ARGS] } } },
    }, null, 2),
    reload: "Restart OpenCode and run opencode mcp list to check the connection.",
    secretNote: PRIVATE_ENV_NOTE,
    docsLabel: "OpenCode MCP server documentation",
    docsUrl: "https://opencode.ai/docs/mcp-servers/",
    reviewed: REVIEWED,
  },
] as const satisfies readonly ClientSetup[];
