import { expect, gotoLoaded, test } from "./support.js";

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
