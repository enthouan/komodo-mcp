import { CANONICAL_WEBSITE_URL, TOOL_CATALOG } from "../support/site.js";
import { assertNoPageOverflow, expect, gotoLoaded, test } from "./support.js";

test("Back and Forward restore filter choices, grouping each search into one step", async ({ page }) => {
  const original = "/reference/tools/?from=guide#built-in-tools";
  await gotoLoaded(page, original);
  const catalog = page.locator("[data-tool-catalog]");
  const search = catalog.getByRole("searchbox");
  const category = catalog.getByRole("combobox", { name: "Category" });
  const behavior = catalog.getByRole("combobox", { name: "Behavior" });
  const count = catalog.getByRole("status");
  const total = Object.keys(TOOL_CATALOG.tools).length;
  await search.focus();
  await search.pressSequentially("stack_diagnose");
  await search.press("Enter");
  await expect(page).toHaveURL(/from=guide&q=stack_diagnose#built-in-tools$/);
  await page.goBack();
  await expect(search).toHaveValue("");
  await expect(page).toHaveURL(original);
  await page.goForward();
  await expect(search).toHaveValue("stack_diagnose");
  await category.selectOption("stack");
  await behavior.selectOption("read");
  await expect(count).toHaveText(`1 of ${total} tools shown`);
  const selected = page.url();
  await expect(page.locator('link[rel="canonical"]')).toHaveAttribute("href", `${CANONICAL_WEBSITE_URL}reference/tools/`);
  await behavior.selectOption("write");
  await expect(count).toHaveText(`0 of ${total} tools shown`);
  await expect(catalog.getByText(/No tools match/)).toBeVisible();
  await catalog.getByRole("button", { name: "Reset" }).click();
  await expect(page).toHaveURL(original);
  await expect(count).toHaveText(`${total} of ${total} tools shown`);
  await page.goBack();
  await expect(behavior).toHaveValue("write");
  await expect(count).toHaveText(`0 of ${total} tools shown`);
  await page.goBack();
  await expect(page).toHaveURL(selected);
  await expect(behavior).toHaveValue("read");
  await expect(category).toHaveValue("stack");
  const link = catalog.getByRole("link", { name: "stack_diagnose", exact: true });
  await link.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/reference\/tools\/stack_diagnose\/$/);
  await page.goBack();
  await expect(page).toHaveURL(selected);
  await expect(link).toBeVisible();
  await expect(count).toHaveText(`1 of ${total} tools shown`);
});

test("mobile search is in the first viewport and behavior guidance opens by keyboard", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await gotoLoaded(page, "/reference/tools/");
  const summary = page.locator("details > summary").filter({ hasText: "How to read behavior labels and results" });
  const grants = page.getByRole("link", { name: "tool selection and grants" });
  await expect(grants).toBeHidden();
  await expect(page.getByRole("searchbox", { name: "Search tools" })).toBeInViewport({ ratio: 1 });
  await expect(page.getByRole("combobox", { name: "Category" })).toBeInViewport({ ratio: 1 });
  await summary.press("Enter");
  await expect(grants).toBeVisible();
  await expect(page.getByText(/Check the first outcome before retrying a write/)).toBeVisible();
  await assertNoPageOverflow(page, "mobile behavior guidance");
  await summary.press("Space");
  await expect(grants).toBeHidden();
});

test("mobile keyboard users can read a preview result and reach its effect summary", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await gotoLoaded(page, "/reference/tools/?category=tag&behavior=read#built-in-tools");
  const catalog = page.locator("[data-tool-catalog]");
  const search = catalog.getByRole("searchbox");
  await search.fill("preview_tag_delete");
  await page.keyboard.press("Tab");
  await expect(catalog.getByRole("combobox", { name: "Category" })).toBeFocused();
  const preview = catalog.locator('[data-tool-name="preview_tag_delete"]');
  await expect(preview).toContainText("Read only");
  await expect(preview).not.toContainText("Potentially destructive");
  await expect(preview).toContainText("preview ID");
  await assertNoPageOverflow(page, "mobile filtered catalog");
  await preview.getByRole("link").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText(/Repeating can create a new private review/)).toBeVisible();
  await assertNoPageOverflow(page, "mobile preview page");
});

