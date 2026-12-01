import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";

/**
 * Opening sequence — "The Logos awakens".
 *
 * Ancient geometry (Euclid's inscribed hexagon, an astrolabe ring with Greek numerals)
 * meets the machine (circuit traces carrying a pulse), and the word ΛΟΓΟΣ resolves out of
 * Greek letters and binary. Plays once per launch; any click or key skips it; it is not shown
 * when the system asks for reduced motion.
 */

export const SPLASH_KEY = "logos.splashSeen";
const EXIT_AT_MS = 3600;
const FADE_MS = 600;
export const SPLASH_TOTAL_MS = EXIT_AT_MS + FADE_MS;

const WORD = "ΛΟΓΟΣ";
const GLYPHS = "ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ01∴△";
const DECODE_START_MS = 1600;
const DECODE_TICK_MS = 45;

export function shouldShowSplash(): boolean {
  try {
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return false;
    // Opened by the desktop launcher after its own opening sequence (assets/splash.ps1).
    if (new URLSearchParams(window.location.search).get("intro") === "0") return false;
    return sessionStorage.getItem(SPLASH_KEY) !== "1";
  } catch {
    return false;
  }
}

export function markSplashSeen(): void {
  try {
    sessionStorage.setItem(SPLASH_KEY, "1");
  } catch {
    // Storage unavailable: the splash may simply show again next time.
  }
}

// --- geometry (440 × 440 canvas, centre 220,220) -----------------------------------

const C = 220;
const R = 110; // the mark's circle
const RING = 150; // astrolabe ring
const polar = (r: number, deg: number) => {
  const a = (deg * Math.PI) / 180;
  return [C + r * Math.cos(a), C + r * Math.sin(a)] as const;
};
const fmt = (n: number) => n.toFixed(1);

const HEXAGON = Array.from({ length: 6 }, (_, i) => polar(R, i * 60 - 90));
const CONSTRUCTION = [
  ...HEXAGON.map((p, i) => {
    const q = HEXAGON[(i + 1) % 6];
    return `M${fmt(p[0])} ${fmt(p[1])}L${fmt(q[0])} ${fmt(q[1])}`;
  }),
  ...[0, 1, 2].map((i) => {
    const p = HEXAGON[i];
    const q = HEXAGON[i + 3];
    return `M${fmt(p[0])} ${fmt(p[1])}L${fmt(q[0])} ${fmt(q[1])}`;
  }),
];

const NUMERALS = ["Α", "Β", "Γ", "Δ", "Ε", "Ϛ", "Ζ", "Η", "Θ", "Ι", "ΙΑ", "ΙΒ"].map((label, i) => {
  const [x, y] = polar(129, i * 30 - 90);
  return { label, x, y };
});

// Circuit traces leave the astrolabe radially, then turn horizontally outward.
const TRACE_ANGLES = [-28, 18, 46, 152, 200, 226];
const TRACES = TRACE_ANGLES.map((deg) => {
  const [x0, y0] = polar(RING + 9, deg);
  const [x1, y1] = polar(RING + 34, deg);
  const dir = Math.cos((deg * Math.PI) / 180) >= 0 ? 1 : -1;
  const x2 = x1 + dir * 34;
  return { d: `M${fmt(x0)} ${fmt(y0)}L${fmt(x1)} ${fmt(y1)}L${fmt(x2)} ${fmt(y1)}`, node: [x2, y1] as const };
});

const LAMBDA = "M162.8 281.6L220 149.6L277.2 281.6";

const delay = (ms: number, dur?: number) =>
  ({ "--delay": `${ms}ms`, ...(dur ? { "--dur": `${dur}ms` } : {}) }) as CSSProperties;

// --- component ----------------------------------------------------------------------

/**
 * True from the first rendered frame. CSS animations only start once the page is painted,
 * so every JS timer waits for this too — otherwise a late first paint (a slow window, a
 * background tab) would let the word resolve before the drawing has begun.
 */
function useFirstFrame(): boolean {
  const [painted, setPainted] = useState(false);
  useEffect(() => {
    const frame = requestAnimationFrame(() => setPainted(true));
    return () => cancelAnimationFrame(frame);
  }, []);
  return painted;
}

