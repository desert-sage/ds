<!-- SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors -->
<!-- SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later -->

# DS icons

DS's icon set, under the repository's licence, `BSD-4-Clause OR AGPL-3.0-or-later`.

| File | What it is | Use |
|---|---|---|
| `icon.svg` | The shrub on its dark tile | The source of the set |
| `icon-512.png`, `icon-192.png` | `icon.svg` at 512 and 192 pixels | Application icons |
| `apple-touch-icon.png` | `icon.svg` at 180 pixels | iOS home screen |
| `icon-maskable-512.png` | `icon.svg` at 512 pixels, inside the maskable safe zone | Maskable application icon |
| `brand/icon.svg` | The shrub on a transparent background | Placing the mark on any background |
| `brand/icon-512.png`, `brand/icon-256.png` | `brand/icon.svg` at 512 and 256 pixels | As `brand/icon.svg`, where a raster is needed |
| `favicon.svg`, `favicon.ico` | The two-dot mark | Favicons only |

The files are kept as drawn and rendered. The `brand/` renders are `icon.svg`
drawn by Chromium on a transparent background. No DS build renders them, so
the set needs no browser to build.
