# Pixeliate E2E Test Suite

This directory contains full end-to-end tests for the real Pixeliate Tauri app.
They use [Playwright](https://playwright.dev) attached to the running Tauri
executable via Chrome DevTools Protocol (CDP). This exercises the actual
binary, WebView2 frontend, and Rust IPC — no mocks.

## Prerequisites

- A debug build of Pixeliate: `npm run tauri -- build --debug`
- Chromium browser for Playwright: `npx playwright install chromium`

## Run the tests

```bash
npm run test:e2e
```

Run with UI mode for debugging:

```bash
npm run test:e2e:ui
```

## Project layout

```
e2e/
  playwright.config.ts   # Playwright configuration
  globalSetup.ts           # Launches the real Pixeliate app before tests
  globalTeardown.ts        # Stops the app after tests
  fixtures.ts            # Provides the `tauriPage` fixture (CDP attachment)
  helpers.ts             # Shared test helpers
  tests/
    select-tool.spec.ts  # First regression test: rectangular selection
```

## Writing new tests

Use the `test` fixture exported from `fixtures.ts` and the helpers in
`helpers.ts`. The app window is already opened by globalSetup; tests should
wait for `#pixel-canvas` and then interact with real DOM elements.

## How it works

WebView2 on Windows respects the `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS`
environment variable, which we set to `--remote-debugging-port=9222`.
Playwright's `chromium.connectOverCDP` then attaches to that port and can
drive the WebView2 page just like a browser page.
