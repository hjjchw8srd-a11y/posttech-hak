import { useEffect, useRef } from "react";

type Dot = {
  x: number;
  y: number;
  radius: number;
  color: string;
  phase: number;
  offsetX: number;
  offsetY: number;
  velocityX: number;
  velocityY: number;
};

function dot(x: number, y: number, radius: number, color: string): Dot {
  return {
    x, y, radius, color,
    phase: Math.random() * Math.PI * 2,
    offsetX: 0,
    offsetY: 0,
    velocityX: 0,
    velocityY: 0,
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
  const centerX = width * (compact ? 0.56 : 0.75);
  const centerY = height * (compact ? 0.79 : 0.53);
  const waveWidth = compact ? width * 0.96 : Math.min(width * 0.47, height * 0.97);
  const waveHeight = compact ? Math.min(width * 0.68, height * 0.48) : height * 0.61;
  const bands = compact ? 12 : 20;
  const pointsPerBand = compact ? 21 : 29;

  for (let band = 0; band < bands; band += 1) {
    const across = band / (bands - 1) - 0.5;
    for (let point = 0; point < pointsPerBand; point += 1) {
      const along = point / (pointsPerBand - 1);
      const spread = 0.26 + 0.74 * Math.sin(along * Math.PI);
      const sweep = Math.sin(along * Math.PI * 2 - 0.7 + across) * 0.20;
      const x = centerX + waveWidth * (along - 0.5 + 0.12 * across) + Math.random() * 5;
      const y = centerY + waveHeight * (across * spread + sweep + 0.45 * (0.5 - along))
        + Math.random() * 5;
      const size = Math.random();
      const color = size > 0.91 ? "rgba(22, 86, 164, 0.66)" : "rgba(43, 107, 182, 0.39)";
      dots.push(dot(x, y, 0.85 + size ** 2 * 1.25, color));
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
    const frameMilliseconds = 1000 / 60;
    const interactionRadius = 108;
    let dots: Dot[] = [];
    let width = 0;
    let height = 0;
    let cursor: { x: number; y: number } | null = null;
    let elapsed = 0;
    let lastTime = 0;
    let frame = 0;

    const paint = (step: number, still: boolean) => {
      context.clearRect(0, 0, width, height);
      const damping = 0.87 ** step;
      for (const point of dots) {
        let x = point.x;
        let y = point.y;
        if (!still) {
          x += Math.cos(elapsed * 0.52 + point.phase) * 5;
          y += Math.sin(elapsed * 0.43 + point.phase) * 7;

          let forceX = -point.offsetX * 0.025;
          let forceY = -point.offsetY * 0.025;
          if (cursor) {
            const dx = x + point.offsetX - cursor.x;
            const dy = y + point.offsetY - cursor.y;
            const distance = Math.hypot(dx, dy);
            if (distance < interactionRadius) {
              const strength = 7 * (1 - distance / interactionRadius) ** 2;
              forceX += (distance === 0 ? Math.cos(point.phase) : dx / distance) * strength;
              forceY += (distance === 0 ? Math.sin(point.phase) : dy / distance) * strength;
            }
          }
          point.velocityX = (point.velocityX + forceX * step) * damping;
          point.velocityY = (point.velocityY + forceY * step) * damping;
          point.offsetX += point.velocityX * step;
          point.offsetY += point.velocityY * step;
          x += point.offsetX;
          y += point.offsetY;
        }

        context.beginPath();
        context.arc(x, y, point.radius, 0, Math.PI * 2);
        context.fillStyle = point.color;
        context.fill();
      }
    };

    const animate = (time: number) => {
      const step = lastTime ? Math.min((time - lastTime) / frameMilliseconds, 2) : 1;
      lastTime = time;
      elapsed += step / 60;
      paint(step, false);
      frame = window.requestAnimationFrame(animate);
    };

    const updateAnimation = () => {
      window.cancelAnimationFrame(frame);
      lastTime = 0;
      if (document.hidden || !width || !height) return;
      paint(0, reducedMotion.matches);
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

    const clearCursor = () => { cursor = null; };
    const moveCursor = (event: PointerEvent) => {
      if (event.pointerType !== "touch") {
        cursor = { x: event.clientX, y: event.clientY };
      }
    };

    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(canvas);
    window.addEventListener("pointermove", moveCursor, { passive: true });
    document.documentElement.addEventListener("pointerleave", clearCursor);
    window.addEventListener("blur", clearCursor);
    document.addEventListener("visibilitychange", updateAnimation);
    reducedMotion.addEventListener("change", updateAnimation);

    return () => {
      observer.disconnect();
      window.cancelAnimationFrame(frame);
      window.removeEventListener("pointermove", moveCursor);
      document.documentElement.removeEventListener("pointerleave", clearCursor);
      window.removeEventListener("blur", clearCursor);
      document.removeEventListener("visibilitychange", updateAnimation);
      reducedMotion.removeEventListener("change", updateAnimation);
    };
  }, []);

  return <canvas ref={canvasRef} className="login-particles" aria-hidden="true" />;
}
