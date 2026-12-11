import fs from "node:fs/promises";
import readline from "node:readline/promises";
import { stdin as input, stdout as output } from "node:process";
import { chromium } from "@playwright/test";
import {
  authProfilePaths,
  getReadyAuthProfile,
  markAuthProfileReady,
  saveAuthCookies,
} from "../src/authProfile.js";
import { normalizeTargetUrl } from "../src/targetUrl.js";

const targetArg = process.argv[2];
const channel = process.argv.includes("--chromium") ? "chromium" : "chrome";

if (!targetArg || !input.isTTY) {
  console.error("Usage: npm run auth:setup -- https://www.example.com/ [--chromium]");
  console.error("Run this in an interactive terminal so you can complete sign-in yourself.");
  process.exitCode = 1;
} else {
  let context;
  try {
    const targetUrl = normalizeTargetUrl(targetArg);
    const paths = authProfilePaths(targetUrl);
    const existing = await getReadyAuthProfile(targetUrl);
    if (existing && existing.channel !== channel) {
      throw new Error(`This website already has a ${existing.channel} profile. Reuse that browser channel.`);
    }

    await fs.mkdir(paths.directory, { recursive: true });
    context = await chromium.launchPersistentContext(paths.directory, {
      channel: channel === "chromium" ? undefined : channel,
      headless: false,
      viewport: { width: 1280, height: 850 },
    });
    const page = context.pages()[0] || await context.newPage();
    await page.goto(targetUrl);

    console.log(`Sign in to ${paths.origin} in the opened browser.`);
    console.log("Complete Google sign-in, including any verification, yourself.");
    const prompt = readline.createInterface({ input, output });
    try {
      await prompt.question("When the website shows you are signed in, press Enter here: ");
    } finally {
      prompt.close();
    }

    await saveAuthCookies(context, targetUrl);
    await markAuthProfileReady(targetUrl, channel);
    console.log(`Local session ready for ${paths.origin}. Close this command before running authenticated tests.`);
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  } finally {
    if (context) await context.close();
  }
}
