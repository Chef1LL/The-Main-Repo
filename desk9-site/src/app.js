import { gsap } from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';
import { SplitText } from 'gsap/SplitText';

gsap.registerPlugin(ScrollTrigger, SplitText);

// Motion only runs for people who have not asked for less of it. Without it, or
// without JavaScript, every page is complete and readable as plain HTML.
gsap.matchMedia().add('(prefers-reduced-motion: no-preference)', () => {
  // Staggered reveal: headline words rise in one after another, then what follows them.
  const reveal = (el, scrollTrigger) => {
    const split = SplitText.create(el, { type: 'words', mask: 'words', wordsClass: 'word' });
    const after = [...el.parentElement.children].filter(n => n !== el && n.matches('.lede, .row, .mail'));
    const tl = gsap.timeline({ scrollTrigger }).from(split.words, { yPercent: 110, duration: .9, ease: 'power4.out', stagger: .07 });
    if (after.length) tl.from(after, { y: 18, autoAlpha: 0, duration: .6, ease: 'power2.out', stagger: .08 }, '-=.55');
  };
  document.querySelectorAll('h1').forEach(h => reveal(h));
  document.querySelectorAll('main h2').forEach(h => { if (!h.closest('.prose, a')) reveal(h, { trigger: h, start: 'top 88%', once: true }); });
  document.querySelectorAll('.points').forEach(d => gsap.from(d.children, { y: 28, autoAlpha: 0, duration: .7, ease: 'power3.out', stagger: .1, scrollTrigger: { trigger: d, start: 'top 85%', once: true } }));

  // Scroll-linked motion: pictures drift inside their frames as the page moves.
  document.querySelectorAll('.frame img').forEach(img => gsap.fromTo(img, { yPercent: -5 }, { yPercent: 5, ease: 'none', scrollTrigger: { trigger: img.parentElement, start: 'top bottom', end: 'bottom top', scrub: true } }));

  // Micro-interaction: a video leans toward the pointer.
  if (matchMedia('(hover: hover)').matches) document.querySelectorAll('.topic, .play').forEach(card => {
    const f = card.querySelector('.frame');
    gsap.set(f, { transformPerspective: 700 });
    const rx = gsap.quickTo(f, 'rotationX', { duration: .4 }), ry = gsap.quickTo(f, 'rotationY', { duration: .4 });
    card.addEventListener('pointermove', e => {
      const r = f.getBoundingClientRect();
      ry(gsap.utils.clamp(-1, 1, (e.clientX - r.x) / r.width * 2 - 1) * 9);
      rx(gsap.utils.clamp(-1, 1, (e.clientY - r.y) / r.height * 2 - 1) * -7);
    });
    card.addEventListener('pointerleave', () => { rx(0); ry(0); });
  });
});

{
  const form = document.getElementById('cable');
  if (form) {
    const speeds = [['0.48', 'No number'], ['5', '5 Gbps'], ['10', '10 Gbps'], ['20', '20 Gbps'], ['40', '40 Gbps'], ['80', '80 Gbps']];
    const seconds = g => 100 * 8 / Number(g); // 100 GB file at the cable's top rate
    const nice = s => s >= 90 ? `${Math.round(s / 60)} min` : `${Math.round(s)} s`;
    const power = {
      none: ['No power rating shown', 'Certified cables show 60W or 240W. Without a mark, check the listing or the box before you use it with a big laptop charger.'],
      60: ['Good for up to 60 watts', 'Fine for phones, tablets and many slim laptops. A bigger laptop charger will be held back to 60 watts.'],
      240: ['Good for up to 240 watts', 'The top USB-C power rating. The cable will not be what slows your charging.'],
    };
    const speed = {
      '0.48': 'With no speed number, plan for USB 2.0: about 480 megabits a second. Fine for charging, slow for moving big files.',
      5: 'Fine for everyday drives and backups.', 10: 'A good match for most portable SSDs.', 20: 'Fast enough for quick external SSDs.',
      40: 'Made for the fastest external drives and docks.', 80: 'The fastest rating here. Your laptop and drive need to support it too.',
    };
    const bars = document.getElementById('bars');
    bars.innerHTML = speeds.map(([v, label]) =>
      `<li><span>${label}</span><i style="--v:${seconds(v) / seconds(0.48) * 100}"></i><b>${nice(seconds(v))}</b></li>`).join('');
    const draw = () => {
      const w = form.elements.watts.value, g = form.elements.speed.value;
      document.getElementById('p-title').textContent = power[w][0];
      document.getElementById('p-text').textContent = power[w][1];
      document.getElementById('s-text').textContent = speed[g];
      [...bars.children].forEach((li, i) => li.classList.toggle('on', speeds[i][0] === g));
    };
    form.addEventListener('change', draw);
    form.addEventListener('submit', e => e.preventDefault());
    draw();
  }
}
