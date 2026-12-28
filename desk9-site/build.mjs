// node build.mjs            -> dist/          the live site, real reviews only
// node build.mjs --preview  -> preview/index.html, one file with clearly marked sample reviews
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { buildSync } from 'esbuild';
import { check, checkTopic, esc, footer, header, makePages } from './src/pages.mjs';

const root = dirname(fileURLToPath(import.meta.url));
const read = (p, enc = 'utf8') => readFileSync(join(root, p), enc);
const json = p => JSON.parse(read(p));
const data = (p, type) => `data:${type};base64,${read(p, 'base64')}`;
const bundle = name => buildSync({ entryPoints: [join(root, `src/${name}.js`)], bundle: true, minify: true, format: 'iife', target: 'es2020', legalComments: 'inline', external: ['/fan.js'], write: false }).outputFiles[0].text;
const preview = process.argv.includes('--preview');

const site = json('content/site.json');
const real = json('content/reviews.json');
const sample = preview && !real.length;
const reviews = sample ? json('content/sample-reviews.json') : real;
reviews.forEach(check);
const topics = json('content/topics.json');
topics.forEach(checkTopic);
const pages = makePages(topics);
const css = read('src/style.css'), js = bundle('app');
const out = join(root, preview ? 'preview' : 'dist');
rmSync(out, { recursive: true, force: true });
mkdirSync(out, { recursive: true });

if (preview) {
  const key = p => p === '/' ? 'home' : p.replaceAll('/', '-').slice(1, -1);
  const views = pages.filter(p => p.path !== '/404').map(p => `<main data-view="${key(p.path)}" hidden>${p.body(site, reviews, { sample })}</main>`).join('');
  const body = (header(site, '', data('static/logo.png', 'image/png')) + views + footer(site))
    .replaceAll('href="/"', 'href="#home"').replace(/href="(\/[\w/-]+\/)"/g, (_, p) => `href="#${key(p)}"`)
    .replace(/src="\/([\w-]+\.webp)"/g, (_, f) => `src="${data('static/' + f, 'image/webp')}"`);
  const route = `{const show=()=>{const h=location.hash.slice(1)||'home';let v=document.querySelector('[data-view="'+CSS.escape(h)+'"]');const inner=v?null:document.getElementById(h);v=v||inner?.closest('main')||document.querySelector('main');document.querySelectorAll('main').forEach(m=>m.hidden=m!==v);inner?inner.scrollIntoView():scrollTo(0,0)};addEventListener('hashchange',show);show()}`;
  writeFileSync(join(out, 'index.html'), `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Desk 9 Tech website preview</title><meta name="claude:search" content="Private preview of the Desk 9 Tech website: a home page with an illustrated desk, a page for each video topic, a product review shelf with sample entries, a page for brands, and a disclosure page."><style>${css.replace('/inter.woff2', data('static/inter.woff2', 'font/woff2'))}[hidden]{display:none!important}</style></head><body>${body}<script>${js}${route}</script></body></html>`);
} else {
  cpSync(join(root, 'static'), out, { recursive: true });
  writeFileSync(join(out, 'style.css'), css);
  writeFileSync(join(out, 'app.js'), js);
  writeFileSync(join(out, 'fan.js'), bundle('fan'));
  for (const p of pages) {
    const url = site.url + p.path, missing = p.path === '/404';
    const head = missing ? '<meta name="robots" content="noindex">' : `<meta name="description" content="${esc(p.desc)}"><link rel="canonical" href="${esc(url)}"><meta property="og:title" content="${esc(p.title)}"><meta property="og:description" content="${esc(p.desc)}"><meta property="og:url" content="${esc(url)}"><meta property="og:type" content="website"><meta property="og:image" content="${esc(site.url)}/share.png"><meta name="twitter:card" content="summary_large_image">`;
    const html = `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${esc(p.title)}</title>${head}<meta name="theme-color" content="#0a0a0a"><link rel="icon" href="/logo.png"><link rel="preload" href="/inter.woff2" as="font" type="font/woff2" crossorigin><link rel="stylesheet" href="/style.css"><script src="/app.js" defer></script>${p.path === '/' ? '<script src="/fan.js" defer></script>' : ''}</head><body><a class="skip" href="#main">Skip to content</a>${header(site, p.path, '/logo.png')}<main id="main">${p.body(site, reviews, {})}</main>${footer(site)}</body></html>\n`;
    const file = join(out, missing ? '404.html' : join(p.path, 'index.html'));
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, html);
  }
  const urls = pages.filter(p => p.path !== '/404').map(p => `<url><loc>${esc(site.url + p.path)}</loc></url>`).join('');
  writeFileSync(join(out, 'sitemap.xml'), `<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">${urls}</urlset>\n`);
  writeFileSync(join(out, 'robots.txt'), `User-agent: *\nAllow: /\nSitemap: ${site.url}/sitemap.xml\n`);
  writeFileSync(join(out, '_headers'), `/*\n  X-Content-Type-Options: nosniff\n  X-Frame-Options: DENY\n  Referrer-Policy: strict-origin-when-cross-origin\n  Content-Security-Policy: default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'\n`);
}
console.log(`Built ${out} with ${reviews.length} ${sample ? 'sample' : 'real'} reviews`);
