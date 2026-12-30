import { COPY_FAILURE_MESSAGE, TOOL_CATALOG } from "../support/site.js";
import { expect, gotoLoaded, monitorBrowserProblems, test } from "./support.js";

test("homepage categories open the filtered catalog and its registered tool schemas", async ({ page }) => {
  await gotoLoaded(page, "/");
  const preview = page.locator("[data-catalog-preview]");
  const categories = ["stack", "deployment", "server", "build", "resource_sync"];
  await expect(preview).toContainText(`${Object.keys(TOOL_CATALOG.tools).length} tools`);
  await expect(preview.locator("[data-catalog-preview-row]")).toHaveCount(categories.length);
  for (const category of categories) {
    const row = preview.locator(`[data-category="${category}"]`);
    await expect(row.getByRole("link")).toHaveAttribute("href", `/reference/tools/?category=${category}#built-in-tools`);
  }

  const stackCount = Number(await preview.locator('[data-category="stack"] dd strong').innerText());
  await preview.getByRole("link", { name: "Stacks", exact: true }).click();
  const catalog = page.locator("[data-tool-catalog]");
  await expect(catalog.getByRole("combobox", { name: "Category" })).toHaveValue("stack");
  const toolLinks = catalog.locator("[data-tool-card]").getByRole("link");
  await expect(toolLinks).toHaveCount(stackCount);
  await expect(catalog.getByRole("status")).toContainText(`${stackCount} of ${Object.keys(TOOL_CATALOG.tools).length}`);

  await catalog.getByRole("searchbox", { name: "Search tools" }).fill("STACK DIAGNOSE");
  await catalog.getByRole("link", { name: "stack_diagnose", exact: true }).click();
  await expect(page).toHaveURL(/\/reference\/tools\/stack_diagnose\/$/);
  await page.getByText("Show input JSON Schema", { exact: true }).click();
  await expect(page.locator('pre[aria-label="Input JSON Schema"]')).toBeVisible();
});

test("search combines tool purpose and nested inputs with category and behavior", async ({ page }) => {
  await gotoLoaded(page, "/reference/tools/?q=source+gaps");
  const catalog = page.locator("[data-tool-catalog]");
  const search = catalog.getByRole("searchbox", { name: "Search tools" });
  const category = catalog.getByRole("combobox", { name: "Category" });
  const behavior = catalog.getByRole("combobox", { name: "Behavior" });
  const result = (name: string) => catalog.getByRole("link", { name, exact: true });
  await expect(search).toHaveValue("source gaps");
  await expect(result("stack_diagnose")).toBeVisible();
  await expect(result("get_variable")).toBeHidden();

  // ignore_services is nested inside StackPatch and absent from the apply tool's name and description.
  await search.fill("ignore_services");
  await category.selectOption("stack");
  await behavior.selectOption("write");
  await expect(result("apply_stack_create")).toBeVisible();
  const createInput = catalog.locator('[data-tool-name="apply_stack_create"] [data-nested-inputs]');
  const updateInput = catalog.locator('[data-tool-name="apply_stack_update"] [data-nested-inputs]');
  await expect(createInput).toContainText("config.ignore_services");
  await expect(updateInput).toContainText("patch.ignore_services");
  await expect(result("preview_stack_create")).toBeHidden();
  await expect(result("apply_stack_update")).toBeVisible();
  await expect(result("deploy_stack")).toBeHidden();
  await page.reload();
  await expect(search).toHaveValue("ignore_services");
  await expect(category).toHaveValue("stack");
  await expect(behavior).toHaveValue("write");
  await expect(result("apply_stack_create")).toBeVisible();

  await search.fill("patch.ignore_services");
  await expect(updateInput).toBeVisible();
  await expect(result("apply_stack_create")).toBeHidden();
  await category.selectOption("build");
  await expect(catalog.getByText(/no tools match/i)).toBeVisible();
  await expect(catalog.locator("[data-tool-card]").getByRole("link")).toHaveCount(0);
  await catalog.getByRole("button", { name: "Reset" }).click();
  await expect(search).toHaveValue("");
  await expect(updateInput).toBeHidden();
  await expect(catalog.locator("[data-tool-card]").getByRole("link")).toHaveCount(Object.keys(TOOL_CATALOG.tools).length);
  await expect(page).toHaveURL((url) => !["q", "category", "behavior"].some((key) => url.searchParams.has(key)));

  await behavior.selectOption("destructive");
  await expect(result("apply_tag_delete")).toBeVisible();
  await expect(result("apply_tag_create")).toBeHidden();
  await expect(result("preview_tag_delete")).toBeHidden();
  await behavior.selectOption("read");
  await expect(result("preview_tag_delete")).toBeVisible();
  await expect(result("apply_tag_delete")).toBeHidden();
});

