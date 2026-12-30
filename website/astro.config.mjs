import { URL } from "node:url";
import { unified } from "@astrojs/markdown-remark";
import starlight from "@astrojs/starlight";
import { defineConfig } from "astro/config";
import { OPERATOR_GUIDE_GROUPS } from "./src/data/operator-guides.js";
import { CANONICAL_WEBSITE_URL, checkPagesPublication } from "./src/data/publication.js";
import { PRIMARY_GROUPS, PRIMARY_ROUTES } from "./src/data/routes.js";
import { REPOSITORY_URL } from "./src/data/repository.js";

checkPagesPublication(process.env);

const THEME_COLOR = "#047857";
const SOCIAL_IMAGE_ALT = "komodo-mcp — independent, self-hosted Rust MCP server for Komodo";
const socialImageUrl = new URL("social-card.png", CANONICAL_WEBSITE_URL).href;
/** @type {Array<{ tag: "meta"; attrs: Record<string, string> }>} */
const socialImageHead = [
  { tag: "meta", attrs: { property: "og:image", content: socialImageUrl } },
  { tag: "meta", attrs: { property: "og:image:alt", content: SOCIAL_IMAGE_ALT } },
  { tag: "meta", attrs: { property: "og:image:type", content: "image/png" } },
  { tag: "meta", attrs: { property: "og:image:width", content: "1200" } },
  { tag: "meta", attrs: { property: "og:image:height", content: "630" } },
  { tag: "meta", attrs: { name: "twitter:image", content: socialImageUrl } },
  { tag: "meta", attrs: { name: "twitter:image:alt", content: SOCIAL_IMAGE_ALT } },
];

function makeScrollableTablesKeyboardAccessible() {
  return (tree) => {
    const visit = (node) => {
      if (!node || typeof node !== "object") return;
      if (node.type === "element" && node.tagName === "table") {
        node.properties ??= {};
        node.properties.tabIndex = 0;
      }
      if (Array.isArray(node.children)) {
        for (const child of node.children) visit(child);
      }
    };
    visit(tree);
  };
}

const primarySlugs = new Set(PRIMARY_ROUTES.map(({ slug }) => slug));
const operatorGuideSidebar = OPERATOR_GUIDE_GROUPS
  .filter(({ label }) => label !== "Project")
  .map(({ label, guides }) => ({
    label,
    collapsed: true,
    items: guides
      .map(({ slug, label }) => ({ slug: `docs/${slug}`, label }))
      .filter(({ slug }) => !primarySlugs.has(slug)),
  }))
  .filter(({ items }) => items.length > 0);

export default defineConfig({
  output: "static",
  // Preserve component selector specificity used before Starlight 0.43.
  scopedStyleStrategy: "where",
  site: CANONICAL_WEBSITE_URL,
  trailingSlash: "always",
  markdown: {
    processor: unified({
      rehypePlugins: [makeScrollableTablesKeyboardAccessible],
    }),
  },
  integrations: [
    starlight({
      title: "komodo-mcp",
      titleDelimiter: "—",
      description:
        "Documentation for komodo-mcp, an independent, self-hosted Rust Model Context Protocol server for Komodo.",
      favicon: "/favicon.svg",
      logo: {
        src: "./public/favicon.svg",
        alt: "",
        replacesTitle: false,
      },
      head: [
        {
          tag: "link",
          attrs: { rel: "apple-touch-icon", sizes: "180x180", href: "/apple-touch-icon.png" },
        },
        { tag: "link", attrs: { rel: "stylesheet", href: "/client-icons.css" } },
        { tag: "meta", attrs: { name: "robots", content: "index, follow" } },
        { tag: "meta", attrs: { name: "theme-color", content: THEME_COLOR } },
        { tag: "meta", attrs: { name: "twitter:card", content: "summary_large_image" } },
        ...socialImageHead,
      ],
      customCss: ["./src/styles/custom.css"],
      routeMiddleware: "./src/starlightRouteData.ts",
      components: {
        Footer: "./src/components/Footer.astro",
        SocialIcons: "./src/components/RepositorySocialLink.astro",
      },
      social: [
        {
          icon: "github",
          label: "komodo-mcp source repository",
          href: REPOSITORY_URL,
        },
      ],
      sidebar: PRIMARY_GROUPS.map(({ label, items, includeOperatorGuides }) => ({
        label,
        items: includeOperatorGuides
          ? [...items, { label: "Operator guides", collapsed: true, items: operatorGuideSidebar }]
          : items,
      })),
      lastUpdated: true,
      pagination: true,
      pagefind: true,
      credits: false,
    }),
  ],
});
