/** When things happen on the way in, in milliseconds. The pictures and the sound share them. */
export const POURS = [-400, -120, 150, 330, 430, 780] as const;
export const NAMED = 1000;
/** The logo is whole and still: from here the page behind may be drawn without a stutter showing. */
export const QUIET = 2600;
/** The soonest that the page is opened. */
export const LEAVES = 3350;

type Score = (ctx: BaseAudioContext, out: AudioNode, from: number) => void;

function instruments(ctx: BaseAudioContext, out: AudioNode, from: number) {
  const at = (ms: number) => from + ms / 1000;
  const swell = (start: number, peak: number, up: number, down: number): GainNode => {
    const gain = ctx.createGain();
    gain.gain.setValueAtTime(0.0001, start);
    gain.gain.exponentialRampToValueAtTime(peak, start + up);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + up + down);
    gain.connect(out);
    return gain;
  };
  const tone = (ms: number, hz: number, to: number, peak: number, length: number, type: OscillatorType = "sine") => {
    const wave = ctx.createOscillator();
    wave.type = type;
    wave.frequency.setValueAtTime(hz, at(ms));
    wave.frequency.exponentialRampToValueAtTime(to, at(ms) + length * 0.7);
    wave.connect(swell(at(ms), peak, 0.012, length));
    wave.start(at(ms));
    wave.stop(at(ms) + length + 0.05);
  };
  const noise = ctx.createBuffer(1, ctx.sampleRate, ctx.sampleRate);
  const data = noise.getChannelData(0);
  for (let i = 0; i < data.length; i++) data[i] = Math.random() * 2 - 1;
  const air = (ms: number, low: number, high: number, peak: number, up: number, down: number) => {
    const source = ctx.createBufferSource();
    source.buffer = noise;
    source.loop = true;
    const band = ctx.createBiquadFilter();
    band.type = "bandpass";
    band.Q.value = 1.1;
    band.frequency.setValueAtTime(low, at(ms));
    band.frequency.exponentialRampToValueAtTime(high, at(ms) + up);
    band.frequency.exponentialRampToValueAtTime(low * 1.3, at(ms) + up + down);
    source.connect(band).connect(swell(at(ms), peak, up, down));
    source.start(at(ms));
    source.stop(at(ms) + up + down + 0.05);
  };
  return { tone, air };
}

/** Made on the spot instead of loaded: a soft rush and a drop for each colour, then small bells for the name. */
export const enters: Score = (ctx, out, from) => {
  const { tone, air } = instruments(ctx, out, from);
  [0, 250, 500, 780].forEach((ms, i) => {
    air(ms, 200 + i * 40, 900 + i * 260, 0.34, 0.34, 0.5);
    tone(ms + 170, 190 + i * 45, 430 + i * 95, 0.13, 0.2);
  });
  // The logo comes up out of the middle.
  tone(NAMED - 30, 170, 520, 0.3, 0.3);
  [784, 880, 1047, 1175, 1319, 1568].forEach((hz, i) => { tone(NAMED + 180 + i * 50, hz, hz, 0.06, 0.3, "triangle"); });
  [523, 784, 1047].forEach((hz) => { tone(NAMED + 620, hz, hz, 0.07, 1.1); });
};
/** The colours open onto the page. */
export const opens: Score = (ctx, out, from) => {
  const { tone, air } = instruments(ctx, out, from);
  air(0, 220, 1500, 0.36, 0.45, 0.6);
  tone(200, 260, 620, 0.12, 0.24);
};

export interface Player { open: () => void; stop: () => void }
/**
 * Plays it. Browsers only allow sound after a tap or a key on the site;
 * someone who opens the link itself sees it silent.
 */
export function playScore(): Player {
  const silent = { open: () => undefined, stop: () => undefined };
  if (typeof AudioContext === "undefined" || !(navigator as { userActivation?: UserActivation }).userActivation?.hasBeenActive) return silent;
  try {
    const ctx = new AudioContext();
    const out = ctx.createGain();
    out.gain.value = 1;
    out.connect(ctx.destination);
    enters(ctx, out, ctx.currentTime + 0.02);
    return {
      open: () => { opens(ctx, out, ctx.currentTime + 0.01); },
      stop: () => {
        // Down quickly instead of cut, which would click.
        out.gain.setTargetAtTime(0, ctx.currentTime, 0.05);
        setTimeout(() => { ctx.close().catch(() => undefined); }, 300);
      },
    };
  } catch {
    // The entrance does not depend on it.
    return silent;
  }
}