test("keyboard search finds tool references and repository guides", async ({ page }) => {
  const problems = monitorBrowserProblems(page);
  await gotoLoaded(page, "/");
  await page.keyboard.press("Control+k");
  const input = page.locator(".pagefind-ui__search-input:visible").first();
  await expect(input).toBeFocused();
  await input.fill("stack_diagnose");
  await expect(page.locator('.pagefind-ui__result-link[href="/reference/tools/stack_diagnose/"]').first()).toBeVisible();
  const result = page.locator('.pagefind-ui__result-link[href^="/docs/diagnostics/"]:visible').first();
  const more = page.getByRole("button", { name: "Load more results" });
  while (!(await result.isVisible()) && await more.isVisible()) {
    await more.click();
  }
  await expect(result).toBeVisible();
  await result.click();
  await expect(page).toHaveURL(/\/docs\/diagnostics\//);
  await expect(page.getByRole("heading", { name: "Diagnostic tools", level: 1 })).toBeVisible();
  expect(problems).toEqual([]);
});

test("search button's accessible name includes its visible label and shortcut", async ({ page }) => {
  await gotoLoaded(page, "/getting-started/");
  const button = page.locator("button[data-open-modal]:visible").first();
  const keys = button.locator("kbd kbd");
  await expect(keys).toHaveCount(2);
  await expect(keys.first()).toBeVisible();
  await expect(button).toHaveAccessibleName(`Search ${(await keys.allInnerTexts()).join(" ")}`);
  await button.click();
  await expect(page.locator(".pagefind-ui__search-input:visible").first()).toBeFocused();
});

test("client tabs honor deep links and switch recipes", async ({ page }) => {
  await gotoLoaded(page, "/getting-started/clients/#claude-desktop");
  const selected = page.locator('[data-client-setups] [role="tab"][aria-selected="true"]');
  await expect(selected).toHaveText("Claude Desktop");
  await expect(selected).toHaveAttribute("data-client-icon", "claude");
  const panel = page.locator('[data-client-setups] [role="tabpanel"]:visible');
  await expect(panel).toContainText("claude_desktop_config.json");
  await expect(panel).toContainText("--env-file");

  await page.locator('[data-client-setups] [role="tab"]', { hasText: "VS Code" }).click();
  await expect(page.locator('[data-client-setups] [role="tabpanel"]:visible')).toContainText(
    "~/.copilot/mcp-config.json",
  );
  await page.keyboard.press("ArrowRight");
  await expect(selected).toHaveText("OpenCode");
  await expect(panel).toContainText("KOMODO_TRANSPORT=stdio");
  await panel.getByRole("link", { name: "Connect OpenCode over HTTP" }).click();
  await expect(page).toHaveURL(/#opencode-over-http$/);
  await expect(page.getByRole("heading", { name: "OpenCode over HTTP", exact: true })).toBeInViewport();
  const http = page.locator("main pre").filter({ hasText: "Bearer {env:KOMODO_MCP_BEARER}" });
  await expect(http).toHaveCount(1);
  expect(JSON.parse(await http.innerText()).mcp.servers.komodo).toEqual({
    type: "remote", url: "http://127.0.0.1:3000/mcp", oauth: false,
    headers: { Authorization: "Bearer {env:KOMODO_MCP_BEARER}" },
  });
});

test("the homepage guide reaches both installs and their first read", async ({ page }) => {
  for (const anchor of ["docker-stdio", "docker-compose"]) {
    await gotoLoaded(page, "/");
    await page.getByRole("link", { name: "Get started", exact: true }).click();
    await page.locator(`main p a[href="#${anchor}"]`).first().click();
    await expect(page).toHaveURL(new RegExp(`/getting-started/#${anchor}$`));
    await expect(page.locator(`h2#${anchor}`)).toBeInViewport();
    const start = page.locator(`h2#${anchor}`);
    await start.locator('xpath=following::p//a[@href="#verify-your-first-read"]').first().click();
    await expect(page).toHaveURL(/#verify-your-first-read$/);
    await expect(page.locator("main blockquote")).toContainText("Use list_stacks once with page 0 and page_size 1");
    await expect(page.locator("main")).toContainText("result.structuredContent.items");
  }
});

test("overflowing code blocks are keyboard scrollable", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await gotoLoaded(page, "/getting-started/stdio/");
  const overflowing = await page.locator(".expressive-code pre").evaluateAll((blocks) =>
    blocks.filter((block) => block.scrollWidth > block.clientWidth).map((block) => block.getAttribute("tabindex")),
  );
  expect(overflowing.length).toBeGreaterThan(0);
  expect(overflowing.every((value) => value === "0")).toBe(true);
});

test("code blocks copy their contents", async ({ page, context, browserName }) => {
  test.skip(browserName !== "chromium", "Clipboard permissions are Chromium-specific");
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await gotoLoaded(page, "/");
  const block = page.locator(".expressive-code").filter({ hasText: "Use list_stacks and do not change anything." });
  const copy = block.locator(".copy button");
  await expect(copy).toHaveAccessibleName(/copy/i);
  await copy.click();
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  expect(copied).toContain("Use list_stacks and do not change anything.");
});

test("copy failures are announced", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: {
        writeText: async () => {
          throw new DOMException("Clipboard write rejected", "NotAllowedError");
        },
      },
    });
    Object.defineProperty(Document.prototype, "execCommand", {
      configurable: true,
      value: () => false,
    });
  });
  await gotoLoaded(page, "/");
  await page.locator(".expressive-code").filter({ hasText: "Use list_stacks and do not change anything." }).locator(".copy button").click();
  await expect(page.getByText(COPY_FAILURE_MESSAGE).first()).toBeVisible();
});

