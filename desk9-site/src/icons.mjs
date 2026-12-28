// Desk objects from the Desk 9 banner. Each one stands on the bottom edge of its box.
const svg = (w, h, body, cls = '') =>
  `<svg class="obj ${cls}" viewBox="0 0 ${w} ${h}" style="--w:${w}" aria-hidden="true" fill="none" stroke="var(--fg)" stroke-width="12" stroke-linecap="round" stroke-linejoin="round">${body}</svg>`;
const paper = 'var(--panel)', sun = 'var(--mid)', ink = 'var(--fg)', orange = 'var(--mid)';

export const icons = {
  speaker: svg(160, 236, `<rect x="6" y="6" width="148" height="224" rx="20" fill="${paper}"/><circle cx="80" cy="56" r="25" fill="${ink}" stroke="none"/><circle cx="80" cy="146" r="42" fill="${sun}"/>`),
  charger: svg(88, 98, `<path d="M30 28V8M58 28V8"/><rect x="6" y="30" width="76" height="62" rx="12" fill="${sun}"/>`),
  laptop: svg(304, 176, `<rect x="42" y="6" width="220" height="146" rx="12" fill="${paper}"/><path d="M90 54h86M90 88h126" stroke="${orange}"/><path d="M8 168h288" stroke-width="16"/>`),
  lamp: svg(262, 262, `<path d="M58 246V92a86 86 0 0 1 172 0v36"/><rect class="bulb" x="203" y="132" width="54" height="86" rx="22" fill="${sun}"/><path d="M10 254h98" stroke-width="16"/>`),
  plant: svg(106, 234, `<path d="M52 130C52 84 14 74 14 28M52 130C52 74 98 64 98 8"/><path d="M16 138h72l12 90H4z" fill="${paper}"/>`),
  cable: svg(190, 120, `<path d="M44 74v-8c0-34 24-52 52-52s50 18 50 52v8"/><rect x="24" y="74" width="40" height="40" rx="8" fill="${sun}"/><rect x="126" y="74" width="40" height="40" rx="8" fill="${sun}"/>`),
  headphones: svg(190, 190, `<path d="M28 128V92a67 67 0 0 1 134 0v36"/><rect x="8" y="112" width="44" height="72" rx="16" fill="${sun}"/><rect x="138" y="112" width="44" height="72" rx="16" fill="${sun}"/>`),
  phone: svg(110, 196, `<rect x="6" y="6" width="98" height="184" rx="18" fill="${paper}"/><path d="M42 30h26" stroke-width="8"/><path d="M32 150h46" stroke="${orange}"/>`),
  keyboard: svg(270, 92, `<rect x="6" y="14" width="258" height="72" rx="14" fill="${paper}"/><path d="M36 40h4M72 40h4M108 40h4M144 40h4M180 40h4M216 40h16M72 62h110"/>`),
  box: svg(180, 150, `<rect x="6" y="40" width="168" height="104" rx="10" fill="${paper}"/><path d="M6 78h168M90 40v38"/><path d="M58 40c-22-34 22-44 32 0 10-44 54-34 32 0" />`),
};
