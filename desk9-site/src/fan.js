// The 3D hero: a fan of glass cards, each showing a frame from a Desk 9 video. Scrolling
// closes the fan onto the newest video. If WebGL is missing, the page keeps its still picture.
import {
  ACESFilmicToneMapping, CanvasTexture, Color, DirectionalLight, ExtrudeGeometry, Group, MathUtils, Mesh, MeshPhysicalMaterial,
  MeshStandardMaterial, PerspectiveCamera, PlaneGeometry, PMREMGenerator, Raycaster, Scene, Shape, SRGBColorSpace, Vector2, WebGLRenderer,
} from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

const COLS = 7, N = 14, W = 1, H = 16 / 9;
const { lerp, clamp, smoothstep, damp } = MathUtils;
const canvas = document.getElementById('fan');
const load = src => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = no; i.src = src; });

// One picture with rounded, softly outlined corners, so the card face matches its body.
const face = (img, x, y, w, h, px) => {
  const c = document.createElement('canvas');
  c.width = px; c.height = Math.round(px * H);
  const g = c.getContext('2d');
  g.beginPath(); g.roundRect(0, 0, c.width, c.height, px * .07); g.clip();
  g.filter = 'grayscale(1)';
  g.drawImage(img, x, y, w, h, 0, 0, c.width, c.height);
  g.filter = 'none'; g.strokeStyle = '#8c8c8c'; g.lineWidth = px * .014; g.stroke();
  const t = new CanvasTexture(c);
  t.colorSpace = SRGBColorSpace;
  return t;
};

