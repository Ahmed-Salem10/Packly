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
    // The first file is the design itself; the rest are PDFs placed in it.
    files: z.array(z.object({ id: z.string(), filename: z.string(), size: z.number() })).min(1),
    version: z.object({ id: z.string(), number: z.number() }),
  }),
});
export type Handoff = z.infer<typeof handoffSchema>["design"];

export function readHandoff(state: unknown): Handoff | null {
  const parsed = handoffSchema.safeParse(state);
  return parsed.success ? parsed.data.design : null;
}