test("the catalog contents link only to matching tool categories", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await gotoLoaded(page, "/reference/tools/?category=stack#built-in-tools");
  const toc = page.locator("starlight-toc");
  const stack = toc.getByRole("link", { name: "Stacks", exact: true });
  await expect(stack).toBeVisible();
  await expect(toc.getByRole("link", { name: "Deployments" })).toHaveCount(0);
  await stack.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#tool-group-stack")).toBeFocused();
  await expect(page).toHaveURL(/\?category=stack#tool-group-stack$/);
  await page.goBack();
  await expect(page).toHaveURL(/\?category=stack#built-in-tools$/);
  await page.goForward();
  await expect(page).toHaveURL(/\?category=stack#tool-group-stack$/);

  await page.getByRole("searchbox", { name: "Search tools" }).fill("no-such-catalog-tool");
  await expect(page.getByText(/no tools match/i)).toBeVisible();
  await expect(page.locator("main table")).toHaveCount(0);
  await expect(toc.getByRole("link")).toHaveCount(1);
  await expect(page).toHaveURL(/#built-in-tools$/);
});

test("legacy contract bookmarks open the matching section and preserve Back", async ({ page }) => {
  await gotoLoaded(page, "/guides/workflows/");
  await page.goto("/reference/tools/#response-fields-and-semantics");
  await expect(page).toHaveURL(/\/reference\/tool-contracts\/#response-fields-and-semantics$/);
  await expect(page.getByRole("heading", { name: "Response fields and semantics", exact: true })).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(/\/guides\/workflows\/$/);
});

test.describe("without JavaScript", () => {
  test.use({ javaScriptEnabled: false });

  test("input disclosures explain required children and selectors on cards and tool pages", async ({ page }) => {
    await page.goto("/reference/tools/");
    const card = (name: string) => page.locator(`[data-tool-name="${name}"]`);
    const create = card("apply_stack_create");
    const summary = create.locator("summary");
    await expect(summary).toHaveText("Inputs (3 required)");
    await expect(create.getByText("config.attachment", { exact: true })).toBeHidden();
    await summary.focus();
    await page.keyboard.press("Enter");
    await expect(create.getByText("config.source", { exact: true })).toBeVisible();
    await expect(create.getByText("config.attachment", { exact: true })).toBeVisible();

    const builder = card("apply_builder_create");
    await builder.locator("summary").click();
    await expect(builder.getByText("config.servers", { exact: true })).toBeVisible();
    await expect(builder.getByText("config.kind", { exact: true })).toBeVisible();

    const select = card("get_stack");
    await expect(select.locator("summary")).toHaveText("Inputs (choose 1 of 2)");
    await select.locator("summary").click();
    await expect(select.getByText("Supply exactly one of id or name.")).toBeVisible();
    await expect(card("list_stacks").locator("summary")).toHaveText("Inputs (2 optional)");

    await create.getByRole("link", { name: "apply_stack_create" }).click();
    await expect(page.getByText("config.attachment", { exact: true })).toBeVisible();
    await expect(page.locator('pre[aria-label="Input JSON Schema"]')).toBeHidden();
  });

  test("mobile category navigation and old section links work with native anchors", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/reference/tools/");
    const toc = page.locator("mobile-starlight-toc");
    await toc.locator("summary").click();
    const variables = toc.getByRole("link", { name: "Variables and secrets" });
    await variables.focus();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/#tool-group-variable$/);
    await expect(page.locator("#tool-group-variable")).toBeFocused();

    await page.goto("/reference/tools/#inventory-tools");
    const inventory = page.locator("a#inventory-tools");
    await expect(inventory).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/reference\/tool-contracts\/#inventory-tools$/);
    await expect(page.locator("main h2#inventory-tools")).toBeVisible();
  });
});
