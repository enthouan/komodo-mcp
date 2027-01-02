import { existsSync } from "node:fs";
import { readdir, readFile } from "node:fs/promises";
import { parse } from "parse5";
import sharp from "sharp";
import { describe, expect, it } from "vitest";
import { CATALOG_CATEGORIES, CATALOG_ENTRIES } from "../../src/data/catalog-search.js";
import { DISCLAIMER } from "../../src/data/publication.js";
import { LICENSE_URL, REPOSITORY_URL } from "../../src/data/repository.js";
import { socialImageHtml } from "../../src/data/social-image.js";
import { standaloneSchema, toolPageId } from "../../src/data/tool-catalog.js";
import {
  CANONICAL_WEBSITE_ORIGIN,
  CANONICAL_WEBSITE_URL,
  DOCUMENT_ROUTES,
  FOOTER_ATTRIBUTION,
  FOOTER_DISCLAIMER,
  PUBLIC_ROUTES,
  SOCIAL_IMAGE_ALT,
  THEME_COLOR,
  TOOL_CATALOG,
  TOOL_ROUTES,
} from "../support/site.js";
import {
  anchorHrefs,
  attribute,
  elements,
  findByAttribute,
  findById,
  linkHref,
  metadataContent,
  normalizedText,
  readDist,
  readDistBuffer,
  readRoute,
  required,
  routeOutputPath,
  textContent,
} from "./html.js";

it("publishes every registered tool with its grants, effect hints and complete schemas", async () => {
  const index = await readRoute("/reference/tools/");
  const cards = findByAttribute(index.document, "li", "data-tool-card");
  const names = cards.map((card) => required(attribute(card, "data-tool-name"), "tool name"));
  // Compare lists, not sets: a duplicate card must fail even when every tool is present.
  expect([...names].sort()).toEqual(Object.keys(TOOL_CATALOG.tools).sort());
  for (const { name, behavior, result, repeat } of CATALOG_ENTRIES) {
    const tool = TOOL_CATALOG.tools[name]!;
    const route = `/${toolPageId(name)}/`;
    const card = required(cards[names.indexOf(name)], name);
    expect(anchorHrefs(card), name).toEqual([route]);
    expect(attribute(card, "data-behavior"), name).toBe(behavior);
    const purpose = tool.description.split(/(?<=[.!?])\s+/, 1)[0]!;
    expect(purpose.trim(), name).not.toBe("");
    expect(normalizedText(card), name).toContain(purpose);
    expect(normalizedText(card), name).toContain(result);
    const { document } = await readRoute(route);
    const text = normalizedText(document);
    expect(text, name).toContain(result);
    expect(text, name).toContain(repeat);
    for (const grant of tool.grantSets.flat()) expect(text, name).toContain(grant);
    for (const [hint, value] of Object.entries(tool.annotations)) {
      if (hint.endsWith("Hint")) expect(text, name).toContain(`${hint} — ${value}`);
    }
    for (const [label, key] of [["Input", tool.inputSchema], ["Output", tool.outputSchema]] as const) {
      const block = required(findByAttribute(document, "pre", "aria-label", `${label} JSON Schema`)[0], name);
      expect(JSON.parse(textContent(block)), name).toEqual(standaloneSchema(TOOL_CATALOG, key));
    }
    if (name === "execute_terminal") expect(text).toContain("omits outputSchema in discovery");
  }
});

it("separates discovery grants from the grants to apply a nonempty Build or Schedule update", async () => {
  for (const [name, guide] of [
    ["apply_build_update", "/docs/builds/#scope-and-minimum-permissions"],
    ["apply_schedule_update", "/docs/schedules/#preview-and-apply"],
  ] as const) {
    const { document } = await readRoute(`/${toolPageId(name)}/`);
    const text = normalizedText(document);
    expect(text).toContain("To expose this tool in tools/list, enable KOMODO_ALLOW_CONFIGURATION_EDIT=true.");
    expect(text).toContain("Applying a nonempty patch also requires KOMODO_ALLOW_OPERATE=true");
    expect(anchorHrefs(document)).toContain(guide);
  }
  const { document } = await readRoute("/reference/tools/list_stacks/");
  expect(normalizedText(document)).toContain("The default local grants allow this tool to appear in tools/list.");
  expect(normalizedText(document)).not.toContain("Applying a nonempty patch");
});

