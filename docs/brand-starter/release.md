# Brand starter ("شكّل براندك")

Branch `feat/brand-starter`, cut from `11ad511`. For people who sell something and have no brand yet.

## What it does

- `/start`, open to everyone: a name, a trade (34), a style (6) and a colour set (10 in each style) become a logo and packaging, drawn in 3D. The page takes the brand's own colours.
- Steps: the idea, four looks, the brand (colours, font, logo), then the result: the packs in a studio of the brand's own colour, in a place that suits the trade, or in front of its colour and name. Three tabs switch between them; the studio opens first.
- The first style is "natural": ten quiet colours of real papers (kraft, oat, sage, clay, stone and so on), whose fibres and flecks are drawn on the packs. They are for the picture only; the design that is saved keeps its flat colours. The studio is not a photograph: it is drawn on the device, with a low sun from the left, long soft shadows, the shadow of leaves outside the window on its paper wall, and a camera's soft corners and fine grain.
- Printed art on all sides of every pack: 27 kinds (waves, shapes, leaves, flowers, a view, suns, arches, blocks, stars, liquid, the trade's own symbols, checks, stripes, dots, ribbons, khayameya, Egyptian motifs, seasons and feasts, fine lines, marble, palms, a leafy twig, old engraving, one big drawing of the trade, bands along the foot, corners of flowers and the name itself), each drawn in four ways from the brand's colours. The customer picks a direction (everything, art shapes, nature, patterns, Egyptian spirit, the name as a pattern, or plain) and can change the art later. Plain stays a choice and no longer comes first. All of it is drawn by our own code; no outside artwork is used. Brands kept before this stay plain.
- 165 kinds of packaging in seven families (bags, among them fifteen shop and food bags with twisted, silk and ribbon handles, bows, hand slots and cut mouths; boxes, food, cups and cans, pouches, shipping, jars and bottles), among them clear cans with iced coffee, matcha and juice, and 15 places (café, clothes shop, dressing table, flower shop, stock room and so on). Every trade opens on its own three; the rest are one press away. The places are pictures supplied by the owner, with other companies' marks painted out. The packs are 3D models drawn in front of them on the device, with the same camera, light, shadow and reflection. The stock room is a temporary picture until the owner supplies one.
- Two endings: ask for a quote, with a quantity, or change the design by hand in Studio. Both save the brand first. The design is named after the brand and the kind of packaging.
- `/start/save`, signed in: the brand becomes a Studio design, the organization's brand kit and, if a quantity was chosen, a draft request for quotation.
- Reached from the home page (a tab and a live section) and from the buyer's menu. Viewers do not see the menu entry, because they cannot save.

- On the way in, once in a visit, colours pour into each other like paint and the Packly Studio logo comes up out of the middle of them, in about four and a half seconds. It has a soft sound, made in the browser without a file; browsers allow it only after a tap on the site, so someone who opens the link directly sees it silent. Any key or tap skips it, and people who ask their device for less movement do not see it. The logo files are in `frontend/public/brand/packly-studio*.svg`; the official Packly logo is unchanged.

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
- Each place is one picture of 47 to 164 kB, loaded only when it is shown; the small choices use copies of 5 to 17 kB. A place appears after its first exposures and gets finer for up to about five seconds.
- Slow devices draw fewer pixels. Without WebGL the flat drawing of Studio is used.

## New dependency

`three` 0.188.0 (MIT), exact version, with `@types/three` for development.

## Going back

Deploy the previous web image. There is nothing to undo in the database.
