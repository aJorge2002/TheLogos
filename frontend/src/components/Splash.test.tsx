import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Splash, SPLASH_KEY, SPLASH_TOTAL_MS, markSplashSeen, shouldShowSplash } from "./Splash";

const FAKE = ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "requestAnimationFrame", "cancelAnimationFrame"] as const;

/** Let the first animation frame happen: the splash's clock starts there, as CSS animations do. */
const paint = () => act(() => vi.advanceTimersByTime(20));

describe("Splash", () => {
  beforeEach(() => vi.useFakeTimers({ toFake: [...FAKE] }));
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it("waits for the first frame before its timeline starts", () => {
    const onDone = vi.fn();
    const { container } = render(<Splash onDone={onDone} />);
    // Without a painted frame nothing advances: the word stays unresolved, no exit.
    expect([...container.querySelectorAll(".splash-letter")].every((el) => el.textContent === "")).toBe(true);
    expect(onDone).not.toHaveBeenCalled();
  });

  it("finishes on its own", () => {
    const onDone = vi.fn();
    render(<Splash onDone={onDone} />);
    paint();
    act(() => vi.advanceTimersByTime(SPLASH_TOTAL_MS - 50));
    expect(onDone).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(100));
    expect(onDone).toHaveBeenCalledOnce();
  });

  it("settles the word ΛΟΓΟΣ", () => {
    const { container } = render(<Splash onDone={() => {}} />);
    paint();
    act(() => vi.advanceTimersByTime(3000));
    const letters = [...container.querySelectorAll(".splash-letter")].map((el) => el.textContent).join("");
    expect(letters).toBe("ΛΟΓΟΣ");
  });

  it("can be skipped with a click", () => {
    const onDone = vi.fn();
    render(<Splash onDone={onDone} />);
    act(() => vi.advanceTimersByTime(500));
    fireEvent.click(screen.getByTestId("splash"));
    expect(screen.getByTestId("splash").className).toContain("leaving");
    act(() => vi.advanceTimersByTime(700));
    expect(onDone).toHaveBeenCalledOnce();
  });

  it("can be skipped with any key", () => {
    const onDone = vi.fn();
    render(<Splash onDone={onDone} />);
    fireEvent.keyDown(window, { key: "Escape" });
    act(() => vi.advanceTimersByTime(700));
    expect(onDone).toHaveBeenCalledOnce();
    act(() => vi.advanceTimersByTime(SPLASH_TOTAL_MS));
    expect(onDone).toHaveBeenCalledOnce(); // never twice
  });
});

describe("shouldShowSplash", () => {
  afterEach(() => {
    sessionStorage.clear();
    vi.unstubAllGlobals();
  });

  it("shows once per launch", () => {
    expect(shouldShowSplash()).toBe(true);
    markSplashSeen();
    expect(sessionStorage.getItem(SPLASH_KEY)).toBe("1");
    expect(shouldShowSplash()).toBe(false);
  });

  it("is skipped when the desktop opening sequence already played", () => {
    window.history.replaceState(null, "", "/?intro=0");
    try {
      expect(shouldShowSplash()).toBe(false);
    } finally {
      window.history.replaceState(null, "", "/");
    }
  });

  it("respects reduced motion", () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce") }));
    expect(shouldShowSplash()).toBe(false);
  });
});
