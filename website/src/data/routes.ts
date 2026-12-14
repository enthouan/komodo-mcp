import { OPERATOR_GUIDES } from "./operator-guides.js";

// Promote a repository guide without giving it a second label or URL.
function guide(slug: string) {
  const entry = OPERATOR_GUIDES.find((item) => item.slug === slug);
  if (!entry) throw new Error(`Unknown navigation guide: ${slug}`);
  return { slug: `docs/${entry.slug}`, label: entry.label };
}

export const PRIMARY_GROUPS = [
  {
    label: "Get started",
    items: [
      { slug: "getting-started", label: "Install and run" },
      { slug: "getting-started/komodo-credentials", label: "Komodo Core credentials" },
      { slug: "getting-started/clients", label: "Set up your MCP client" },
      { slug: "getting-started/compatibility", label: "Compatibility" },
      guide("stable-support"),
      guide("upgrade-v1"),
      guide("migrate-native"),
    ],
  },
  {
    label: "Guides",
    includeOperatorGuides: true,
    items: [
      { slug: "guides/how-it-works", label: "How it works" },
      { slug: "guides/workflows", label: "Workflows" },
      { slug: "guides/security", label: "Security & Data" },
      { slug: "guides/operations", label: "Operations" },
      { slug: "guides/troubleshooting", label: "Troubleshooting" },
      { slug: "guides/faq", label: "FAQ" },
    ],
  },
  {
    label: "Reference",
    items: [
      { slug: "reference", label: "Overview" },
      { slug: "reference/configuration", label: "Configuration" },
      { slug: "reference/tools", label: "Tool catalog" },
      { slug: "reference/tool-contracts", label: "Tool and error contracts" },
      guide("v0-9-0-api-coverage"),
      { slug: "getting-started/stdio", label: "Build from source" },
      { slug: "reference/contributing", label: "Contributing" },
      { slug: "reference/reporting-issues", label: "Reporting issues and support" },
      guide("maintenance"),
    ],
  },
];

export const PRIMARY_ROUTES = PRIMARY_GROUPS.flatMap(({ items }) => items);
