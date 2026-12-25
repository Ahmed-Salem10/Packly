# Packly Studio: implementation plan

One release candidate on `feat/packly-studio`, extending the existing design tool. Buyers only.
Milestones below order the engineering work; nothing is released on its own.

## Confirmed starting point

The tool at `/o/:orgId/tools` works and stays: seven products, templates, text, images, shapes,
autosave with version checks, undo, 3D and flat views, PDF and the hand-off to an RFQ. An RFQ kept
only a PDF: no design id, no version, and a design had no history.

## Decisions

| Topic | Decision | Reason |
|---|---|---|
| Renderer | Keep `features/designs/draw.ts` (Canvas 2D) as the only renderer | Editor, thumbnails, 3D and export agree; the browser shapes Arabic |
| Editor library | None. Fabric marks RTL experimental; Konva adds little; paid editors are excluded | See the discovery report |
| Geometry | `paper` (core build) on plain path data, never drawing | MIT; no second canvas |
| Document | Additive optional fields on the current document; old designs stay valid without conversion | No data migration, same API |
| Groups | One level: layers share a `group` id | Covers selection, moving and copying without nested transforms |
| SVG | Parsed in the browser with an allow-list and converted to path layers; the SVG is never stored or shown | An SVG can carry scripts |
| PDF import | A page becomes a locked picture; the original PDF stays a private file and goes with the RFQ | Rebuilding editable Arabic text from a PDF is unreliable |
| Dielines | Calculated layouts are labelled schematic. A real dieline comes from the factory as an SVG | No factory data exists in Packly |
| Print limits | Bleed and safe area are typed in from the factory; general advice is labelled advice | Same |
| History | Immutable `design_versions`; an RFQ names one | A database trigger refuses changes |
| Analytics | Counted from existing rows; no tracking | Privacy |

## Milestones

1. Server: versions, RFQ link, templates, brand kit, statistics, file protection.
2. Document fields, commands and renderer.
3. Workspace: selection, groups, alignment, guides, zoom, shortcuts, typography, assets.
4. SVG and PDF import, brand kit, templates, blank start.
5. Structures, dielines, finishes, 3D, preflight, exports.
6. History, exact RFQ version for buyer and factory, statistics.
7. Unit, API, security, concurrency and browser tests in three browsers; full regression; report.

## Rules

- An old design must look the same. An old client that knows nothing of the new fields must still save
  an RFQ without losing its design link.
- Nothing is called print-ready.
