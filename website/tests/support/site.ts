import { readFileSync } from "node:fs";
import { PRIMARY_ROUTES } from "../../src/data/routes.js";
import { OPERATOR_GUIDES, operatorGuideRoute } from "../../src/data/operator-guides.js";
import { type Catalog, toolPageId } from "../../src/data/tool-catalog.js";

export const CANONICAL_WEBSITE_URL = "https://komodo-mcp.com/";
export const CANONICAL_WEBSITE_ORIGIN = new URL(CANONICAL_WEBSITE_URL).origin;
export const FOOTER_ATTRIBUTION =
  "komodo-mcp is free software released under the GNU General Public License and maintained by Antoine Ménard.";
export const FOOTER_DISCLAIMER =
  "It is not an official Komodo product and is not affiliated with or endorsed by the Komodo project.";
export const COPY_FAILURE_MESSAGE = "Copy failed. Select the code and copy it manually.";
export const HERO_TITLE = "Operate Komodo from your MCP client.";
export const THEME_COLOR = "#047857";

export const PRIMARY_NAVIGATION = PRIMARY_ROUTES.map(({ label, slug }) => [label, `/${slug}/`] as const);
const WEBSITE_ROUTES = ["/", ...PRIMARY_NAVIGATION.map(([, path]) => path).filter((path) => !path.startsWith("/docs/"))];
const GUIDE_ROUTES = OPERATOR_GUIDES.map(({ slug }) => operatorGuideRoute(slug));

export const TOOL_CATALOG = JSON.parse(readFileSync(new URL("../../../docs/tool-catalog.json", import.meta.url), "utf8")) as Catalog;
export const TOOL_ROUTES = Object.keys(TOOL_CATALOG.tools).map((name) => `/${toolPageId(name)}/`);
export const SOCIAL_IMAGE_ALT =
  `komodo-mcp — ${HERO_TITLE} Self-hosted, read-only by default. ${TOOL_ROUTES.length} tools via stdio and Streamable HTTP.`;
export const DOCUMENT_ROUTES = [...WEBSITE_ROUTES, ...GUIDE_ROUTES, ...TOOL_ROUTES];
export const PUBLIC_ROUTES = [...DOCUMENT_ROUTES, "/404.html"];

export const RESPONSIVE_VIEWPORTS = [
  { name: "desktop-1440", width: 1440, height: 900 },
  { name: "tablet-820", width: 820, height: 1180 },
  { name: "mobile-360", width: 360, height: 780 },
] as const;

export const REPRESENTATIVE_ACCESSIBILITY_ROUTES = [
  "/",
  "/getting-started/",
  "/getting-started/clients/",
  "/getting-started/compatibility/",
  "/guides/how-it-works/",
  "/guides/troubleshooting/",
  "/reference/configuration/",
  "/reference/tools/",
  "/docs/diagnostics/",
  "/docs/mock-stdio/",
  "/docs/v0-9-0-api-coverage/",
  "/reference/tools/list_stacks/",
  "/404.html",
] as const;
