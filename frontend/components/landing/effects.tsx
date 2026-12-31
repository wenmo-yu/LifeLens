"use client";

import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import {
  animate,
  motion,
  useInView,
  useMotionValue,
  useReducedMotion,
  useTransform,
} from "motion/react";

import { cn } from "@/lib/utils";

function mixHex(from: string, to: string, ratio: number) {
  const parse = (hex: string) => {
    const clean = hex.replace("#", "");
    return [
      Number.parseInt(clean.slice(0, 2), 16),
      Number.parseInt(clean.slice(2, 4), 16),
      Number.parseInt(clean.slice(4, 6), 16),
    ];
  };
  const a = parse(from);
  const b = parse(to);
  const mixed = a.map((value, index) => Math.round(value + (b[index] - value) * ratio));
  return `rgb(${mixed[0]}, ${mixed[1]}, ${mixed[2]})`;
}

function gradientColor(stops: string[], progress: number) {
  if (stops.length === 1) return stops[0];
  const scaled = Math.min(0.9999, Math.max(0, progress)) * (stops.length - 1);
  const index = Math.floor(scaled);
  return mixHex(stops[index], stops[index + 1], scaled - index);
}

/** Character-by-character blur-in reveal (React Bits "BlurText" style). */
export function BlurText({
  text,
  className,
  delay = 0,
  step = 0.045,
  gradient,
}: {
  text: string;
  className?: string;
  delay?: number;
  step?: number;
  /** Optional colour stops interpolated across characters. */
  gradient?: string[];
}) {
  const reduce = useReducedMotion();
  const characters = Array.from(text);
  if (reduce) {
    return (
      <span
        className={className}
        style={gradient ? { color: gradient[Math.floor(gradient.length / 2)] } : undefined}
      >
        {text}
      </span>
    );
  }
  return (
    <span className={className} aria-label={text}>
      {characters.map((char, index) => (
        <motion.span
          key={`${char}-${index}`}
          aria-hidden="true"
          className="inline-block whitespace-pre will-change-transform"
          style={gradient ? { color: gradientColor(gradient, index / Math.max(1, characters.length - 1)) } : undefined}
          initial={{ opacity: 0, y: 18, filter: "blur(10px)" }}
          animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
          transition={{
            duration: 0.7,
            delay: delay + index * step,
            ease: [0.16, 1, 0.3, 1],
          }}
        >
          {char}
        </motion.span>
      ))}
    </span>
  );
}

/** Shimmering gradient text for badges / eyebrows (React Bits "ShinyText" style). */
export function ShinyText({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span
      className={cn(
        "animate-shimmer bg-[linear-gradient(110deg,var(--shimmer-base)_28%,var(--shimmer-hi)_48%,var(--shimmer-base)_68%)] bg-[length:220%_100%] bg-clip-text text-transparent",
        className
      )}
    >
      {children}
    </span>
  );
}

/** Count a number up when it scrolls into view (React Bits "CountUp" style). */
export function CountUp({
  value,
  suffix = "",
  prefix = "",
  duration = 1.5,
  className,
}: {
  value: number;
  suffix?: string;
  prefix?: string;
  duration?: number;
  className?: string;
}) {
  const ref = useRef<HTMLSpanElement>(null);
  const inView = useInView(ref, { once: true, margin: "-40px" });
  const reduce = useReducedMotion();
  const motionValue = useMotionValue(0);
  const rounded = useTransform(motionValue, (latest) => Math.round(latest));
  const [display, setDisplay] = useState(0);

  useEffect(() => {
    const unsubscribe = rounded.on("change", (latest) => setDisplay(latest));
    return () => unsubscribe();
  }, [rounded]);

  useEffect(() => {
    if (!inView) return;
    if (reduce) {
      motionValue.set(value);
      return;
    }
    const controls = animate(motionValue, value, { duration, ease: [0.16, 1, 0.3, 1] });
    return () => controls.stop();
  }, [inView, reduce, value, duration, motionValue]);

  return (
    <span ref={ref} className={className}>
      {prefix}
      {display}
      {suffix}
    </span>
  );
}

/** Fade + rise on scroll, respecting reduced motion. */
export function Reveal({
  children,
  className,
  delay = 0,
  y = 20,
}: {
  children: ReactNode;
  className?: string;
  delay?: number;
  y?: number;
}) {
  const reduce = useReducedMotion();
  if (reduce) return <div className={className}>{children}</div>;
  return (
    <motion.div
      className={className}
      initial={{ opacity: 0, y }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: "-70px" }}
      transition={{ duration: 0.7, delay, ease: [0.16, 1, 0.3, 1] }}
    >
      {children}
    </motion.div>
  );
}

