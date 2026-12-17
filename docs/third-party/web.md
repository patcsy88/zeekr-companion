# Web (npm) components

Declared in `apps/web/package.json`; versions are from `apps/web/package-lock.json` (2026-12-05; `papaparse` added 2026-12-17). Every version is pinned exactly.

## Shipped in the app

| Component                  | Version | Licence    | Used for                         |
| -------------------------- | ------- | ---------- | -------------------------------- |
| react                      | 19.3.0  | MIT        | The UI                           |
| react-dom                  | 19.3.0  | MIT        | The UI                           |
| react-router-dom           | 7.18.7  | MIT        | Page routing                     |
| @base-ui/react             | 1.9.0   | MIT        | Accessible UI parts              |
| idb                        | 8.0.4   | ISC        | Offline storage (IndexedDB)      |
| papaparse                  | 5.7.2   | MIT        | CSV import (FR-13, 2026-12-17)   |
| class-variance-authority   | 0.7.1   | Apache-2.0 | Button and component styles      |
| clsx                       | 2.1.1   | MIT        | Class names                      |
| tailwind-merge             | 3.7.0   | MIT        | Class names                      |
| @fontsource-variable/inter | 5.3.0   | OFL-1.1    | The Inter font                   |

## papaparse (added 2026-12-17, FR-13, AC-124)

The one CSV parser for the home charger import. Everything below was read from the installed package in `node_modules/papaparse` and from the audit run on 2026-12-17.

- **Licence:** MIT. The `license` field of its `package.json` says `MIT`, and its `LICENSE` file is the MIT licence, "Copyright (c) 2015 Matthew Holt".
- **Version:** 5.7.2, pinned exactly in `apps/web/package.json` (`npm install --save-exact`). The lock file gains only this package; no other version changed.
- **Dependencies:** none at run time. The `devDependencies` in its own `package.json` are not installed.
- **Types:** the package ships none. No `@types/papaparse` is added, so this is the only new dependency. `apps/web/src/types/papaparse.d.ts` declares the one call the app makes, `parse(text, config)`.
- **Use:** `apps/web/src/lib/chargerCsv.ts` only. It splits the text of the file into records, in the browser, with the comma delimiter fixed so the library never guesses one. No worker and no streaming are used, so the Content-Security-Policy is unchanged. The file is never uploaded.
- **Size:** 19,025 bytes minified, 6,918 bytes gzipped (the `browser` build the bundler uses).
- **Audit, `npm audit --audit-level=high`, 2026-12-17:** `papaparse` has no advisory. When it was added, the run was not clean because of two findings already in the tree: `vite` 8.3.4 (critical, GHSA-p4f5-76q4-ffq7, the development server; affects 8.3.0 up to 8.3.6) and `semver` 6.3.1 (moderate, GHSA-rfgr-cjwv-66j6, reached through `@babel/core` and `workbox-build`).

## vite 8.3.4 to 8.3.7 (2026-12-17, Dependabot alert 13)

Owner approved the bump on 2026-12-17. `vite` 8.3.7 is the first release outside the range of GHSA-p4f5-76q4-ffq7 (critical, the development server, affects 8.3.0 up to 8.3.6). It stays in the 8.3 line and is pinned exactly (`npm install --save-exact vite@8.3.7`).

- **Peers:** `@vitejs/plugin-react` 6.1.2 (`^8.0.0`), `@tailwindcss/vite` 4.3.5 (`^5.2.0 || ^6 || ^7 || ^8`), `vite-plugin-pwa` 2.0.0 (up to `^8.0.0`) and `vitest` 5.0.3 (`^6.4.0 || ^7.0.0 || ^8.0.0`) all accept 8.3.7. `npm ls vite` shows one copy, 8.3.7, deduplicated under all of them and `msw`.
- **Lock file:** only transitive versions moved: `rolldown` 1.2.13 to 1.2.19 (with its `@rolldown/binding-*` and `@oxc-project/types` 0.153.0 to 0.156.0), `postcss` 8.5.29 to 8.5.35 and `source-map-js` 1.2.2 to 1.3.0. The lock file also gains optional WebAssembly fall-back packages (`@rolldown/binding-wasm32-wasi`, `@napi-rs/wasm-runtime`, `@emnapi/core`, `@emnapi/runtime`, `@tybys/wasm-util`, `tslib`), none installed on this machine's platform. `tslib` is licensed 0BSD; the rest are MIT.
- **Audit, `npm audit --audit-level=high`, 2026-12-17 after the bump:** exit 0. The critical `vite` finding is gone. One moderate finding remains, `semver` 6.3.1 (GHSA-rfgr-cjwv-66j6), which the audit level does not fail on. Dependabot auto-dismissed its alert 14 on 2026-12-17.

## Build and test only

