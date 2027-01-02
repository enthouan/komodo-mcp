import catalog from "../../../docs/tool-catalog.json" with { type: "json" };

const toolCount = Object.keys(catalog.tools).length;

export const SOCIAL_IMAGE_ALT =
  `komodo-mcp — Operate Komodo from your MCP client. Self-hosted, read-only by default. ${toolCount} tools via stdio and Streamable HTTP.`;

export function socialImageHtml(template: string): string {
  const token = "{{TOOL_COUNT}}";
  if (!template.includes(token)) {
    throw new Error(`Missing ${token} in website/og-image.html`);
  }
  return template.replaceAll(token, String(toolCount));
}
