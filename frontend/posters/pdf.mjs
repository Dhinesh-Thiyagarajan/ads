// Print an HTML document from stdin to an A4 PDF on stdout, with the same Chrome used for posters.
import { chromium } from 'playwright';

async function browser() {
  try {
    return await chromium.launch({ headless: true, channel: process.env.POSTROOM_BROWSER_CHANNEL || 'chrome' });
  } catch {
    return await chromium.launch({ headless: true });
  }
}

async function main() {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  const instance = await browser();
  try {
    const page = await instance.newPage();
    // Reports contain only inline styles and embedded images, so nothing is fetched.
    await page.route('**/*', route => route.request().url().startsWith('data:') ? route.continue() : route.abort());
    await page.setContent(Buffer.concat(chunks).toString('utf8'), { waitUntil: 'load' });
    process.stdout.write(await page.pdf({ format: 'A4', printBackground: true, preferCSSPageSize: true }));
  } finally {
    await instance.close();
  }
}

main().catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
