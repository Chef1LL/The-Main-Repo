# Desk 9 Tech website

Static pages with GSAP for motion and Three.js for the home page's 3D fan. Node 22.

    npm ci
    node build.mjs             # live site in dist/
    node build.mjs --preview   # one-file preview with marked sample reviews
    node --test test.mjs

## Add a video or topic

Each entry in `content/topics.json` becomes its own page at `/videos/<slug>/` and is listed on
the Videos page. To add a video to a topic, add it to that topic's `videos`. Put a 720 x 1280
frame from the video in `static/` and name it in `still`. `points` is the short written version.
`tool` is optional; `cable` adds the USB-C checker.

The first topic in the file is the newest: the home page's fan closes onto its first video.

## Motion and 3D

- `src/fan.js`: the home page fan (Three.js), loaded only there. `static/fan.webp` holds its 14
  frames, 7 across and 2 down, 300 x 534 each. The last one is replaced by the newest `still`.
- `src/app.js`: headline reveals, scroll-linked pictures and pointer effects (GSAP).
- `src/style.css`: the type scale and 12-column grid are variables at the top. White is the only accent.
- People who ask their device for less motion get still pages. Without WebGL, home shows a picture.
- GSAP is under its own free "no charge" licence (gsap.com/standard-license). Three.js is MIT.

## Add a review

Add an entry to `content/reviews.json`. Copy the shape from `content/sample-reviews.json`.
Only add products that were really used. The build stops if a review leaves out how the
product was obtained, or whether a link is an affiliate link.

- `verdict`: Keep it, Only if, Skip it
- `got`: Bought it myself, Sent free by the brand, Borrowed, Paid partnership
- `icon`: speaker, charger, laptop, lamp, plant, cable, headphones, phone, keyboard, box
- `video` is optional

## Settings (`content/site.json`)

- `shop`: put the shop address here and a Shop link appears in the menu
- `joinbrands`: public profile address, shown on Work with me
- `amazonAssociate`: set to true once accepted, to add Amazon's required sentence
- `url`: change this when a custom domain is connected

## Host it on Cloudflare Pages

Connect this repository with production branch `main`, root directory `desk9-site`,
build command `node build.mjs`, output directory `dist`, project name `desk9tech`.
Each merge to `main` then publishes the site.

The font is Inter, under the SIL Open Font License (`static/inter-LICENSE.txt`).
