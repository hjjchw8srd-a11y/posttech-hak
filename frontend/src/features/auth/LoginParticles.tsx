import { useEffect, useRef } from "react";

type Dot = {
  x: number;
  y: number;
  radius: number;
  color: string;
  phase: number;
  direction: number;
  offsetX: number;
  offsetY: number;
};

function dot(x: number, y: number, radius: number, color: string, direction = 0): Dot {
  return {
    x, y, radius, color,
    phase: Math.random() * Math.PI * 2,
    direction,
    offsetX: 0,
    offsetY: 0,
  };
}

function createDots(width: number, height: number) {
  const dots: Dot[] = [];
  const ambientCount = Math.min(115, Math.ceil(width * height / 11500));
  for (let index = 0; index < ambientCount; index += 1) {
    dots.push(dot(
      Math.random() * width,
      Math.random() * height,
      0.7 + Math.random() * 1.1,
      "rgba(45, 99, 164, 0.30)",
    ));
  }

  const compact = width < 760;
  const waveWidth = compact ? width * 0.59 : Math.min(width * 0.36, height * 0.82);
  const waveHeight = height * (compact ? 0.35 : 0.54);
  const bands = compact ? 9 : 15;
  const pointsPerBand = compact ? 16 : 21;

  for (const side of [-1, 1]) {
    const centerX = width * (0.5 + side * (compact ? 0.47 : 0.34));
    const centerY = height * (0.53 + side * 0.13);
    for (let band = 0; band < bands; band += 1) {
      const across = band / (bands - 1) - 0.5;
      for (let point = 0; point < pointsPerBand; point += 1) {
        const along = point / (pointsPerBand - 1);
        const spread = 0.26 + 0.74 * Math.sin(along * Math.PI);
        const sweep = side * Math.sin(along * Math.PI * 2 - 0.7 + across) * 0.22;
        const x = centerX + waveWidth * (along - 0.5 + 0.13 * across) + Math.random() * 5;
        const y = centerY + waveHeight * (across * spread + sweep) + Math.random() * 5;
        const size = Math.random();
        const color = size > 0.9 ? "rgba(22, 76, 148, 0.58)" : "rgba(48, 109, 178, 0.36)";
        dots.push(dot(x, y, 0.8 + size ** 2 * 1.18, color, side));
      }
    }
  }

  return dots;
}

export function LoginParticles() {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || typeof ResizeObserver === "undefined") return;
    const context = canvas.getContext("2d");
    if (!context) return;

    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    const paintInterval = 1000 / 30;
    const pointerRadius = 112;
    const maxPush = 48;
    let dots: Dot[] = [];
    let width = 0;
    let height = 0;
    let lastPaint = 0;
    let frame = 0;
    let pointer: { x: number; y: number } | null = null;

    const paint = (elapsed: number, response = 1) => {
      context.clearRect(0, 0, width, height);
      const driftX = Math.sin(elapsed * 0.14) * 22;
      const driftY = Math.sin(elapsed * 0.11) * 16;
      for (const point of dots) {
        const x = point.x + point.direction * driftX + Math.cos(elapsed * 0.18 + point.phase) * 12;
        const y = point.y + point.direction * driftY + Math.sin(elapsed * 0.14 + point.phase) * 12;
        let pushX = 0;
        let pushY = 0;
        if (pointer) {
          const dx = x - pointer.x;
          const dy = y - pointer.y;
          const distance = Math.hypot(dx, dy);
          if (distance < pointerRadius) {
            const push = maxPush * (1 - distance / pointerRadius) ** 2;
            pushX = push * (distance ? dx / distance : Math.cos(point.phase));
            pushY = push * (distance ? dy / distance : Math.sin(point.phase));
          }
        }
        point.offsetX += (pushX - point.offsetX) * response;
        point.offsetY += (pushY - point.offsetY) * response;
        context.beginPath();
        context.arc(x + point.offsetX, y + point.offsetY, point.radius, 0, Math.PI * 2);
        context.fillStyle = point.color;
        context.fill();
      }
    };

    const animate = (time: number) => {
      const interval = time - lastPaint;
      if (interval >= paintInterval) {
        lastPaint = time;
        paint(time / 1000, 1 - Math.exp(-interval / 150));
      }
      frame = window.requestAnimationFrame(animate);
    };

    const updateAnimation = () => {
      window.cancelAnimationFrame(frame);
      if (document.hidden || reducedMotion.matches) pointer = null;
      if (document.hidden || !width || !height) return;
      lastPaint = performance.now();
      paint(reducedMotion.matches ? 0 : lastPaint / 1000);
      if (!reducedMotion.matches) frame = window.requestAnimationFrame(animate);
    };

    const resize = () => {
      width = canvas.clientWidth;
      height = canvas.clientHeight;
      if (width && height) {
        const scale = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(4_000_000 / (width * height)));
        canvas.width = Math.round(width * scale);
        canvas.height = Math.round(height * scale);
        context.setTransform(scale, 0, 0, scale, 0, 0);
        dots = createDots(width, height);
      }
      updateAnimation();
    };

    const movePointer = (event: PointerEvent) => {
      if (event.pointerType === "touch" || reducedMotion.matches) return;
      pointer = { x: event.clientX, y: event.clientY };
    };

    const clearPointer = () => { pointer = null; };

    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(canvas);
    window.addEventListener("pointermove", movePointer, { passive: true });
    document.documentElement.addEventListener("pointerleave", clearPointer);
    window.addEventListener("blur", clearPointer);
    document.addEventListener("visibilitychange", updateAnimation);
    reducedMotion.addEventListener("change", updateAnimation);

    return () => {
      observer.disconnect();
      window.cancelAnimationFrame(frame);
      window.removeEventListener("pointermove", movePointer);
      document.documentElement.removeEventListener("pointerleave", clearPointer);
      window.removeEventListener("blur", clearPointer);
      document.removeEventListener("visibilitychange", updateAnimation);
      reducedMotion.removeEventListener("change", updateAnimation);
    };
  }, []);

  return <canvas ref={canvasRef} className="login-particles" aria-hidden="true" />;
}
