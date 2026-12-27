import { icons } from './icons.mjs';

export const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const web = u => { if (!/^https?:\/\//.test(u)) throw new Error(`Link must start with http: ${u}`); return esc(u); };
const list = a => `<ul>${a.map(x => `<li>${esc(x)}</li>`).join('')}</ul>`;

const VERDICTS = ['Keep it', 'Only if', 'Skip it'];
const GOT = ['Bought it myself', 'Sent free by the brand', 'Borrowed', 'Paid partnership'];

export function check(r) {
  for (const k of ['slug', 'name', 'icon', 'verdict', 'summary', 'good', 'bad', 'got', 'used', 'links'])
    if (r[k] === undefined) throw new Error(`Review "${r.name ?? r.slug}" is missing "${k}"`);
  if (!icons[r.icon]) throw new Error(`Unknown icon "${r.icon}". Use one of: ${Object.keys(icons).join(', ')}`);
  if (!VERDICTS.includes(r.verdict)) throw new Error(`Verdict must be one of: ${VERDICTS.join(', ')}`);
  if (!GOT.includes(r.got)) throw new Error(`"got" must be one of: ${GOT.join(', ')}`);
  for (const l of r.links) if (typeof l.affiliate !== 'boolean') throw new Error(`Say whether the ${l.shop} link on "${r.name}" is an affiliate link`);
}

const link = l => l.affiliate
  ? `<a class="btn" href="${web(l.url)}" rel="sponsored nofollow noopener">See it at ${esc(l.shop)}</a><span class="tag">Affiliate link</span>`
  : `<a class="btn" href="${web(l.url)}" rel="noopener">See it at ${esc(l.shop)}</a>`;

const item = r => `<li class="item" id="${esc(r.slug)}"><div class="stand">${icons[r.icon]}</div><div class="card">
<h3>${esc(r.name)}</h3><span class="verdict${r.verdict === 'Skip it' ? ' no' : ''}">${esc(r.verdict)}</span>
<p>${esc(r.summary)}</p>
<dl><div><dt>Good</dt><dd>${list(r.good)}</dd></div><div><dt>Not so good</dt><dd>${list(r.bad)}</dd></div><div><dt>How I got it</dt><dd>${esc(r.got)}. Used for ${esc(r.used)}.</dd></div></dl>
${r.video ? `<p><a href="${web(r.video)}" rel="noopener">Watch the video</a></p>` : ''}
${r.links.length ? `<div class="buy">${r.links.map(link).join('')}</div>` : ''}</div></li>`;

const emptyShelf = s => `<div class="empty">${icons.headphones}${icons.keyboard}${icons.phone}</div>
<div class="under"><h3>The shelf is empty for now</h3><p class="lede">A product goes up here only after it has spent real time on my desk. Until then, the videos are on <a href="${web(s.youtube)}">YouTube</a>, <a href="${web(s.tiktok)}">TikTok</a> and <a href="${web(s.instagram)}">Instagram</a>.</p></div>`;

const shelf = (reviews, s) => reviews.length ? `<ul class="shelf">${reviews.map(item).join('')}</ul>` : emptyShelf(s);
const sampleNote = o => o.sample ? `<p class="sample">These three are samples to show the layout. They are not real products or real reviews, and they are left out of the live site.</p>` : '';
const opts = (name, all, on) => `<div class="opts">${all.map(([v, t]) => `<label><input type="radio" name="${name}" value="${v}" id="${name}-${v.replace('.', '')}"${v === on ? ' checked' : ''}><span>${t}</span></label>`).join('')}</div>`;

const social = s => `<div class="row"><a class="btn" href="${web(s.youtube)}">YouTube</a><a class="btn" href="${web(s.tiktok)}">TikTok</a><a class="btn" href="${web(s.instagram)}">Instagram</a></div>`;

export const pages = [
  { path: '/', title: 'Desk 9 Tech: tech explained in under a minute', desc: 'Short videos that explain everyday tech, a USB-C cable checker, and a shelf of products I have used myself.',
    body: (s, reviews, o) => `
<div class="hero"><h1>Tech explained in under a minute</h1>
<p class="lede">Chargers, cables, speakers and the rest of the stuff on your desk, minus the jargon.</p>
<div class="desk"><span class="wide">${icons.speaker}</span>${icons.charger}${icons.laptop}
<button class="lampbtn" type="button" aria-pressed="false" aria-label="Desk lamp">${icons.lamp}<span class="beam"></span></button><span class="wide">${icons.plant}</span></div><div class="edge"></div></div>
<section class="dark follow"><h2>One small thing about tech, every video</h2>${social(s)}</section>
<section class="check" id="cable-check"><h2>What can your USB-C cable do?</h2>
<p class="lede">Two cables can look identical and be over 80 times apart in speed. Look at the plug or the box, then pick what is printed there.</p>
<form id="cable"><fieldset><legend>Watts</legend>${opts('watts', [['none', 'No number'], ['60', '60W'], ['240', '240W']], '60')}</fieldset>
<fieldset><legend>Speed</legend>${opts('speed', [['0.48', 'No number'], ['5', '5 Gbps'], ['10', '10 Gbps'], ['20', '20 Gbps'], ['40', '40 Gbps'], ['80', '80 Gbps']], '0.48')}</fieldset></form>
<div class="result" aria-live="polite"><div><h3 id="p-title"></h3><p id="p-text"></p></div><div><h3>Moving a 100 GB folder, at best</h3><p id="s-text"></p><ul class="bars" id="bars" style="margin-top:18px"></ul></div></div>
<p class="fine">Times use each cable's top rated speed. Real copies take longer, and your devices need to support the speed too. Ratings come from the <a href="https://www.usb.org/cable_connector">USB Implementers Forum</a>.</p></section>
<section><h2>On the shelf</h2><p class="lede">Products I have used, with what is good, what is not, and how I got them.</p>${sampleNote(o)}
${shelf(reviews.slice(0, 3), s)}${reviews.length > 3 ? `<div class="row"><a class="btn" href="/reviews/">See all reviews</a></div>` : ''}</section>
<section class="brands"><h2>Make a video with Desk 9</h2><p class="lede">I make short vertical videos about tech products for Shorts, Reels and TikTok.</p><div class="row"><a class="btn" href="/brands/">Work with me</a></div></section>` },

  { path: '/reviews/', title: 'Reviews | Desk 9 Tech', desc: 'Every product that has spent time on the desk, with a plain verdict and how I got it.',
    body: (s, reviews, o) => `<div class="page"><h1>Reviews</h1>
<p class="lede">Everything here has been on my desk. Each one gets a plain verdict: keep it, only if, or skip it.</p>${sampleNote(o)}
${shelf(reviews, s)}
<div class="two" style="margin-top:88px"><div><h3>How I got it is always listed</h3><p>Every review says whether I bought the product, borrowed it, or was sent it by the brand.</p></div>
<div><h3>Affiliate links are marked</h3><p>If a link pays me a commission, it says so right beside the button. <a href="/disclosure/">Read the full disclosure</a>.</p></div></div></div>` },

  { path: '/brands/', title: 'Work with me | Desk 9 Tech', desc: 'Short vertical videos about tech products, for brands.',
    body: s => `<section class="brands" style="min-height:70vh"><h1>Work with me</h1>
<p class="lede">Have a tech product that needs a clear, quick video? Send me what it is and what you want people to understand about it.</p>
<div class="two"><div><h3>What I make</h3><p>Vertical videos for YouTube Shorts, Instagram Reels and TikTok. Explainers, product demos and clips for your own channels.</p></div>
<div><h3>What to send</h3><p>A link to the product, where the video will run, when you need it, and your budget if you have one.</p></div>
<div><h3>What stays the same</h3><p>Paid videos and free products are labelled. Paying for a video does not buy a review verdict.</p></div>
<div><h3>Email</h3><p class="mail"><a href="mailto:${esc(s.email)}">${esc(s.email)}</a></p></div></div></section>` },

  { path: '/disclosure/', title: 'Disclosure and privacy | Desk 9 Tech', desc: 'How Desk 9 Tech makes money, how products are labelled, and what this site collects.',
    body: (s, reviews) => { const aff = reviews.some(r => r.links.some(l => l.affiliate)); return `<div class="page prose"><h1>Disclosure and privacy</h1>
<h2>Affiliate links</h2><p>Some links on this site ${aff ? 'are' : 'may in future be'} affiliate links. If you buy through one, I may earn a commission at no extra cost to you. Each one is marked "Affiliate link" beside the button.${aff ? '' : ' There are none on the site today.'}</p>
${s.amazonAssociate ? '<p>As an Amazon Associate I earn from qualifying purchases.</p>' : ''}
<h2>Free products and paid work</h2><p>If a brand sent me a product or paid for a video, the review or the video says so.</p>
<h2>AI</h2><p>Some of my videos use AI-made visuals or animation, and those are labelled where they are posted. Products in the reviews are ones I have used myself.</p>
<h2>Privacy</h2><p>This site sets no cookies, runs no analytics and has no sign-up forms. The company that hosts it may keep basic technical logs. Shops and social apps you visit from here have their own privacy policies.</p>
<h2>Contact</h2><p><a href="mailto:${esc(s.email)}">${esc(s.email)}</a></p></div>`; } },

  { path: '/404', title: 'Page not found | Desk 9 Tech', desc: '', body: () => `<div class="page"><h1>Nothing on this desk</h1><p class="lede">That page does not exist, or it moved.</p><div class="row"><a class="btn" href="/">Go to the home page</a><a class="btn" href="/reviews/">See the reviews</a></div></div>` },
];

export const nav = (s, here) => [['/reviews/', 'Reviews'], ['/#cable-check', 'Cable checker'], ...(s.shop ? [[s.shop, 'Shop']] : []), ['/brands/', 'Work with me']]
  .map(([h, t]) => `<a href="${esc(h)}"${h === here ? ' aria-current="page"' : ''}>${t}</a>`).join('');

export const header = (s, here, logo) => `<header><a class="brand" href="/"><img src="${logo}" alt="" width="40" height="40">Desk 9 Tech</a><nav aria-label="Main">${nav(s, here)}</nav></header>`;
export const footer = s => `<footer><nav aria-label="Footer"><a href="${web(s.youtube)}">YouTube</a><a href="${web(s.tiktok)}">TikTok</a><a href="${web(s.instagram)}">Instagram</a><a href="/disclosure/">Disclosure and privacy</a></nav><p>${esc(s.email)}</p></footer>`;
