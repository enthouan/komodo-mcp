import type { Locator } from "@playwright/test";
import sharp from "sharp";
import { expect, gotoLoaded, test } from "./support.js";

async function expectPaintedIcon(card: Locator, state: string) {
  // The path crop excludes the SVG's colored badge and border.
  const glyph = card.locator(".title svg.icon path").first();
  const fill = await glyph.evaluate((path) => getComputedStyle(path).fill);
  const rgb = fill.match(/^rgb\((\d+), (\d+), (\d+)\)$/)?.slice(1).map(Number);
  if (!rgb) throw new Error(`Expected an RGB icon fill, got ${fill}`);

  const pixels = await sharp(await glyph.screenshot()).removeAlpha().raw().toBuffer();
  let ink = 0;
  for (let offset = 0; offset < pixels.length; offset += 3) {
    if (rgb.every((channel, i) => Math.abs(pixels.readUInt8(offset + i) - channel) <= 20)) ink++;
  }
  const title = await card.locator(".title").innerText();
  expect(ink, `${title} icon disappeared ${state}`).toBeGreaterThan(4);
}

for (const theme of ["light", "dark"] as const) {
  test(`homepage feature icons stay painted in the ${theme} theme`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: theme });
    await gotoLoaded(page, "/");
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    const cards = page.locator("main .card-grid").first().locator(":scope > .card");
    await expect(cards).toHaveCount(4);

    for (const card of await cards.all()) {
      await page.mouse.move(0, 0);
      await expectPaintedIcon(card, "at rest");
      await card.hover();
      await expectPaintedIcon(card, "on hover");
    }

    await page.mouse.move(0, 0);
    const catalogLink = cards.first().getByRole("link");
    await catalogLink.focus();
    await page.keyboard.press("Shift+Tab");
    await page.keyboard.press("Tab");
    await expect(cards.first().locator("a:focus-visible")).toBeFocused();
    await expectPaintedIcon(cards.first(), "with keyboard focus on the catalog link");
  });
}

test("reference cards link from the whole tile and the keyboard", async ({ page }) => {
  await gotoLoaded(page, "/");
  const cards = page.locator("main .card-grid").last().locator(":scope > .sl-link-card");
  const destinations = [
    ["Security & Data", "/guides/security/"],
    ["Configuration", "/reference/configuration/"],
    ["Troubleshooting", "/guides/troubleshooting/"],
    ["FAQ", "/guides/faq/"],
  ] as const;
  await expect(cards).toHaveCount(destinations.length);
  for (const [i, [title, href]] of destinations.entries()) {
    const card = cards.nth(i);
    await expect(card.getByRole("link", { name: title, exact: true })).toHaveAttribute("href", href);
    await expect(card.locator(".title svg")).toHaveCount(0);
    await expect(card.locator(":scope > svg.icon")).toBeVisible();
    // Hit the card's padding, outside the title and arrow.
    await card.click({ position: { x: 8, y: 8 } });
    await expect(page).toHaveURL((url) => url.pathname === href);
    await page.goBack();
  }

  await cards.first().getByRole("link").focus();
  await page.keyboard.press("Shift+Tab");
  for (const card of await cards.all()) {
    await page.keyboard.press("Tab");
    await expect(card.locator("a:focus-visible")).toBeFocused();
  }
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL((url) => url.pathname === "/guides/faq/");
});
