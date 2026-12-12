import { useEffect, useRef } from "react";

// A few slowly rising pixel "embers" behind the page. Pauses when the tab is hidden and is skipped
// entirely for people who asked their device for reduced motion.
export default function Stars() {
  const ref = useRef(null);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return undefined;
    const canvas = ref.current;
    const ctx = canvas.getContext("2d");
    let width = 0, height = 0, frame = 0, stars = [];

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
    function draw() {
      ctx.clearRect(0, 0, width, height);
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