async function start() {
  const renderer = new WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: 'low-power' });
  renderer.toneMapping = ACESFilmicToneMapping;
  const [atlas, front] = await Promise.all([load('/fan.webp'), load(canvas.dataset.front)]);
  const scene = new Scene(), camera = new PerspectiveCamera(30, 1, .1, 50), fan = new Group();
  const pmrem = new PMREMGenerator(renderer), room = new RoomEnvironment();
  scene.environment = pmrem.fromScene(room, .04).texture;
  scene.environmentIntensity = .55;
  room.dispose(); pmrem.dispose();
  const key = new DirectionalLight(0xffffff, 1.6);
  key.position.set(-3, 5, 6);
  scene.add(fan, key);

  // Slab with the same rounded corners as the picture on it, and a small bevel to catch the light.
  const c = .07, x = W / 2, y = H / 2, shape = new Shape();
  shape.moveTo(-x + c, -y).lineTo(x - c, -y).absarc(x - c, -y + c, c, -Math.PI / 2, 0).lineTo(x, y - c).absarc(x - c, y - c, c, 0, Math.PI / 2)
    .lineTo(-x + c, y).absarc(-x + c, y - c, c, Math.PI / 2, Math.PI).lineTo(-x, -y + c).absarc(-x + c, -y + c, c, Math.PI, Math.PI * 1.5);
  const body = new ExtrudeGeometry(shape, { depth: .02, bevelSize: .008, bevelThickness: .008, bevelSegments: 2, curveSegments: 8 }).translate(0, 0, -.01);
  const plane = new PlaneGeometry(W, H);
  const edge = new MeshStandardMaterial({ color: 0xd8d8d8, metalness: .9, roughness: .28 });
  const cw = atlas.width / COLS, ch = atlas.height / (N / COLS), aniso = renderer.capabilities.getMaxAnisotropy();
  const cards = Array.from({ length: N }, (_, i) => {
    const map = i === N - 1 ? face(front, 0, 0, front.width, front.height, 720) : face(atlas, i % COLS * cw, Math.floor(i / COLS) * ch, cw, ch, 300);
    map.anisotropy = aniso;
    const glass = new MeshPhysicalMaterial({ color: 0x050505, emissive: new Color(0xffffff), emissiveMap: map, emissiveIntensity: .8, map, transparent: true, roughness: .5, envMapIntensity: .5, clearcoat: .6, clearcoatRoughness: .12 });
    const card = new Group(), picture = new Mesh(plane, glass);
    picture.position.z = .0205;
    card.add(new Mesh(body, edge), picture);
    card.userData = { lift: 0, i };
    fan.add(card);
    return card;
  });

  const calm = matchMedia('(prefers-reduced-motion: reduce)');
  const stage = document.querySelector('.stage'), pointer = new Vector2(9, 9), ray = new Raycaster();
  let phone, vw, vh, left, column, shut = 0, open = calm.matches ? 1 : 0, px = 0, py = 0, last = 0, shown = false, visible = true;

  const size = () => {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.position.z = 9;
    camera.updateProjectionMatrix();
    vh = 2 * 9 * Math.tan(MathUtils.degToRad(15)); vw = vh * camera.aspect;
    phone = w <= 860;
    // Where the headline ends and how wide the page column is, in scene units, so the fan never sits behind the words.
    const words = document.createRange();
    words.selectNodeContents(document.querySelector('.stage h1'));
    const unit = vw / w, end = Math.max(...[...words.getClientRects()].map(b => b.right));
    left = (end + 28 - w / 2) * unit; column = Math.min(1200, w - 40) * unit;
  };
  const scrolled = () => clamp(-stage.getBoundingClientRect().top / (stage.offsetHeight - innerHeight || 1), 0, 1);

  const draw = now => {
    const dt = Math.min((now - last) / 1000, .05); last = now;
    const target = scrolled();
    if (calm.matches) { shut = target > .5 ? 1 : 0; open = 1; }
    else { shut = damp(shut, target, 9, dt); open = damp(open, 1, 2.6, dt); }
    const s = smoothstep(shut, .08, .92);
    const hover = matchMedia('(hover: hover)').matches && Math.abs(pointer.x) <= 1 && !calm.matches;
    px = damp(px, hover ? pointer.x : 0, 4, dt); py = damp(py, hover ? pointer.y : 0, 4, dt);

    let hit = null;
    if (hover && s < .5) { ray.setFromCamera(pointer, camera); hit = ray.intersectObjects(fan.children)[0]?.object.parent; }

    // Fan pivot when open, card position when shut: beside the words on a wide screen, clear of them on a phone.
    const R = phone ? 2.1 : 2.5, scale = phone ? Math.min(vw / 4.7, .8) : Math.min(1.05, (vw / 2 - left) / 4.9);
    const fx = phone ? .02 * vw : left + 2.74 * scale, fy = phone ? -.44 * vh : -.42 * vh;
    const sx = phone ? 0 : .28 * column, sy = phone ? .12 * vh : -.01 * vh, ss = phone ? Math.min(1.35, vh * .27) : Math.min(1.95, vh * .4);
    const idle = calm.matches ? 0 : Math.sin(now / 2600) * .018;
    fan.rotation.set(-py * .05, px * .09, 0);
    for (const card of cards) {
      const d = card.userData, u = d.i / (N - 1), back = N - 1 - d.i;
      d.lift = damp(d.lift, card === hit ? 1 : 0, 10, dt);
      const spread = phone ? [.95, -.8] : [.9, -.85];
      const a = lerp(spread[0], spread[1], u) * open + idle * (u - .3) * 3, r = R + d.lift * .28;
      card.position.set(lerp(fx - Math.sin(a) * r * scale, sx - back * .012, s), lerp(fy + Math.cos(a) * r * scale, sy + back * .012, s), lerp((d.i - N) * .07, -back * .05, s));
      card.rotation.set(0, lerp(.55, .22, s), lerp(a, 0, s));
      card.scale.setScalar(lerp(scale, ss, s));
    }
    renderer.render(scene, camera);
    if (!shown) { shown = true; canvas.parentElement.classList.add('live'); }
  };

  const run = () => renderer.setAnimationLoop(visible && !calm.matches ? draw : null);
  const still = () => { if (calm.matches) draw(performance.now()); };
  await document.fonts.ready;
  size(); draw(performance.now()); run();
  new ResizeObserver(() => { size(); draw(performance.now()); }).observe(canvas);
  new IntersectionObserver(([e]) => { visible = e.isIntersecting; run(); }).observe(canvas);
  addEventListener('scroll', still, { passive: true });
  calm.addEventListener('change', () => { run(); still(); });
  addEventListener('pointermove', e => { if (e.pointerType === 'mouse') pointer.set(e.clientX / innerWidth * 2 - 1, 1 - e.clientY / innerHeight * 2); }, { passive: true });
  document.documentElement.addEventListener('pointerleave', () => pointer.set(9, 9));
  canvas.addEventListener('webglcontextlost', () => { canvas.parentElement.classList.remove('live'); renderer.setAnimationLoop(null); });
}
if (canvas) start().catch(() => {});
