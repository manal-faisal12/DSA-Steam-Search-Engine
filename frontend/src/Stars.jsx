import PixelArt from "./Sprites";
import { useEffect, useRef } from "react";

// A few slowly rising pixel "embers" behind the page. Pauses when the tab is hidden and is skipped
// entirely for people who asked their device for reduced motion.
export default function Stars() {
  const ref = useRef(null);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return undefined;
    const canvas = ref.current;
    const ctx = canvas.getContext("2d");
    let width = 0, height = 0, frame = 0, stars = [], streaks = [], nextStreak = 0;

    function reset() {
      const ratio = Math.min(window.devicePixelRatio || 1, 1.5);
      width = canvas.width = Math.floor(window.innerWidth * ratio);
      height = canvas.height = Math.floor(window.innerHeight * ratio);
      const count = window.innerWidth < 700 ? 26 : 55;
      stars = Array.from({ length: count }, () => ({
        x: Math.random() * width, y: Math.random() * height, size: (Math.random() * 2 + 1.2) * ratio,
        speed: (Math.random() * 0.22 + 0.06) * ratio, alpha: Math.random() * 0.5 + 0.15,
        color: Math.random() < 0.7 ? "140,255,63" : "177,140,255",
      }));
    }
    function spawnStreak(now) {
      const ratio = Math.min(window.devicePixelRatio || 1, 1.5);
      streaks.push({ x: width * (0.35 + Math.random() * 0.65), y: -10, vx: -(5 + Math.random() * 3) * ratio, vy: (3 + Math.random() * 2) * ratio, life: 1, tail: (70 + Math.random() * 60) * ratio, ratio });
      nextStreak = now + 2500 + Math.random() * 3500;
    }
    function draw(now = performance.now()) {
      ctx.clearRect(0, 0, width, height);
      if (now > nextStreak) spawnStreak(now);
      streaks = streaks.filter((t) => t.life > 0 && t.y < height + 40 && t.x > -80);
      for (const t of streaks) {
        t.x += t.vx; t.y += t.vy; t.life -= 0.006;
        const len = Math.hypot(t.vx, t.vy);
        const tx = t.x - (t.vx / len) * t.tail, ty = t.y - (t.vy / len) * t.tail;
        const grad = ctx.createLinearGradient(t.x, t.y, tx, ty);
        grad.addColorStop(0, `rgba(230,255,210,${Math.max(t.life, 0)})`);
        grad.addColorStop(1, "rgba(140,255,63,0)");
        ctx.strokeStyle = grad; ctx.lineWidth = 2 * t.ratio; ctx.lineCap = "round";
        ctx.beginPath(); ctx.moveTo(t.x, t.y); ctx.lineTo(tx, ty); ctx.stroke();
      }
      for (const star of stars) {
        star.y -= star.speed;
        if (star.y < -4) { star.y = height + 4; star.x = Math.random() * width; }
        ctx.fillStyle = `rgba(${star.color},${star.alpha})`;
        ctx.fillRect(star.x, star.y, star.size, star.size);
      }
      frame = requestAnimationFrame(draw);
    }
    function onVisibility() {
      cancelAnimationFrame(frame);
      if (!document.hidden) draw();
    }
    reset();
    draw();
    window.addEventListener("resize", reset);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", reset);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);
  return <canvas ref={ref} className="stars" aria-hidden="true" />;
}

const LAND = (
  <svg viewBox="0 0 400 200" preserveAspectRatio="none" aria-hidden="true">
    <path d="M30 60 q30-30 70-10 q25 15 10 45 q-20 25-50 15 q-35-10-30-50z" />
    <path d="M150 110 q25-15 45 5 q15 25-5 55 q-25 15-35-10 q-10-30-5-50z" />
    <path d="M230 40 q40-20 80 5 q30 25 5 45 q-35 15-60-5 q-30-20-25-45z" />
    <path d="M320 120 q30-10 50 15 q5 25-20 35 q-30 0-30-25 q-5-15 0-25z" />
    <path d="M90 150 q20-5 30 10 q-5 20-25 20 q-15-10-5-30z" />
  </svg>
);

// A drawn planet (original art) sitting low in the corner, slowly turning, plus a small moon.
export function Fleet() {
  return (
    <div className="space fleet" aria-hidden="true">
      <div className="flight f1"><PixelArt sprite="ship" className="fship" /><i className="laser" /><i className="laser l2" /></div>
      <div className="flight f2"><PixelArt sprite="ship" className="fship" /><i className="laser" /><i className="laser l2" /></div>
      <PixelArt sprite="console" className="gear fl1" />
      <PixelArt sprite="pad" className="gear fl2" />
      <PixelArt sprite="alien" className="gear fl3" />
      <PixelArt sprite="stick" className="gear fl4" />
      <PixelArt sprite="pad" className="gear fl5" />
      <PixelArt sprite="alien" className="gear fl6" />
    </div>
  );
}

export function Earth() {
  return (
    <div className="space" aria-hidden="true">
      <div className="moon" />
      <div className="earth">
        <div className="earth-land">{LAND}{LAND}</div>
        <div className="earth-shade" />
      </div>
    </div>
  );
}
