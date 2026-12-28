// node --test desk9-site/test.mjs
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import { check, checkTopic, makePages } from './src/pages.mjs';

const dir = new URL('.', import.meta.url).pathname;
const site = JSON.parse(readFileSync(dir + 'content/site.json'));
const topics = JSON.parse(readFileSync(dir + 'content/topics.json'));
const pages = makePages(topics);
const review = { slug: 'x', name: 'X <b>', icon: 'charger', verdict: 'Keep it', summary: 's', good: [], bad: [], got: 'Bought it myself', used: '1 week', links: [{ shop: 'S', url: 'https://example.com', affiliate: true }] };
const render = (path, reviews, s = site) => pages.find(p => p.path === path).body(s, reviews, {});

test('the live site never contains sample reviews', () => {
  execFileSync('node', [dir + 'build.mjs']);
  for (const f of ['index.html', 'reviews/index.html']) assert.doesNotMatch(readFileSync(dir + 'dist/' + f, 'utf8'), /sample/i);
});
test('affiliate links are labelled and marked sponsored', () => {
  const html = render('/reviews/', [review]);
  assert.match(html, /rel="sponsored nofollow noopener"/);
  assert.match(html, /Affiliate link</);
  assert.doesNotMatch(render('/reviews/', [{ ...review, links: [{ ...review.links[0], affiliate: false }] }]), /sponsored/);
});
test('review text is escaped', () => assert.doesNotMatch(render('/reviews/', [review]), /X <b>/));
test('the disclosure page follows the links on the site', () => {
  assert.match(render('/disclosure/', []), /There are none on the site today/);
  assert.doesNotMatch(render('/disclosure/', [review]), /none on the site today/);
});
test('incomplete or unsafe reviews stop the build', () => {
  assert.throws(() => check({ ...review, got: undefined }), /got/);
  assert.throws(() => check({ ...review, links: [{ shop: 'S', url: 'https://a.b' }] }), /affiliate/);
  assert.throws(() => render('/reviews/', [{ ...review, links: [{ shop: 'S', url: 'javascript:alert(1)', affiliate: false }] }]), /http/);
});
test('every topic gets its own page, listed under Videos', () => {
  for (const { slug } of topics) {
    assert.match(readFileSync(dir + `dist/videos/${slug}/index.html`, 'utf8'), /youtube\.com/);
    assert.ok(render('/videos/', []).includes(`href="/videos/${slug}/"`));
  }
  assert.throws(() => checkTopic({ ...topics[0], slug: 'a/b' }), /slug/);
  assert.throws(() => checkTopic({ ...topics[0], videos: [] }), /videos/);
});
test('the JoinBrands link shows only when it is set', () => {
  assert.match(render('/brands/', []), /joinbrands\.com\/@desk9tech/);
  assert.doesNotMatch(render('/brands/', [], { ...site, joinbrands: '' }), /JoinBrands/);
});
test('pictures and scripts the pages ask for are in the build', () => {
  for (const page of ['index.html', 'videos/index.html', ...topics.map(t => `videos/${t.slug}/index.html`)]) {
    const html = readFileSync(dir + 'dist/' + page, 'utf8');
    for (const [, f] of html.matchAll(/(?:src|data-front)="(\/[^"]+)"/g)) assert.ok(existsSync(dir + 'dist' + f), `${page} needs ${f}`);
  }
  assert.match(readFileSync(dir + 'dist/index.html', 'utf8'), /fan\.js/);
  assert.doesNotMatch(readFileSync(dir + 'dist/videos/index.html', 'utf8'), /fan\.js/);
});
