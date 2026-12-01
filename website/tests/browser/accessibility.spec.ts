import { REPRESENTATIVE_ACCESSIBILITY_ROUTES } from "../support/site.js";
import {
  assertHeadingAndLandmarkBasics,
  assertNoSeriousAccessibilityViolations,
  expect,
  gotoLoaded,
  test,
} from "./support.js";

for (const theme of ["light", "dark"] as const) {
  test.describe(`${theme} theme`, () => {
    test.use({ colorScheme: theme });
    for (const route of REPRESENTATIVE_ACCESSIBILITY_ROUTES) {
      test(`${route} has no serious accessibility violations`, async ({ page }) => {
        await gotoLoaded(page, route);
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        if (route !== "/404.html") await assertHeadingAndLandmarkBasics(page, route);
        await assertNoSeriousAccessibilityViolations(page, `${route} (${theme})`);
      });
    }
  });
}

test("keyboard users can skip to content and see focus", async ({ page }) => {
  await gotoLoaded(page, "/getting-started/");
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: /skip to content/i });
  await expect(skip).toBeFocused();
  await page.keyboard.press("Tab");
  const focused = page.locator(":focus-visible");
  await expect(focused).toHaveCount(1);
  await expect(focused).toHaveCSS("outline-width", "3px");
});

test("homepage cards and callouts fit a phone with doubled text", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 740 });
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Page.setFontSizes", { fontSizes: { standard: 32, fixed: 30 } });
  await gotoLoaded(page, "/");
  await expect(page.locator("html")).toHaveCSS("font-size", "32px");
  const widths = await page.evaluate(() => ({
    full: document.documentElement.scrollWidth,
    viewport: document.documentElement.clientWidth,
  }));
  expect(widths.full).toBeLessThanOrEqual(widths.viewport);
  const titles = page.locator("main .card .title, main .starlight-aside__title");
  for (const title of await titles.all()) {
    expect(await title.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  }
});

for (const width of [320, 640]) {
  test(`keyboard-selected client tabs stay fully visible with enlarged text at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 450 });
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Page.setFontSizes", { fontSizes: { standard: 32, fixed: 30 } });
    await gotoLoaded(page, "/getting-started/clients/#opencode");
    await expect(page.locator("html")).toHaveCSS("font-size", "32px");
    const tabs = page.locator("[data-client-setups]").getByRole("tab");
    const linkedTab = page.getByRole("tab", { name: "OpenCode", exact: true });
    await expect(linkedTab).toHaveAttribute("aria-selected", "true");
    await expect(linkedTab).toBeInViewport({ ratio: 1 });
    const fragment = linkedTab.locator("#opencode");
    await expect(fragment).toHaveCount(1);
    expect(await fragment.boundingBox()).toEqual(await linkedTab.boundingBox());
    await linkedTab.focus();
    await page.keyboard.press("Home");
    for (const [index, tab] of (await tabs.all()).entries()) {
      if (index > 0) await page.keyboard.press("ArrowRight");
      await expect(tab).toBeFocused();
      await expect(tab).toHaveAttribute("aria-selected", "true");
      await expect(tab).toBeInViewport({ ratio: 1 });
    }
  });
}

test("installation choices are named and keyboard navigable", async ({ page }) => {
  await gotoLoaded(page, "/getting-started/");
  const stdio = page.locator('main p a[href="#docker-stdio"]').first();
  await stdio.focus();
  await page.keyboard.press("Tab");
  await expect(page.locator('main p a[href="#docker-compose"]').first()).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#docker-compose$/);
});
