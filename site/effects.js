(() => {
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
  const finePointer = matchMedia('(hover: hover) and (pointer: fine)');

  function decorateWordmark(mark) {
    const glyphs = Array.from(mark.textContent.trim(), (letter, index) => {
      const glyph = document.createElement('span');
      glyph.className = 'scan-glyph';
      glyph.textContent = letter;
      glyph.style.setProperty('--scan-delay', `${.25 + index * .24}s`);
      glyph.addEventListener('pointerenter', event => {
        if (event.pointerType === 'mouse' && !reducedMotion.matches) glyph.dataset.active = '';
      });
      glyph.addEventListener('pointerleave', () => delete glyph.dataset.active);
      return glyph;
    });
    mark.replaceChildren(...glyphs);

    const measure = () => {
      for (const glyph of glyphs) {
        const { width, height } = glyph.getBoundingClientRect();
        glyph.dataset.size = `${Math.round(width)}×${Math.round(height)}`;
      }
    };
    measure();
    if ('ResizeObserver' in window) new ResizeObserver(measure).observe(mark);
  }

  function startParticles(canvas) {
    const context = canvas.getContext('2d');
    if (!context) return;

    // Adapted from the LabPulse particle layer: render a cached halo with depth-based parallax.
    const sprite = document.createElement('canvas');
    sprite.width = sprite.height = 24;
    const paint = sprite.getContext('2d');
    const halo = paint.createRadialGradient(12, 12, 0, 12, 12, 12);
    halo.addColorStop(0, '#e0ffd5');
    halo.addColorStop(.24, '#b1f6cbad');
    halo.addColorStop(1, '#88dea600');
    paint.fillStyle = halo;
    paint.fillRect(0, 0, 24, 24);

    const particles = Array.from({ length: 94 }, () => ({
      x: Math.random(), y: Math.random(), depth: .25 + Math.random() * .75,
      radius: 1.5 + Math.random() * 3.8, brightness: .25 + Math.random() * .56,
      drift: (Math.random() - .5) * .012,
    }));
    const pointer = { x: 0, y: 0 };
    const offset = { x: 0, y: 0 };
    let width = 0;
    let height = 0;
    let elapsed = 0;
    let last = null;
    let frame = 0;

    function draw(now) {
      frame = 0;
      const moving = finePointer.matches && !reducedMotion.matches && !document.hidden;
      const dt = moving && last !== null ? Math.min((now - last) / 1000, .05) : 0;
      last = moving ? now : null;
      elapsed += dt;
      const ease = 1 - Math.exp(-7 * dt);
      offset.x += (pointer.x - offset.x) * ease;
      offset.y += (pointer.y - offset.y) * ease;
      context.clearRect(0, 0, width, height);
      const count = width < 600 ? 44 : particles.length;
      for (let index = 0; index < count; index += 1) {
        const particle = particles[index];
        const x = particle.x + elapsed * particle.drift * particle.depth;
        const y = particle.y - elapsed * .0035 * particle.depth;
        const size = particle.radius * (.65 + particle.depth);
        context.globalAlpha = particle.brightness;
        context.drawImage(sprite, (x - Math.floor(x)) * width + offset.x * particle.depth * 15 - size / 2,
          (y - Math.floor(y)) * height + offset.y * particle.depth * 10 - size / 2, size, size);
      }
      context.globalAlpha = 1;
      if (moving) frame = requestAnimationFrame(draw);
    }

    function centerPointer() {
      pointer.x = pointer.y = 0;
    }

    function syncMotion() {
      cancelAnimationFrame(frame);
      last = null;
      if (reducedMotion.matches || !finePointer.matches) {
        centerPointer();
        offset.x = offset.y = 0;
      }
      draw(performance.now());
    }

    function resize() {
      width = canvas.clientWidth;
      height = canvas.clientHeight;
      const ratio = Math.min(devicePixelRatio || 1, 1.6);
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      syncMotion();
    }

    window.addEventListener('pointermove', event => {
      if (event.pointerType !== 'mouse' || !finePointer.matches || reducedMotion.matches || !width || !height) return;
      pointer.x = 2 * event.clientX / width - 1;
      pointer.y = 2 * event.clientY / height - 1;
    }, { passive: true });
    document.documentElement.addEventListener('pointerleave', centerPointer);
    window.addEventListener('blur', centerPointer);
    window.addEventListener('resize', resize, { passive: true });
    document.addEventListener('visibilitychange', syncMotion);
    reducedMotion.addEventListener('change', syncMotion);
    finePointer.addEventListener('change', syncMotion);
    resize();
  }

  function revealContestCards() {
    if (reducedMotion.matches || !('IntersectionObserver' in window)) return;
    // As on MYPAGE, play the reveal once when a panel first enters the viewport.
    const observer = new IntersectionObserver((entries, current) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add('entered');
        current.unobserve(entry.target);
      }
    }, { threshold: .12 });
    document.querySelectorAll('.contest').forEach(card => observer.observe(card));
  }

  decorateWordmark(document.querySelector('[data-scan-text]'));
  startParticles(document.getElementById('page-particles'));
  revealContestCards();
})();
