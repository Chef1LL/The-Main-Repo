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

const emptyShelf = () => `<div class="empty">${icons.headphones}${icons.keyboard}${icons.phone}</div>
<div class="under"><h3>The shelf is empty for now</h3><p class="lede">A product goes up here only after it has spent real time on my desk. Until then, there are <a href="/videos/">the videos</a>.</p></div>`;

const shelf = reviews => reviews.length ? `<ul class="shelf">${reviews.map(item).join('')}</ul>` : emptyShelf();
const sampleNote = o => o.sample ? `<p class="sample">These three are samples to show the layout. They are not real products or real reviews, and they are left out of the live site.</p>` : '';
const opts = (name, all, on) => `<div class="opts">${all.map(([v, t]) => `<label><input type="radio" name="${name}" value="${v}" id="${name}-${v.replace('.', '')}"${v === on ? ' checked' : ''}><span>${t}</span></label>`).join('')}</div>`;


const cableTool = `<section class="check" id="cable-check"><h2>Check the cable in your hand</h2>
<p class="lede">Two cables can look identical and be over 80 times apart in speed. Look at the plug or the box, then pick what is printed there.</p>
<form id="cable"><fieldset><legend>Watts</legend>${opts('watts', [['none', 'No number'], ['60', '60W'], ['240', '240W']], '60')}</fieldset>
<fieldset><legend>Speed</legend>${opts('speed', [['0.48', 'No number'], ['5', '5 Gbps'], ['10', '10 Gbps'], ['20', '20 Gbps'], ['40', '40 Gbps'], ['80', '80 Gbps']], '0.48')}</fieldset></form>
<div class="result" aria-live="polite"><div><h3 id="p-title"></h3><p id="p-text"></p></div><div><h3>Moving a 100 GB folder, at best</h3><p id="s-text"></p><ul class="bars" id="bars" style="margin-top:18px"></ul></div></div>
<p class="fine">Times use each cable's top rated speed. Real copies take longer, and your devices need to support the speed too. Ratings come from the <a href="https://www.usb.org/cable_connector">USB Implementers Forum</a>.</p></section>`;
const tools = { cable: cableTool };

export function checkTopic(t) {
  for (const k of ['slug', 'name', 'title', 'desc', 'videos', 'points']) if (!t[k]?.length) throw new Error(`Topic "${t.name ?? t.slug}" is missing "${k}"`);
  if (!/^[a-z0-9-]+$/.test(t.slug)) throw new Error(`Topic slug "${t.slug}" can only use a-z, 0-9 and dashes`);
  if (t.tool && !tools[t.tool]) throw new Error(`Unknown tool "${t.tool}"`);
}

const topicPath = t => `/videos/${t.slug}/`;
const still = v => `<span class="frame"><img class="still" src="${esc(v.still)}" alt="" width="720" height="1280"></span>`;
const topicCard = t => `<li><a class="topic" href="${topicPath(t)}">${still(t.videos[0])}<div><h2>${esc(t.name)}</h2><p class="lede">${esc(t.desc)}</p></div></a></li>`;
const video = v => `<div class="video"><a class="play" href="${web(v.youtube)}" aria-label="Watch ${esc(v.title)} on YouTube">${still(v)}<svg viewBox="0 0 96 96" aria-hidden="true"><circle cx="48" cy="48" r="44"/><path d="M39 30v36l30-18z"/></svg></a>
<div><h2>${esc(v.title)}</h2><p class="lede">${esc(v.length)}. ${esc(v.note)}</p><div class="row"><a class="btn" href="${web(v.youtube)}">Watch on YouTube</a>${v.tiktok ? `<a class="btn alt" href="${web(v.tiktok)}">TikTok</a>` : ''}${v.instagram ? `<a class="btn alt" href="${web(v.instagram)}">Instagram</a>` : ''}</div></div></div>`;

const topicPage = t => ({ path: topicPath(t), title: `${t.name} | Desk 9 Tech`, desc: t.desc,
  body: () => `<section class="topichead"><p><a href="/videos/">All videos</a></p><h1>${esc(t.title)}</h1>${t.videos.map(video).join('')}</section>
<section><h2>The short version</h2><dl class="points">${t.points.map(([h, b]) => `<div><dt>${esc(h)}</dt><dd>${esc(b)}</dd></div>`).join('')}</dl></section>
${t.tool ? tools[t.tool] : ''}` });