| Component                   | Version | Licence    | Used for                                                |
| --------------------------- | ------- | ---------- | ------------------------------------------------------- |
| vite                        | 8.3.7   | MIT        | Dev server and build                                    |
| @vitejs/plugin-react        | 6.1.2   | MIT        | React in Vite                                           |
| tailwindcss                 | 4.3.5   | MIT        | Styling                                                 |
| @tailwindcss/vite           | 4.3.5   | MIT        | Tailwind in Vite                                        |
| vite-plugin-pwa             | 2.0.0   | MIT        | Builds the service worker                               |
| workbox-build               | 7.4.1   | MIT        | Precache list for the service worker                    |
| workbox-core                | 7.4.1   | MIT        | Imported by our `src/sw.ts` (added 2026-11-21, ADR-014) |
| workbox-precaching          | 7.4.1   | MIT        | Imported by our `src/sw.ts` (added 2026-11-21, ADR-014) |
| workbox-routing             | 7.4.1   | MIT        | Imported by our `src/sw.ts` (added 2026-11-21, ADR-014) |
| workbox-window              | 7.4.1   | MIT        | Service worker registration in the page                 |
| typescript                  | 6.0.3   | Apache-2.0 | Type checks                                             |
| eslint                      | 9.39.5  | MIT        | Lint                                                    |
| @eslint/js                  | 9.39.5  | MIT        | Lint rules                                              |
| typescript-eslint           | 8.74.0  | MIT        | Lint rules for TypeScript                               |
| eslint-plugin-jsx-a11y      | 6.10.2  | MIT        | Lint rules for accessibility                            |
| eslint-plugin-react-hooks   | 7.1.1   | MIT        | Lint rules for hooks                                    |
| globals                     | 17.13.0 | MIT        | Lint globals                                            |
| prettier                    | 3.9.10  | MIT        | Formatting                                              |
| vitest                      | 5.0.3   | MIT        | Unit and component tests                                |
| @vitest/coverage-v8         | 5.0.3   | MIT        | Coverage (floors 87 / 82 / 84 / 90)                     |
| jsdom                       | 30.1.2  | MIT        | Browser stand-in for tests                              |
| msw                         | 3.0.3   | MIT        | Fake API in tests                                       |
| fake-indexeddb              | 6.2.5   | Apache-2.0 | Fake offline storage in tests                           |
| @testing-library/dom        | 10.4.2  | MIT        | Test helpers                                            |
| @testing-library/react      | 16.3.3  | MIT        | Test helpers                                            |
| @testing-library/jest-dom   | 7.0.1   | MIT        | Test helpers                                            |
| @testing-library/user-event | 14.6.7  | MIT        | Test helpers                                            |
| @playwright/test            | 1.64.0  | Apache-2.0 | End-to-end tests (Chromium and WebKit)                  |
| @types/node                 | 26.6.5  | MIT        | Types                                                   |
| @types/react                | 19.3.0  | MIT        | Types                                                   |
| @types/react-dom            | 19.3.0  | MIT        | Types                                                   |

## Also in the full tree (not direct, not shipped)

| Component                                | Licence       | Note                                                                           |
| ---------------------------------------- | ------------- | ------------------------------------------------------------------------------ |
| lightningcss (and its platform packages) | MPL-2.0       | Used by Tailwind at build time                                                 |
| axe-core                                 | MPL-2.0       | Accessibility checks in tests                                                  |
| caniuse-lite                             | CC-BY-4.0     | Browser data used by build tools                                               |
| @isaacs/nonrecursive-glob-match          | BlueOak-1.0.0 | Dev only; `minimatch` 11 needs it under `typescript-eslint` (added 2026-12-05) |
| glob (under `workbox-build`)             | BlueOak-1.0.0 | Dev only; 15.0.5 by override, was 11.1.0 (see Overrides, added 2026-12-15)     |

## Overrides

`apps/web/package.json` has one npm override (added 2026-12-15): `workbox-build` uses `glob` `^15.0.5`.

- Why: `workbox-build` 7.4.1 (the latest release) depends on `glob` `^11.0.1`. That gave two open Dependabot alerts, both dev only: GHSA-c6wh-w8c3-cv3g (`glob` up to 14.0.5) and GHSA-c859-jr93-m5j4 (`minimatch` 7.4.0 to 11.0.7, which `glob` 11 pulled in as 10.2.6).
- Effect: `glob` 15.0.5 pulls `minimatch` 11.0.13 and `path-scurry` 4.1.2 (both BlueOak-1.0.0). `@isaacs/cliui`, `foreground-child`, `jackspeak`, `minipass`, `package-json-from-dist` and a nested `lru-cache` leave the tree. No new package is added. `glob` 15 needs Node 20 or newer.
- Scope: only `workbox-build`. `eslint`, `eslint-plugin-jsx-a11y` and `filelist` keep their own `minimatch` 3.x and 5.x.
- Remove it when a `workbox-build` release depends on `glob` 14.0.6 or newer, then run `npm audit`.
