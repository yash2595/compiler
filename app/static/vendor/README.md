# Vendored frontend libraries (offline-capable, no CDN dependency)

- `monaco/` — Monaco Editor 0.45.0 (MIT, see `monaco/LICENSE.txt`),
  trimmed to base + editor + basic-languages for python/javascript/cpp/java.
- `xterm/` — xterm.js 5.5.0 (MIT), terminal emulator.

Vendored so the workspace works fully offline / on any hosting without
depending on third-party CDNs.
