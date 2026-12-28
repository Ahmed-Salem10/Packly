import { act, fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Intro } from "./Intro";
import { LEAVES, QUIET } from "./introSound";

const shown = (c: HTMLElement) => c.querySelector("[data-intro]");
const motion = (reduce: boolean) => {
  vi.stubGlobal("matchMedia", () => ({ matches: reduce }));
};
const quiet = vi.fn();
beforeEach(() => {
  sessionStorage.clear();
  quiet.mockClear();
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  Element.prototype.animate = vi.fn(() => ({ cancel: () => undefined }) as unknown as Animation);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("plays once in a visit, draws the page while the logo stands still, and leaves by itself", () => {
  vi.useFakeTimers();
  motion(false);
  const { container, unmount } = render(<Intro wall="#e63717" onQuiet={quiet} />);
  act(() => { vi.advanceTimersByTime(QUIET - 100); });
  expect(quiet).not.toHaveBeenCalled();
  act(() => { vi.advanceTimersByTime(200); });
  expect(quiet).toHaveBeenCalledOnce();
  expect(shown(container)).not.toBeNull();
  act(() => { vi.advanceTimersByTime(LEAVES); });
  expect(shown(container)).toBeNull();
  unmount();
  expect(shown(render(<Intro wall="#e63717" onQuiet={quiet} />).container)).toBeNull();
});

it("leaves even when the browser draws nothing", () => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  motion(false);
  vi.stubGlobal("requestAnimationFrame", () => 1);
  const { container } = render(<Intro wall="#e63717" onQuiet={quiet} />);
  act(() => { vi.advanceTimersByTime(9000); });
  expect(shown(container)).toBeNull();
  expect(quiet).toHaveBeenCalled();
});

it("goes away with a key or a tap", () => {
  motion(false);
  const first = render(<Intro wall="#e63717" onQuiet={quiet} />);
  fireEvent.keyDown(window, { key: "Tab" });
  expect(quiet).toHaveBeenCalled();
  expect(shown(first.container)).toBeNull();
  sessionStorage.clear();
  const second = render(<Intro wall="#e63717" onQuiet={quiet} />);
  fireEvent.pointerDown(shown(second.container) ?? document.body);
  expect(shown(second.container)).toBeNull();
});

it("has its sound only after a tap somewhere on the site, and stops with the picture", () => {
  motion(false);
  const param = { value: 0, setValueAtTime: vi.fn(), exponentialRampToValueAtTime: vi.fn(), setTargetAtTime: vi.fn() };
  const node: Record<string, unknown> = { gain: param, frequency: param, Q: param, start: vi.fn(), stop: vi.fn() };
  node.connect = (to: unknown) => to;
  const close = vi.fn(() => Promise.resolve());
  const made = vi.fn();
  vi.stubGlobal("AudioContext", class {
    currentTime = 0;
    sampleRate = 8;
    destination = node;
    constructor() { made(); }
    createGain = () => node;
    createOscillator = () => node;
    createBufferSource = () => node;
    createBiquadFilter = () => node;
    createBuffer = () => ({ getChannelData: () => new Float32Array(8) });
    close = close;
  });
  const user = { hasBeenActive: false };
  Object.defineProperty(navigator, "userActivation", { value: user, configurable: true });
  render(<Intro wall="#e63717" onQuiet={quiet} />).unmount();
  expect(made).not.toHaveBeenCalled();

  sessionStorage.clear();
  user.hasBeenActive = true;
  vi.useFakeTimers();
  render(<Intro wall="#e63717" onQuiet={quiet} />);
  expect(made).toHaveBeenCalledOnce();
  expect(node.start).toHaveBeenCalled();
  fireEvent.keyDown(window, { key: "Escape" });
  vi.advanceTimersByTime(400);
  expect(close).toHaveBeenCalledOnce();
});

it("does not play for people who asked for less movement", () => {
  motion(true);
  expect(shown(render(<Intro wall="#e63717" onQuiet={quiet} />).container)).toBeNull();
});
