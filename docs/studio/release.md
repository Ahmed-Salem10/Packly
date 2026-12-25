# Packly Studio: release candidate

Branch `feat/packly-studio`, cut from `b7949c6`. Extends the design tool at `/o/:orgId/tools`; buyers only.
The plan and the reasons for each choice are in [plan.md](plan.md).

## What it does

| Area | Delivered |
|---|---|
| Workspace | Full-screen editor, Arabic first (RTL), light and dark, desktop to phone |
| Canvas | Drag, resize, rotate, snap guides, rulers, zoom and pan, multi-select, one-level groups, layers, lock, hide, align, distribute, order, flip, keyboard shortcuts (they work on an Arabic keyboard too) |
| Text | Arabic and English fonts, typing on the design, width, line height, spacing, direction, outline, gradient, ready pairs |
| Assets | Shapes, drawings, patterns, uploaded pictures, joining shapes (unite, subtract, intersect, exclude) |
| Import | SVG as editable shapes (scripts and links are dropped); a PDF page as a picture, with the original PDF attached to the request |
| Templates and brand | Ready templates, blank start, the organization's own templates, brand colours, fonts and logos |
| Packaging | Seven products with several structures each, every side editable, size in millimetres, a factory's own dieline from its SVG |
| Preview | 3D from any angle, flat view |
| Finishing | Coating, gold, silver and copper foil, emboss, deboss, spot UV, notes to the factory |
| Check | Empty design, small text, low picture resolution, contrast, missing bleed, elements past the edge |
| Export | Factory reference PDF, real-size PDF with bleed and crop marks, PNG of a side or the model, SVG of a side |
| Saving | Autosave, recovery after a lost connection or a closed tab, version history and restore |
| Requests | Sending freezes a version. The request names that version, its number and its SHA-256; later edits never reach it |
| Statistics | Designs, sent designs, requests and offers on designs, counted from the organization's own rows; no tracking |

## Database

One migration, `c1f7a4d9e3b8` (after `b7e2c5d9a3f4`), additive only:

- `design_versions`: frozen copies. A trigger refuses any change.
- `rfq_designs`: the version and file a request names. A trigger refuses changes once the request is sent.
- `brand_kits`: one row per organization.
- `packaging_designs.kind`: `design` or `template`; existing rows become `design`.

## API

New, under `/v1/organizations/{org_id}`:

- `GET /designs/stats`
- `GET` and `POST /designs/{id}/versions`, `GET /designs/versions/{version_id}`, `POST /designs/{id}/restore`
- `GET` and `PUT /brand-kit`

Changed, compatible with existing clients:

- `GET /designs` takes `kind`; `POST /designs` accepts `kind`.
- The design document has new optional fields.
- A request accepts and returns `designs`. A client that does not send it keeps the existing links.
- Deleting a file that a design, a kept version or the brand kit uses returns 409 `file_in_use`.

## Dependencies

No paid licence and no external service. The production build carries every licence text in `/licenses.md`.

| Package | Version | Licence | Use |
|---|---|---|---|
| `paper` | 0.17.0 | MIT | Joining shapes; loaded only when used |
| `pdfjs-dist` | 6.5.438 | Apache-2.0 | Reading a PDF page; loaded only when used |
| `@phosphor-icons/core` | 2.1.1 | MIT | Drawings |
| 11 `@fontsource/*` packages | 5.3.1 | OFL-1.1 | Fonts, served by Packly itself |

## Tests (2026-12-25, on the development machine)

| Check | Result |
|---|---|
| Server tests | 3,284 passed |
| Database lifecycle and concurrency tests | 193 passed |
| Migration up, down to empty, up, drift check | Passed |
| `mypy`, `ruff`, `tsc`, `eslint`, production build | Clean |
| Front-end unit tests | 546 passed |
| Chromium, whole site | 62 passed; `edge.spec.ts` runs only on the production build |
| WebKit on the production build, whole site | 63 passed, 3 of them only with a longer limit |
| Firefox, whole site | 62 passed, 2 of them only with a longer limit; `edge.spec.ts` does not apply |
| Content-Security-Policy of the live site | 0 violations |

Several long WebKit and Firefox tests passed the 90-second limit on this Windows machine and passed when given more time.
`access.spec.ts` needs even longer here on the front end from before this work (4.7 minutes against 2.5), so the slowness is not from the Studio.
The local browsers were one build older than the ones CI uses. CI has not run yet: nothing is pushed.

## Known limits

- No file is print-ready. Colours are RGB, foil on the screen is approximate, and the factory checks the cut and the colours.
- The real-size PDF holds pictures at up to 300 dpi, not live text; very large sides get a lower resolution, shown in the export window.
- In the SVG export shapes stay editable; text, pictures and patterns are pictures.
- An imported PDF page is not editable.
- Structures and flat views are schematic, except a dieline supplied by the factory.
- Groups have one level. Two people cannot edit a design at the same time: the second save is refused, never merged.
- 200 designs and templates per organization, 200 kept versions per design, 50 automatic versions per design.

## Needed from factories

Nothing below was invented; the product says so wherever it matters.

1. Dielines (SVG in millimetres) for each product, structure and size.
2. Bleed and safe area for each product and machine.
3. Finishes offered, with the smallest line and text size for foil, emboss and spot UV.
4. Colour profile (CMYK or Pantone) and the preferred file format.
5. Board and paper thickness, which changes the folded size.

## Deploy

1. Back up the database, as in every update.
2. Deploy with the usual script: it builds the images, runs the migration and switches. No new setting or secret.
3. Check: open an old design, edit it, send a request, and open the attached version from the request.

## Roll back

1. Switch back to the previous images. **Do not downgrade the database**: the previous release runs on the new schema.
2. Designs that use the new fields, and factory dielines, do not open in the previous release until it is rolled forward.
   Requests already sent are safe: the factory's PDF is an ordinary attachment.
3. The migration's downgrade refuses while any Studio data exists. The only way further back is restoring the backup.
