/** Packly's own shapes, drawn in a 100 × 100 box and stretched to the layer. */
function spikes(count: number, inner: number): string {
  const points = Array.from({ length: count * 2 }, (_, i) => {
    const r = i % 2 === 0 ? 50 : inner;
    const a = (Math.PI * i) / count - Math.PI / 2;
    return `${(50 + r * Math.cos(a)).toFixed(2)} ${(50 + r * Math.sin(a)).toFixed(2)}`;
  });
  return `M${points.join("L")}Z`;
}
const circle = (r: number) => `M${String(50 - r)} 50a${String(r)} ${String(r)} 0 1 0 ${String(2 * r)} 0a${String(r)} ${String(r)} 0 1 0 ${String(-2 * r)} 0Z`;

/** A closed outline through points at `[radius, degrees from the top]`. */
const polar = (points: [number, number][]) =>
  `M${points.map(([r, a]) => `${(50 + r * Math.sin((a * Math.PI) / 180)).toFixed(2)} ${(50 - r * Math.cos((a * Math.PI) / 180)).toFixed(2)}`).join("L")}Z`;
const polygon = (n: number, turn = 0) => polar(Array.from({ length: n }, (_, i): [number, number] => [50, turn + (i * 360) / n]));

/** Filled with the even-odd rule, so an inner outline is a hole. */
export const SHAPES: Record<string, string | undefined> = {
  rect: "M0 0H100V100H0Z",
  rounded: "M18 0H82A18 18 0 0 1 100 18V82A18 18 0 0 1 82 100H18A18 18 0 0 1 0 82V18A18 18 0 0 1 18 0Z",
  circle: circle(50),
  ring: `${circle(50)}${circle(45)}`,
  frame: "M0 0H100V100H0ZM3 3V97H97V3ZM6 6H94V94H6ZM7 7V93H93V7Z",
  line: "M0 47H100V53H0Z",
  triangle: "M50 0L100 100H0Z",
  diamond: "M50 0L100 50L50 100L0 50Z",
  hexagon: "M25 5H75L100 50L75 95H25L0 50Z",
  star: spikes(5, 20),
  badge: spikes(20, 44),
  sparkle: "M50 0C54 34 66 46 100 50C66 54 54 66 50 100C46 66 34 54 0 50C34 46 46 34 50 0Z",
  heart: "M50 94C20 70 2 54 2 31C2 14 14 5 27 5C37 5 46 11 50 20C54 11 63 5 73 5C86 5 98 14 98 31C98 54 80 70 50 94Z",
  leaf: "M6 94C0 40 34 4 96 4C98 64 62 100 16 90L52 48L10 84Z",
  drop: "M50 0C70 30 86 46 86 66A36 34 0 0 1 14 66C14 46 30 30 50 0Z",
  arch: "M0 100V50A50 50 0 0 1 100 50V100Z",
  ribbon: "M0 20H100L86 50L100 80H0L14 50Z",
  wave: "M0 30C18 8 34 8 50 26C66 44 82 44 100 22V100H0Z",
  this_way_up: "M25 8L45 38H32V78H18V38H5ZM75 8L95 38H82V78H68V38H55ZM5 86H95V94H5Z",
  fragile: "M26 4H46L40 20L52 30L46 42L60 26L50 18L56 4H74C78 34 72 50 54 54V84H70V94H30V84H46V54C28 50 22 34 26 4Z",
  keep_dry: "M50 14C76 14 94 32 96 54C86 46 76 46 68 54C64 48 58 46 53 47V80A11 11 0 0 1 31 80H37A5 5 0 0 0 47 80V47C42 46 36 48 32 54C24 46 14 46 4 54C6 32 24 14 50 14ZM20 2L23 10A4 4 0 1 1 16 10ZM80 2L83 10A4 4 0 1 1 76 10Z",
  square_frame: "M0 0H100V100H0ZM8 8V92H92V8Z",
  pill: "M25 25H75A25 25 0 0 1 75 75H25A25 25 0 0 1 25 25Z",
  pentagon: polygon(5),
  octagon: polygon(8, 22.5),
  star4: spikes(4, 20),
  star8: polar(Array.from({ length: 16 }, (_, i): [number, number] => [i % 2 === 0 ? 50 : 38.3, i * 22.5])),
  burst: spikes(12, 32),
  plus: "M35 0H65V35H100V65H65V100H35V65H0V35H35Z",
  cross_mark: "M15 0L50 35L85 0L100 15L65 50L100 85L85 100L50 65L15 100L0 85L35 50L0 15Z",
  arrow: "M0 35H55V10L100 50L55 90V65H0Z",
  chevron: "M0 0H55L100 50L55 100H0L45 50Z",
  bubble: "M12 0H88A12 12 0 0 1 100 12V62A12 12 0 0 1 88 74H42L18 100V74H12A12 12 0 0 1 0 62V12A12 12 0 0 1 12 0Z",
  half_circle: "M0 75A50 50 0 0 1 100 75Z",
  quarter: "M0 100V0A100 100 0 0 1 100 100Z",
  trapezoid: "M20 10H80L100 90H0Z",
  parallelogram: "M25 15H100L75 85H0Z",
  cloud: "M25 82A20 20 0 0 1 20 43A24 24 0 0 1 64 30A19 19 0 0 1 82 48A17 17 0 0 1 82 82Z",
  crescent: "M62 4A48 48 0 1 0 96 66A40 40 0 1 1 62 4Z",
  flower: "M50 50C20 30 30 0 50 0C70 0 80 30 50 50C70 20 100 30 100 50C100 70 70 80 50 50C80 70 70 100 50 100C30 100 20 70 50 50C30 80 0 70 0 50C0 30 30 20 50 50Z",
  banner: "M0 0H100V100L50 72L0 100Z",
  ticket: "M0 15H100V38A12 12 0 0 0 100 62V85H0V62A12 12 0 0 0 0 38Z",
  shield: "M50 0L94 14V50C94 76 74 92 50 100C26 92 6 76 6 50V14Z",
  mihrab: "M10 100V48C10 26 38 24 50 0C62 24 90 26 90 48V100Z",
  scallop: polar(Array.from({ length: 72 }, (_, i): [number, number] => [46 + 4 * Math.cos((i * 5 * 12 * Math.PI) / 180), i * 5])),
  crown: "M4 86H96V98H4ZM4 78L0 22L26 48L50 6L74 48L100 22L96 78Z",
};