it("previews the actual category counts and tools on the homepage", async () => {
  const { document } = await readRoute("/");
  const preview = required(elements(document, (el) => attribute(el, "data-catalog-preview") !== undefined)[0], "homepage catalog preview");
  const rows = elements(preview, (el) => attribute(el, "data-catalog-preview-row") !== undefined);
  expect(rows).toHaveLength(5);
  expect(normalizedText(preview)).toContain(`Showing ${rows.length} of ${CATALOG_CATEGORIES.length} categories.`);
  for (const row of rows) {
    const category = required(attribute(row, "data-category"), "preview category");
    const names = CATALOG_ENTRIES.filter((tool) => tool.category === category).map((tool) => tool.name);
    const count = required(elements(row, (el) => el.tagName === "strong")[0], category);
    expect(normalizedText(count)).toBe(String(names.length));
    const samples = normalizedText(required(elements(row, (el) => el.tagName === "dd")[0], category)).match(/\b[a-z]+(?:_[a-z]+)+\b/g);
    expect(samples).toHaveLength(Math.min(4, names.length));
    for (const name of samples ?? []) expect(names).toContain(name);
    if (category === "stack") expect(samples).toContain("stack_diagnose");
    if (category === "resource_sync") expect(samples).toContain("review_resource_sync_pending");
  }
});

