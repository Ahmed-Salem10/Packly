# Brand starter ("شكّل براندك")

Branch `feat/brand-starter`, cut from `11ad511`. For people who sell something and have no brand yet.

## What it does

- `/start`, open to everyone: a name, a trade (29), a style (5) and a colour set (10 in each style) become a logo and packaging, drawn in 3D. The page takes the brand's own colours.
- Steps: the idea, four looks, the brand (colours, font, logo), then a picture to share and a quantity.
- `/start/save`, signed in: the brand becomes a Studio design, the organization's brand kit and, if a quantity was chosen, a draft request for quotation.
- Reached from the home page (a tab and a live section) and from the buyer's menu. Viewers do not see the menu entry, because they cannot save.

## What it does not do

- No artificial intelligence and no new API or database change: names, colours and drawings are fixed choices in the code.
- Nothing is print-ready. Sizes are examples; factories confirm sizes, minimum quantities and finishes.
- The logo is a start. The page tells people to check it before registering a trademark.

## Privacy

Until it is saved, the brand is kept on the device only, for 14 days, and is removed on sign-out.

## Speed

- All drawing happens on the visitor's device. The server sends only static files, so more visitors do not make the page slower to draw.
- The build now compresses scripts and styles (Brotli and gzip) and Caddy sends those files as they are. The main script went from 680 kB to about 180 kB on the wire. Pages and API answers are not compressed, because they carry a nonce or session data.
- The 3D code is a separate file. It loads only on `/start` and near the home page's live section.
- Slow devices draw fewer pixels. Without WebGL the flat drawing of Studio is used.

## New dependency

`three` 0.188.0 (MIT), exact version, with `@types/three` for development.

## Going back

Deploy the previous web image. There is nothing to undo in the database.