function useDecodedWord(running: boolean): string[] {
  const [letters, setLetters] = useState<string[]>(() => WORD.split("").map(() => ""));
  useEffect(() => {
    if (!running) return;
    let elapsed = 0;
    const timer = window.setInterval(() => {
      elapsed += DECODE_TICK_MS;
      let settled = 0;
      const next = WORD.split("").map((target, i) => {
        if (elapsed < DECODE_START_MS + i * 60) return "";
        if (elapsed >= DECODE_START_MS + 250 + i * 110) {
          settled += 1;
          return target;
        }
        return GLYPHS[Math.floor(Math.random() * GLYPHS.length)];
      });
      setLetters(next);
      if (settled === WORD.length) window.clearInterval(timer);
    }, DECODE_TICK_MS);
    return () => window.clearInterval(timer);
  }, [running]);
  return letters;
}

export function Splash({ onDone }: { onDone: () => void }) {
  const [leaving, setLeaving] = useState(false);
  const done = useRef(false);
  const painted = useFirstFrame();
  const letters = useDecodedWord(painted);

  const leave = useCallback(() => {
    if (done.current) return;
    done.current = true;
    setLeaving(true);
    window.setTimeout(onDone, FADE_MS);
  }, [onDone]);

  // Skipping works immediately; the automatic exit is timed from the first frame.
  useEffect(() => {
    if (!painted) return;
    const timer = window.setTimeout(leave, EXIT_AT_MS);
    return () => window.clearTimeout(timer);
  }, [painted, leave]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      // The composer behind already has focus: don't let the skip key type into it.
      if (!done.current) event.preventDefault();
      leave();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [leave]);

  return (
    <div data-testid="splash" className={`splash${leaving ? " leaving" : ""}`} onClick={leave} aria-hidden="true">
      <svg className="splash-mark" viewBox="0 0 440 440" fill="none">
        {/* Astrolabe: ticks, rims and Greek numerals, turning into place */}
        <g className="splash-astrolabe" style={delay(250, 900)}>
          <circle cx={C} cy={C} r={RING - 8} stroke="#B49B6A" strokeOpacity="0.35" strokeWidth="0.8" />
          <circle cx={C} cy={C} r={RING + 8} stroke="#B49B6A" strokeOpacity="0.35" strokeWidth="0.8" />
          <circle cx={C} cy={C} r={RING} stroke="#B49B6A" strokeOpacity="0.5" strokeWidth="6" strokeDasharray="0.9 12.19" />
          <circle cx={C} cy={C} r={RING} stroke="#B49B6A" strokeOpacity="0.8" strokeWidth="15" strokeDasharray="1.6 76.94" transform={`rotate(-90.3 ${C} ${C})`} />
          {NUMERALS.map((n) => (
            <text key={n.label} x={n.x} y={n.y} className="splash-numeral" textAnchor="middle" dominantBaseline="central">
              {n.label}
            </text>
          ))}
        </g>

        {/* Euclid IV.15: the hexagon inscribed in the circle, and its diameters */}
        <g className="splash-construction" stroke="#B49B6A" strokeWidth="0.9">
          {CONSTRUCTION.map((d, i) => (
            <path key={d} d={d} pathLength={1} className="draw" style={delay(300 + i * 70, 700)} />
          ))}
        </g>

        {/* Circuit traces, their nodes, and a pulse of light along each */}
        <g stroke="#B49B6A" strokeWidth="1.4" strokeLinejoin="round">
          {TRACES.map((t, i) => (
            <g key={t.d}>
              <path d={t.d} pathLength={1} className="draw" style={delay(750 + i * 70, 600)} />
              <path d={t.d} pathLength={1} className="splash-pulse" stroke="#F3EEE4" strokeWidth="2.2" style={delay(1500 + i * 90)} />
              <circle cx={t.node[0]} cy={t.node[1]} r="3.6" fill="#111111" className="splash-node" style={delay(1250 + i * 70)} />
            </g>
          ))}
        </g>

        {/* The mark: the circle of the cosmos and the inscribed lambda */}
        <circle cx={C} cy={C} r={R} stroke="#B49B6A" strokeWidth="2.6" pathLength={1} className="draw" transform={`rotate(-90 ${C} ${C})`} style={delay(0, 1000)} />
        <path d={LAMBDA} stroke="#E8E2D5" strokeWidth="10" strokeLinejoin="miter" strokeLinecap="butt" pathLength={1} className="draw" style={delay(1100, 800)} />
      </svg>

      <div className="splash-word font-serif" aria-label={WORD}>
        {letters.map((letter, i) => (
          <span key={i} className="splash-letter">
            {letter}
          </span>
        ))}
      </div>
      <div className="splash-motto">Reason · Wisdom · Action</div>
    </div>
  );
}
