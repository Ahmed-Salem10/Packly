import { z } from "zod";

/** What the design tool passes to a new request, through the router's state. */
export const handoffSchema = z.object({
  design: z.object({
    name: z.string(),
    packaging: z.string(),
    length_mm: z.number(),
    width_mm: z.number(),
    height_mm: z.number().nullable(),
    colors: z.number().nullable(),
    notes: z.string().default(""),
    /** What kind of packaging it is, in words. */
    shape: z.string().default(""),
    quantity: z.int().positive().nullable().default(null),
    // The first file is the design itself; the rest are PDFs placed in it.
    files: z.array(z.object({ id: z.string(), filename: z.string(), size: z.number() })).min(1),
    version: z.object({ id: z.string(), number: z.number() }),
  }),
});
export type Handoff = z.infer<typeof handoffSchema>["design"];

/** What the brand starter passes to Studio: open the quote check, for this many. */
export const askSchema = z.object({
  ask: z.object({
    quantity: z.int().positive().nullable(),
    shape: z.string().optional(),
    /** The picture of the finished design it follows, already stored. */
    picture: z.object({ id: z.string(), filename: z.string(), size: z.number() }).optional(),
  }),
});
export function readAsk(state: unknown): z.infer<typeof askSchema>["ask"] | null {
  const parsed = askSchema.safeParse(state);
  return parsed.success ? parsed.data.ask : null;
}

export function readHandoff(state: unknown): Handoff | null {
  const parsed = handoffSchema.safeParse(state);
  return parsed.success ? parsed.data.design : null;
}
