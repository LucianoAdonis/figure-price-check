// Render the bundled fictional dataset. Never capture a personal report.
import { execFileSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const require = createRequire(import.meta.url)
const { chromium } = require('playwright')
const assets = fileURLToPath(new URL('../', import.meta.url))
const skill = join(assets, '../../plugins/figure-price-check/skills/figure-price-check')
const dir = mkdtempSync(join(tmpdir(), 'figure-demo-'))
let browser
try {
  const report = join(dir, 'demo.html')
  execFileSync('python3', [join(skill, 'scripts/render.py'), join(skill, 'assets/example.json'), '--output', report])
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH })
  const page = await browser.newPage({ viewport: { width: 1120, height: 900 }, deviceScaleFactor: 1.5 })
  await page.goto(pathToFileURL(report).href)
  const first = page.locator('details.row').first()
  await first.waitFor()
  await page.screenshot({ fullPage: true, path: join(assets, 'feature-report.png') })
  await first.locator('summary').click()
  await first.locator('.panel').waitFor()
  await first.screenshot({ path: join(assets, 'feature-offers.png') })
} finally {
  await browser?.close()
  rmSync(dir, { recursive: true, force: true })
}
