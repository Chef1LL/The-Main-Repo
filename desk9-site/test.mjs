// node --test desk9-site/test.mjs
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { check, pages } from './src/pages.mjs';

const dir = new URL('.', import.meta.url).pathname;
const site = JSON.parse(readFileSync(dir + 'content/site.json'));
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
