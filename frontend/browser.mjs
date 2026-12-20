import { chromium } from "playwright-core";
export async function browser() {
  return chromium.launch({
    executablePath: process.env.CAPTION_BROWSER,
    headless: true,
    args: ["--disable-background-networking", "--disable-component-update"],
  });
}