export const makePages = topics => [
  { path: '/', title: 'Desk 9 Tech: tech explained in under a minute', desc: 'Short videos that explain the chargers, cables and gadgets on your desk, minus the jargon.',
    body: () => { const t = topics[0], v = t.videos[0]; return `<div class="stage"><div class="view"><img class="flat" src="${esc(v.still)}" alt="" width="720" height="1280"><canvas id="fan" data-front="${esc(v.still)}" aria-hidden="true"></canvas></div>
<section class="panel"><div><h1>Tech explained in under a minute</h1>
<div class="row"><a class="btn" href="/videos/">Watch the videos</a></div></div></section>
<section class="panel"><div><h2>${esc(v.title)}</h2><p class="lede">${esc(t.desc)}</p>
<div class="row"><a class="btn" href="${topicPath(t)}">See the newest video</a></div></div></section></div>`; } },

  { path: '/videos/', title: 'Videos | Desk 9 Tech', desc: 'Every Desk 9 video, grouped by topic.',
    body: () => `<div class="page"><h1>Videos</h1><p class="lede">Pick a topic for the video, the short version and anything useful to go with it.</p>
<ul class="topics">${topics.map(topicCard).join('')}</ul></div>` },
  ...topics.map(topicPage),

  { path: '/reviews/', title: 'Reviews | Desk 9 Tech', desc: 'Every product that has spent time on the desk, with a plain verdict and how I got it.',
    body: (s, reviews, o) => `<div class="page"><h1>Reviews</h1>
<p class="lede">Everything here has been on my desk. Each one gets a plain verdict: keep it, only if, or skip it.</p>${sampleNote(o)}
${shelf(reviews)}
<div class="two far"><div><h3>How I got it is always listed</h3><p>Every review says whether I bought the product, borrowed it, or was sent it by the brand.</p></div>
<div><h3>Affiliate links are marked</h3><p>If a link pays me a commission, it says so right beside the button. <a href="/disclosure/">Read the full disclosure</a>.</p></div></div></div>` },

  { path: '/brands/', title: 'Work with me | Desk 9 Tech', desc: 'Short vertical videos about tech products, for brands.',
    body: s => `<section class="brands"><div class="work"><div><h1>Work with me</h1>
<p class="lede">Have a tech product that needs a clear, quick video? Send me what it is and what you want people to understand about it.</p>
<p class="mail"><a href="mailto:${esc(s.email)}">${esc(s.email)}</a></p>
${s.joinbrands ? `<div class="row"><a class="btn" href="${web(s.joinbrands)}">Hire me on JoinBrands</a></div>` : ''}</div>
<img class="portrait" src="/portrait.webp" alt="The creator behind Desk 9 Tech, in black glasses and a dark T-shirt" width="720" height="866"></div></section>
<section><dl class="points"><div><dt>What I make</dt><dd>Vertical videos for YouTube Shorts, Instagram Reels and TikTok. Explainers, product demos and clips for your own channels.</dd></div>
<div><dt>What to send</dt><dd>A link to the product, the deliverables you need (how many videos, how long, extra hooks, photos or raw footage), where they will run and for how long, your deadline, and your budget if you have one.</dd></div>
<div><dt>What stays the same</dt><dd>Paid videos and free products are labelled. Paying for a video does not buy a review verdict.</dd></div></dl></section>` },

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

export const nav = (s, here) => [['/videos/', 'Videos'], ['/reviews/', 'Reviews'], ...(s.shop ? [[s.shop, 'Shop']] : []), ['/brands/', 'Work with me']]
  .map(([h, t]) => `<a href="${esc(h)}"${h === here ? ' aria-current="page"' : h !== '/' && here?.startsWith(h) ? ' aria-current="true"' : ''}>${t}</a>`).join('');

export const header = (s, here, logo) => `<header><a class="brand" href="/"><img src="${logo}" alt="" width="40" height="40">Desk 9 Tech</a><nav aria-label="Main">${nav(s, here)}</nav></header>`;
export const footer = s => `<footer><nav aria-label="Footer"><a href="${web(s.youtube)}">YouTube</a><a href="${web(s.tiktok)}">TikTok</a><a href="${web(s.instagram)}">Instagram</a><a href="/disclosure/">Disclosure and privacy</a></nav><p>${esc(s.email)}</p></footer>`;