test("tables in rendered repository guides are keyboard scrollable", async ({ page }) => {
  await gotoLoaded(page, "/docs/mock-stdio/");
  const table = page.locator("main table").first();
  await table.focus();
  await expect(table).toBeFocused();
  await expect(table).toHaveCSS("outline-style", "solid");
});

test.describe("reduced motion", () => {
  test.use({ reducedMotion: "reduce" });
  test("removes button and copy transitions", async ({ page }) => {
    await gotoLoaded(page, "/");
    await expect(page.locator(".sl-link-button.primary").first()).toHaveCSS("transition-duration", "0s");
  });
});

test.describe("without JavaScript", () => {
  test.use({ javaScriptEnabled: false });

  test("the catalog links every registered tool without JavaScript", async ({ page }) => {
    await page.goto("/reference/tools/");
    const catalog = page.locator("[data-tool-catalog]");
    await expect(catalog.getByRole("searchbox")).toHaveCount(0);
    const links = catalog.locator("[data-tool-card]").getByRole("link");
    const hrefs = await links.evaluateAll((anchors) => anchors.map((anchor) => anchor.getAttribute("href")).sort());
    expect(hrefs).toEqual(Object.keys(TOOL_CATALOG.tools).map((name) => `/reference/tools/${name}/`).sort());
    await catalog.getByRole("link", { name: "fleet_health", exact: true }).click();
    await expect(page.getByRole("heading", { name: "fleet_health", level: 1 })).toBeVisible();
  });

  test("client setup shows every recipe", async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 900 });
    await page.goto("/getting-started/clients/#opencode");
    await expect(page.getByRole("heading", { name: "OpenCode", exact: true })).toBeInViewport({ ratio: 1 });
    const setups = page.locator("[data-client-setups]");
    await expect(setups.locator(':scope > starlight-tabs[data-sync-key="mcp-client"]')).toBeHidden();
    const fallbacks = setups.locator('section[aria-labelledby^="no-script-"]');
    await expect(fallbacks).toHaveCount(5);
    for (const label of ["Codex", "Claude Code", "Claude Desktop", "VS Code", "OpenCode"]) {
      await expect(page.getByRole("heading", { level: 3, name: label, exact: true })).toBeVisible();
    }
    await expect(fallbacks.filter({ hasText: "VS Code" })).toContainText("~/.copilot/mcp-config.json");
    await fallbacks.getByRole("link", { name: "Connect VS Code over HTTP" }).click();
    await expect(page).toHaveURL(/#claude-code-and-vs-code-over-http$/);
    await expect(page.locator("main pre").filter({ hasText: "Bearer ${KOMODO_MCP_BEARER}" })).toBeVisible();
    await expect(page.locator("main pre").filter({ hasText: "bearer_token_env_var" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Claude Desktop over HTTPS", exact: true })).toBeVisible();
  });

  test("the repository link shows the star without a count", async ({ page }) => {
    await page.goto("/");
    const slot = page.locator("header [data-repository-navigation]:visible [data-repository-star-slot]");
    await expect(slot.locator("svg")).toBeVisible();
    await expect(slot.locator("[data-repository-star-value]")).toHaveText("");
  });

  test("installation paths and stdio instructions remain readable", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("link", { name: "Get started", exact: true }).click();
    for (const section of ["docker-stdio", "docker-compose", "verify-your-first-read"]) {
      await expect(page.locator(`h2#${section}`)).toBeVisible();
    }
    await expect(page.locator("main")).toContainText("list_stacks");
    await page.goto("/getting-started/stdio/");
    await expect(page.locator("main")).toContainText("KOMODO_API_SECRET");
  });
});
