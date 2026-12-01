---
area: tooling
learned: 2026-12-01
milestone: M3-kicad-import
---
# Datasheet PDFs open through the desktop browser when the container is refused

## What happened
ti.com, microchip.com and liteon.com refuse the container's proxy, so the ATmega2560, LED and
AM26C31 numbers sat "from memory" since M2. Claude's built-in browser on Sam's computer
loads the PDFs. Its PDF viewer does not expose text, so the page's own JavaScript fetched the
file and pulled text from the content streams (Flate via `DecompressionStream`; the Microchip
and Lite-On files use 40-bit RC4 with an empty user password, so each stream was decrypted
first). Lite-On's file draws its text as outlines, so its tables were read off screenshots
while scrolling the viewer. Loading a PDF library from a CDN into the page was refused.

## Why it matters elsewhere
Every part model must cite a datasheet revision; "from memory" values block validation.

## Do this
- When a datasheet host is refused, use the desktop browser before writing "unverified".
- Prefer TI's text-based PDFs; for figures read vector paths (axis gridlines give the scale).
- Record the revision from the PDF itself (title, footer or cover), not from the URL.

## Evidence
- [[AM26C31]], [[ATmega2560]], [[LTST-C191KGKT]] model notes (2026-12-01).
