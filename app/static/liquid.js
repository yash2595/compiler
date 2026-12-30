"use strict";
/* CodeArena v9 Liquid Arena Glass — scene parallax, card tilt + light
   tracking, sliding nav pill. Respects prefers-reduced-motion. */
(function () {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* floating orbs / shards parallax (mouse + gentle idle drift) */
  const layers = [...document.querySelectorAll(".orb,.shard")];
  if (layers.length && !reduced) {
    let tx = 0, ty = 0, cx = 0, cy = 0;
    window.addEventListener("pointermove", e => {
      tx = (e.clientX / window.innerWidth - .5) * 2;
      ty = (e.clientY / window.innerHeight - .5) * 2;
    }, { passive: true });
    (function loop(t) {
      cx += (tx - cx) * .045; cy += (ty - cy) * .045;
      layers.forEach((el, i) => {
        const depth = [26, 40, 18, 54, 14, 22, 34][i % 7];
        const drift = Math.sin(t / 2600 + i * 1.7) * 9;
        const base = el.classList.contains("shard-1") ? "rotate(18deg)"
          : el.classList.contains("shard-2") ? "rotate(-14deg)"
          : el.classList.contains("shard-3") ? "rotate(24deg)" : "";
        el.style.transform =
          `translate3d(${-cx * depth}px,${-cy * depth + drift}px,0) ${base}`;
      });
      requestAnimationFrame(loop);
    })(0);
  }

  /* card tilt + spotlight light-tracking (delegated, SPA-safe) */
  const TILT = ".mode-card,.feature-card,.contest-card,.stat-card";
  if (!reduced) {
    document.addEventListener("pointermove", e => {
      const card = e.target.closest && e.target.closest(TILT);
      document.querySelectorAll(TILT + ".tilting").forEach(c => {
        if (c !== card) { c.classList.remove("tilting"); c.style.transform = ""; }
      });
      if (!card) return;
      const r = card.getBoundingClientRect();
      const px = (e.clientX - r.left) / r.width;
      const py = (e.clientY - r.top) / r.height;
      card.style.setProperty("--mx", (px * 100) + "%");
      card.style.setProperty("--my", (py * 100) + "%");
      card.classList.add("tilting");
      card.style.transform =
        `perspective(900px) rotateX(${(.5 - py) * 7}deg) ` +
        `rotateY(${(px - .5) * 9}deg) translateY(-4px)`;
    }, { passive: true });
    document.addEventListener("pointerleave", () => {
      document.querySelectorAll(TILT + ".tilting").forEach(c => {
        c.classList.remove("tilting"); c.style.transform = "";
      });
    }, true);
  }

  /* sliding liquid nav pill */
  const nav = document.getElementById("mainNav");
  if (nav) {
    const pill = document.createElement("span");
    pill.className = "nav-pill"; pill.setAttribute("aria-hidden", "true");
    nav.prepend(pill);
    const place = () => {
      const active = nav.querySelector("a.active:not([hidden])");
      if (!active || active.offsetParent === null) { pill.style.opacity = "0"; return; }
      pill.style.width = active.offsetWidth + "px";
      pill.style.transform = `translateX(${active.offsetLeft}px)`;
      pill.style.opacity = "1";
    };
    new MutationObserver(place).observe(nav,
      { attributes: true, subtree: true, attributeFilter: ["class", "hidden"] });
    window.addEventListener("resize", place);
    window.addEventListener("hashchange", () => setTimeout(place, 60));
    setTimeout(place, 120);
  }
})();
