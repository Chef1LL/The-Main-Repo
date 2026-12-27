{
  const lamp = document.querySelector('.lampbtn');
  if (lamp) lamp.addEventListener('click', () => {
    const night = document.body.classList.toggle('night');
    lamp.setAttribute('aria-pressed', night);
  });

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
    const draw = () => {
      const w = form.elements.watts.value, g = form.elements.speed.value;
      document.getElementById('p-title').textContent = power[w][0];
      document.getElementById('p-text').textContent = power[w][1];
      document.getElementById('s-text').textContent = speed[g];
      document.getElementById('bars').innerHTML = speeds.map(([v, label]) =>
        `<li class="${v === g ? 'on' : ''}"><span>${label}</span><i style="--v:${seconds(v) / seconds(0.48) * 100}"></i><b>${nice(seconds(v))}</b></li>`).join('');
    };
    form.addEventListener('change', draw);
    form.addEventListener('submit', e => e.preventDefault());
    draw();
  }
}