describe("production route contracts", () => {
  it("covers every HTML file discovered in the build exactly once", async () => {
    const files = await readdir(new URL("../../dist/", import.meta.url), { recursive: true });
    const built = files.filter((file) => file.endsWith(".html"))
      .map((file) => `/${file}`.replace(/\/index\.html$/, "/"));
    expect(built.sort()).toEqual([...PUBLIC_ROUTES].sort());
  });

  for (const route of PUBLIC_ROUTES) {
    it(`${route} is generated with the public shell and metadata`, async () => {
      const { document, source } = await readRoute(route);
      expect(elements(document, (element) => element.tagName === "main")).toHaveLength(1);
      expect(
        elements(document, (element) => element.tagName === "h1" && attribute(element, "id") === "_top"),
      ).toHaveLength(1);
      expect(source).not.toContain("Edit page");
      expect(normalizedText(document)).toContain(FOOTER_ATTRIBUTION);
      expect(normalizedText(document)).toContain(FOOTER_DISCLAIMER);

      const head = required(elements(document, (element) => element.tagName === "head")[0], "head");
      const touchIcons = findByAttribute(head, "link", "rel", "apple-touch-icon");
      expect(touchIcons).toHaveLength(1);
      expect(attribute(touchIcons[0]!, "href")).toBe("/apple-touch-icon.png");
      expect(attribute(touchIcons[0]!, "sizes")).toBe("180x180");

      const runtimeAssets = elements(document, (element) =>
        ["img", "script", "source"].includes(element.tagName),
      )
        .flatMap((element) => [attribute(element, "src"), attribute(element, "srcset")])
        .filter((value): value is string => value !== undefined);
      expect(runtimeAssets.filter((value) => /^https?:\/\//.test(value))).toEqual([]);

      if (route === "/404.html") return;

      const title = normalizedText(
        required(elements(document, (element) => element.tagName === "title")[0], "title"),
      );
      expect(title).toMatch(/^.+ — komodo-mcp$/);
      const [description] = metadataContent(document, "name", "description");
      expect(description?.length ?? 0).toBeGreaterThan(40);
      expect(metadataContent(document, "property", "og:description")).toEqual([description]);
      expect(metadataContent(document, "property", "og:title")).toEqual([title.replace(/ — komodo-mcp$/, "")]);

      const canonical = linkHref(document, "canonical");
      expect(canonical).toHaveLength(1);
      const canonicalUrl = new URL(canonical[0] ?? "http://invalid.invalid/");
      expect(canonicalUrl.origin).toBe(CANONICAL_WEBSITE_ORIGIN);
      expect(canonicalUrl.protocol).toBe("https:");
      expect(canonicalUrl.hostname).toBe("komodo-mcp.com");
      expect(canonicalUrl.pathname).toBe(route);
      expect(canonicalUrl.search + canonicalUrl.hash).toBe("");
      expect(metadataContent(document, "property", "og:url")).toEqual([canonicalUrl.href]);
      expect(metadataContent(document, "name", "robots")).toEqual(["index, follow"]);
    });
  }

  it("gives every document a unique title and description", async () => {
    const pages = await Promise.all(DOCUMENT_ROUTES.map((route) => readRoute(route)));
    const titles = pages.map(({ document }) =>
      normalizedText(required(elements(document, (element) => element.tagName === "title")[0], "title")),
    );
    const descriptions = pages.map(({ document }) => metadataContent(document, "name", "description")[0]);
    expect(new Set(titles).size).toBe(titles.length);
    expect(new Set(descriptions).size).toBe(descriptions.length);
  });

  it("keeps the generated 404 out of search and canonical indexing", async () => {
    const { document } = await readRoute("/404.html");
    expect(metadataContent(document, "name", "robots")).toEqual(["noindex, nofollow"]);
    expect(linkHref(document, "canonical")).toEqual([]);
    expect(metadataContent(document, "property", "og:url")).toEqual([]);
    expect(anchorHrefs(document)).toContain("/");
  });
});

describe("internal links and fragments", () => {
  const routes = new Map<string, { hrefs: string[]; ids: Set<string> }>();
  async function linksAndIds(route: string) {
    const cached = routes.get(route);
    if (cached) return cached;
    const { document } = await readRoute(route);
    const found = {
      hrefs: anchorHrefs(document),
      ids: new Set(elements(document, (element) => attribute(element, "id") !== undefined)
        .map((element) => attribute(element, "id") ?? "")),
    };
    routes.set(route, found);
    return found;
  }

  it("resolves every internal link and fragment in the artifact", async () => {
    const problems: string[] = [];
    const checked = new Set<string>();
    for (const route of PUBLIC_ROUTES) {
      for (const href of (await linksAndIds(route)).hrefs) {
        const url = new URL(href, new URL(route, CANONICAL_WEBSITE_URL));
        if (url.origin !== CANONICAL_WEBSITE_ORIGIN) continue;
        // Every repeated navigation link resolves to the same static target.
        const key = url.pathname + url.hash;
        if (checked.has(key)) continue;
        checked.add(key);
        const target = url.pathname;
        if (!/\/$|\.html$/.test(target)) {
          if (!existsSync(new URL(`../../dist${target}`, import.meta.url))) {
            problems.push(`${route} → ${href} (missing asset)`);
          }
          continue;
        }
        if (!existsSync(routeOutputPath(target))) {
          problems.push(`${route} → ${href} (missing page)`);
          continue;
        }
        const fragment = decodeURIComponent(url.hash.slice(1));
        if (fragment && !(await linksAndIds(target)).ids.has(fragment)) {
          problems.push(`${route} → ${href} (missing fragment)`);
        }
      }
    }
    expect(problems).toEqual([]);
  });

  it("retains bookmarks from published releases and earlier guide headings", async () => {
    const bookmarks = {
      "/getting-started/compatibility/": ["mcp-clients", "mcp-protocol", "komodo-core", "platforms"],
      "/getting-started/clients/": ["client-recipes", "native-stdio", "docker-stdio", "streamable-http"],
      "/docs/v0-9-0-compatibility/": ["earlier-releases-and-client-setup-evidence"],
      "/docs/distribution/": ["historical-native-packages", "verify-and-install"],
      "/reference/configuration/": ["select-individual-tools", "startup-diagnostics-and-hidden-tools"],
      "/docs/mock-stdio/": ["troubleshooting"],
    };
    for (const [route, fragments] of Object.entries(bookmarks)) {
      const { document } = await readRoute(route);
      for (const fragment of fragments) expect(findById(document, fragment), route).toHaveLength(1);
    }
  });

  it("links the maintainer's GitHub resources only inside the komodo-mcp repository", async () => {
    const githubLinks = new Set<string>();
    for (const route of PUBLIC_ROUTES) {
      for (const href of (await linksAndIds(route)).hrefs) {
        if (href.startsWith("https://github.com/")) githubLinks.add(href);
      }
    }
    for (const href of githubLinks) {
      if (href.startsWith("https://github.com/enthouan/")) {
        expect(href.startsWith(`${REPOSITORY_URL}/`) || href === REPOSITORY_URL, href).toBe(true);
      }
    }
    expect(githubLinks.has(LICENSE_URL)).toBe(true);
    expect([...githubLinks].some((href) => href.startsWith(`${REPOSITORY_URL}/releases/tag/v`))).toBe(true);
  });
});

describe("SEO and machine-readable publication output", () => {
  it("emits homepage social metadata and WebSite JSON-LD", async () => {
    const { document } = await readRoute("/");
    expect(metadataContent(document, "name", "theme-color")).toEqual([THEME_COLOR]);
    expect(metadataContent(document, "property", "og:type")).toEqual(["website"]);
    expect(metadataContent(document, "property", "og:image")).toEqual([`${CANONICAL_WEBSITE_URL}social-card.png`]);
    expect(metadataContent(document, "name", "twitter:image")).toEqual([`${CANONICAL_WEBSITE_URL}social-card.png`]);
    expect(metadataContent(document, "name", "twitter:card")).toEqual(["summary_large_image"]);
    expect(metadataContent(document, "property", "og:image:width")).toEqual(["1200"]);
    expect(metadataContent(document, "property", "og:image:height")).toEqual(["630"]);
    expect(metadataContent(document, "property", "og:image:alt")).toEqual([SOCIAL_IMAGE_ALT]);
    expect(metadataContent(document, "name", "twitter:image:alt")).toEqual([SOCIAL_IMAGE_ALT]);

    const structuredData = findByAttribute(document, "script", "type", "application/ld+json");
    expect(structuredData).toHaveLength(1);
    const schema = JSON.parse(normalizedText(required(structuredData[0], "homepage JSON-LD")));
    expect(schema).toMatchObject({
      "@context": "https://schema.org",
      "@type": "WebSite",
      name: "komodo-mcp",
      url: CANONICAL_WEBSITE_URL,
    });
  });

  it("keeps document pages as articles without JSON-LD", async () => {
    const { document } = await readRoute("/getting-started/");
    expect(metadataContent(document, "property", "og:type")).toEqual(["article"]);
    expect(findByAttribute(document, "script", "type", "application/ld+json")).toHaveLength(0);
  });

  it("ships the generated 1200 × 630 social image", async () => {
    const image = await readDistBuffer("social-card.png");
    expect(image.subarray(1, 4).toString()).toBe("PNG");
    expect(image.readUInt32BE(16)).toBe(1200);
    expect(image.readUInt32BE(20)).toBe(630);
    const template = await readFile(new URL("../../og-image.html", import.meta.url), "utf8");
    expect(template).toContain("--og-accent: #047857;");
    expect(template).toContain("komodo-mcp");
    expect(template).not.toMatch(/trello|simplelogin|#0052cc/i);
    const card = parse(socialImageHtml(template));
    const proof = required(findByAttribute(card, "div", "class", "proof")[0], "social card footer");
    expect(normalizedText(proof)).toBe(`${TOOL_ROUTES.length} tools • stdio • Streamable HTTP`);
  });

  it("publishes robots, sitemap, and llms.txt from canonical routes", async () => {
    const robots = await readDist("robots.txt");
    const sitemapIndex = await readDist("sitemap-index.xml");
    const sitemap = await readDist("sitemap-0.xml");
    const llms = await readDist("llms.txt");

    expect(robots.trim().split("\n").filter(Boolean)).toEqual([
      "User-agent: *", "Allow: /", `Sitemap: ${CANONICAL_WEBSITE_URL}sitemap-index.xml`,
    ]);
    const locations = (xml: string) => [...xml.matchAll(/<loc>([^<]+)<\/loc>/g)].map((match) => match[1]!);
    expect(locations(sitemapIndex)).toEqual([`${CANONICAL_WEBSITE_URL}sitemap-0.xml`]);
    const canonical = DOCUMENT_ROUTES.map((route) => new URL(route, CANONICAL_WEBSITE_URL).href).sort();
    expect(locations(sitemap).sort()).toEqual(canonical);

    expect(llms).toContain("# komodo-mcp");
    expect(llms).toContain(`\n${DISCLAIMER}\n`);
    expect(llms).toContain(`- [GitHub repository](${REPOSITORY_URL})`);
    const documentation = llms.split("## Documentation")[1]?.split("## Source")[0] ?? "";
    const links = [...documentation.matchAll(/\]\(([^)]+)\)/g)].map((match) => match[1]!);
    expect(links.sort()).toEqual(canonical);
    expect(llms).not.toMatch(/\]\(\//);
    expect(llms).not.toContain("undefined");
    expect(llms).not.toContain("404");
    expect(llms).not.toContain("/docs/self-hosted-beta");
    const search = JSON.parse(await readDist("pagefind/pagefind-entry.json"));
    expect(search.languages.en.page_count).toBe(DOCUMENT_ROUTES.length);
  });
});

describe("Cloudflare-static publication contracts", () => {
  it("copies security headers and never publishes a global noindex rule", async () => {
    const headers = (await readDist("_headers")).trim();
    expect(headers).toBe(
      [
        "/*",
        "  X-Content-Type-Options: nosniff",
        "  Referrer-Policy: strict-origin-when-cross-origin",
        "  X-Frame-Options: DENY",
        "  Permissions-Policy: camera=(), geolocation=(), microphone=(), payment=(), usb=()",
      ].join("\n"),
    );
    expect(headers).not.toMatch(/X-Robots-Tag/i);
  });

  it("redirects the retired installation route to the current guide and preserves its anchors", async () => {
    const retired = "/docs/self-hosted-beta";
    expect((await readDist("_redirects")).trim().split(/\r?\n/)).toEqual([
      `${retired} /getting-started/ 301`,
      `${retired}/ /getting-started/ 301`,
    ]);
    expect(existsSync(routeOutputPath(`${retired}/`))).toBe(false);
    const { document } = await readRoute("/getting-started/");
    for (const fragment of ["native-stdio", "docker-compose"]) {
      expect(findById(document, fragment)).toHaveLength(1);
    }
  });
});

describe("production asset safety", () => {
  it("ships a 180 × 180 PNG with transparency for the iPhone Home Screen", async () => {
    const icon = sharp(await readDistBuffer("apple-touch-icon.png"));
    expect(await icon.metadata()).toMatchObject({ format: "png", width: 180, height: 180 });
    expect((await icon.stats()).isOpaque).toBe(false);
  });

  it("ships the local project mark and accessible request-flow diagram", async () => {
    const favicon = await readDist("favicon.svg");
    expect(favicon).toContain("komodo-mcp stacked-status mark");
    expect(favicon).toContain("#047857");
    expect(favicon).not.toMatch(/<script|href=["']https?:/i);

    const flow = await readDist("request-flow.svg");
    for (const marker of [
      "How a komodo-mcp tool call travels",
      "holds Core API key + secret",
      "Komodo Core remains the source of truth",
      "@media (prefers-color-scheme: dark)",
    ]) {
      expect(flow).toContain(marker);
    }
  });

  it("generates local Font Awesome client masks with attribution", async () => {
    const css = await readDist("client-icons.css");
    expect(css).toContain("Font Awesome Free 7.3.1");
    expect(css).toContain("https://fontawesome.com/license/free");
    expect(css).not.toMatch(/url\(["']?https?:/);
    for (const name of ["claude", "inspector", "openai", "opencode", "requirements", "vscode"]) {
      expect(css).toContain(`--client-icon-${name}:`);
    }
  });

  it("leaves analytics injection to the host and keeps credentials out of the generated pages", async () => {
    const sources = await Promise.all(PUBLIC_ROUTES.map((route) => readRoute(route)));
    const combined = sources.map(({ source }) => source).join("\n");
    const bundledScripts = sources.flatMap(({ document }) =>
      elements(document, (element) => element.tagName === "script")
        .map((script) => [attribute(script, "src"), normalizedText(script)].join(" ")),
    );
    expect(bundledScripts.join("\n")).not.toMatch(
      /googletagmanager|google-analytics|plausible\.io|posthog|segment\.com|mixpanel|hotjar|cloudflareinsights/i,
    );
    expect(combined).not.toMatch(/KOMODO_API_(?:KEY|SECRET)[^<\n]{0,8}=\s*[A-Za-z0-9]{24,}/);
    for (const route of DOCUMENT_ROUTES) {
      expect(findById((await readRoute(route)).document, "_top")).toHaveLength(1);
    }
  });
});