/** Card with a cursor-following spotlight highlight (Aceternity "Card Spotlight" style). */
export function SpotlightCard({
  children,
  className,
  glow = "rgba(214, 92, 48, 0.16)",
  style,
}: {
  children: ReactNode;
  className?: string;
  glow?: string;
  style?: CSSProperties;
}) {
  const ref = useRef<HTMLDivElement>(null);

  function handleMove(event: React.MouseEvent<HTMLDivElement>) {
    const node = ref.current;
    if (!node) return;
    const rect = node.getBoundingClientRect();
    node.style.setProperty("--spot-x", `${event.clientX - rect.left}px`);
    node.style.setProperty("--spot-y", `${event.clientY - rect.top}px`);
  }

  return (
    <div
      ref={ref}
      onMouseMove={handleMove}
      style={style}
      className={cn(
        "group relative overflow-hidden rounded-2xl border border-border bg-card transition-[transform,box-shadow,border-color] duration-300 ease-out hover:-translate-y-1 hover:border-[var(--brand-line)] hover:shadow-md",
        className
      )}
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 opacity-0 transition-opacity duration-300 group-hover:opacity-100"
        style={{
          background: `radial-gradient(420px circle at var(--spot-x, 50%) var(--spot-y, 50%), ${glow}, transparent 65%)`,
        }}
      />
      {children}
    </div>
  );
}

/** Dark hero backdrop: aurora blobs, masked grid and a soft cursor spotlight. */
export function HeroBackdrop() {
  const ref = useRef<HTMLDivElement>(null);
  const reduce = useReducedMotion();

  useEffect(() => {
    if (reduce) return;
    const node = ref.current;
    if (!node) return;
    let frame = 0;
    function onMove(event: PointerEvent) {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        const x = (event.clientX / window.innerWidth) * 100;
        const y = (event.clientY / window.innerHeight) * 100;
        node?.style.setProperty("--spot-x", `${x}%`);
        node?.style.setProperty("--spot-y", `${y}%`);
      });
    }
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => {
      window.removeEventListener("pointermove", onMove);
      if (frame) cancelAnimationFrame(frame);
    };
  }, [reduce]);

  return (
    <div ref={ref} aria-hidden="true" className="pointer-events-none absolute inset-0 overflow-hidden bg-[var(--hero-bg)]">
      <div className="absolute inset-0 bg-[radial-gradient(120%_85%_at_50%_-10%,var(--hero-glow-1),transparent_58%)]" />
      <motion.div
        className="absolute -top-40 -left-32 size-[520px] rounded-full bg-[radial-gradient(circle,var(--hero-glow-2),transparent_65%)] blur-3xl"
        animate={reduce ? undefined : { x: [0, 50, -20, 0], y: [0, 30, 10, 0] }}
        transition={{ duration: 20, repeat: Infinity, ease: "easeInOut" }}
      />
      <motion.div
        className="absolute top-1/4 -right-28 size-[560px] rounded-full bg-[radial-gradient(circle,var(--hero-glow-3),transparent_65%)] blur-3xl"
        animate={reduce ? undefined : { x: [0, -60, 20, 0], y: [0, 40, -20, 0] }}
        transition={{ duration: 24, repeat: Infinity, ease: "easeInOut" }}
      />
      <motion.div
        className="absolute bottom-[-220px] left-1/3 size-[460px] rounded-full bg-[radial-gradient(circle,var(--hero-glow-4),transparent_65%)] blur-3xl"
        animate={reduce ? undefined : { x: [0, 40, -30, 0], y: [0, -30, 10, 0] }}
        transition={{ duration: 26, repeat: Infinity, ease: "easeInOut" }}
      />
      <div className="absolute inset-0 opacity-[0.5] [background-image:linear-gradient(var(--hero-grid)_1px,transparent_1px),linear-gradient(90deg,var(--hero-grid)_1px,transparent_1px)] [background-size:64px_64px] [mask-image:radial-gradient(72%_62%_at_50%_35%,black,transparent)]" />
      <div
        className="absolute inset-0 transition-opacity duration-500"
        style={{
          background:
            "radial-gradient(620px circle at var(--spot-x, 68%) var(--spot-y, 28%), var(--hero-spot), transparent 62%)",
        }}
      />
      <div className="absolute inset-x-0 bottom-0 h-40 bg-gradient-to-b from-transparent to-[var(--hero-bg)]" />
    </div>
  );
}
