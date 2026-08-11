"use client";

import { useEffect, useRef } from "react";

export default function CustomCursor() {
  const dotRef = useRef<HTMLDivElement>(null);
  const ringRef = useRef<HTMLDivElement>(null);
  const glowRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const isTouch = window.matchMedia("(max-width: 1024px)").matches || "ontouchstart" in window;
    if (isTouch) return;

    const dotEl = dotRef.current;
    const ringEl = ringRef.current;
    const glowElRef = glowRef.current;
    if (!dotEl || !ringEl || !glowElRef) return;

    const dot = dotEl;
    const ring = ringEl;
    const glowEl = glowElRef;

    let mouseX = 0, mouseY = 0, ringX = 0, ringY = 0, glowX = 0, glowY = 0;
    let animId: number;
    let isClicking = false;

    const onMove = (e: MouseEvent) => {
      mouseX = e.clientX; mouseY = e.clientY;
      dot.style.left = mouseX - 4 + "px";
      dot.style.top = mouseY - 4 + "px";
    };

    const onClick = () => {
      isClicking = true;
      dot.style.transform = "scale(0.6)";
      ring.style.transform = "translate(-50%, -50%) scale(0.85)";

      setTimeout(() => {
        isClicking = false;
        dot.style.transform = "scale(1)";
        ring.style.transform = "translate(-50%, -50%) scale(1)";
      }, 150);

      const ripple = document.createElement("div");
      ripple.style.cssText = `
        position: fixed;
        width: 4px;
        height: 4px;
        border-radius: 50%;
        background: var(--accent2);
        pointer-events: none;
        z-index: 9997;
        left: ${mouseX}px;
        top: ${mouseY}px;
        transform: translate(-50%, -50%);
        animation: cursorRipple 0.6s ease-out forwards;
      `;
      document.body.appendChild(ripple);
      setTimeout(() => ripple.remove(), 600);
    };

    function animate() {
      ringX += (mouseX - ringX) * 0.15;
      ringY += (mouseY - ringY) * 0.15;
      glowX += (mouseX - glowX) * 0.08;
      glowY += (mouseY - glowY) * 0.08;
      ring.style.left = ringX + "px";
      ring.style.top = ringY + "px";
      if (!isClicking) {
        ring.style.transform = "translate(-50%, -50%)";
      }
      glowEl.style.left = glowX - 100 + "px";
      glowEl.style.top = glowY - 100 + "px";
      animId = requestAnimationFrame(animate);
    }

    document.addEventListener("mousemove", onMove);
    document.addEventListener("click", onClick);
    animate();

    const hoverables = document.querySelectorAll("a, button, input, textarea, select, .int-card, .feat-card, .how-step, .price-card, .problem-item, .devex-feat, .metric-card, .contact-quick-card");
    const enterFn = () => {
      ring.classList.add("hover");
      dot.style.transform = "scale(1.5)";
      dot.style.background = "var(--cyan)";
    };
    const leaveFn = () => {
      ring.classList.remove("hover");
      if (!isClicking) {
        dot.style.transform = "scale(1)";
      }
      dot.style.background = "var(--accent2)";
    };
    hoverables.forEach((el) => {
      el.addEventListener("mouseenter", enterFn);
      el.addEventListener("mouseleave", leaveFn);
    });

    const style = document.createElement("style");
    style.textContent = `
      @keyframes cursorRipple {
        0% { opacity: 1; transform: translate(-50%, -50%) scale(1); }
        100% { opacity: 0; transform: translate(-50%, -50%) scale(25); }
      }
    `;
    document.head.appendChild(style);

    return () => {
      cancelAnimationFrame(animId);
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("click", onClick);
      hoverables.forEach((el) => {
        el.removeEventListener("mouseenter", enterFn);
        el.removeEventListener("mouseleave", leaveFn);
      });
      style.remove();
    };
  }, []);

  return (
    <>
      <div className="cursor-dot" ref={dotRef} />
      <div className="cursor-ring" ref={ringRef} />
      <div className="cursor-glow" ref={glowRef} />
    </>
  );
}
