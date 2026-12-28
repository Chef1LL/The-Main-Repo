# Desk 9 Tech website

Plain HTML, CSS and one small script. No packages to install (Node 22).

    node build.mjs             # live site in dist/
    node build.mjs --preview   # one-file preview with marked sample reviews
    node --test test.mjs

## Add a video or topic

Each entry in `content/topics.json` becomes its own page at `/videos/<slug>/` and is listed on
the Videos page. To add a video to a topic, add it to that topic's `videos`. Put a 720 x 1280
frame from the video in `static/` and name it in `still`. `points` is the short written version.
`tool` is optional; `cable` adds the USB-C checker.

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
