import type { Images } from "../../features/designs/draw";
import type { Sheet } from "../../features/designs/layers";
import type { Doc, Layer, Side } from "../../features/designs/model";

/** What the panels, the stage and the shortcuts share about the open design. */
export interface Studio {
  orgId: string;
  designId: string;
  /** The organization's name, for templates. */
  brand: string;
  doc: Doc;
  side: Side;
  images: Images;
  readOnly: boolean;
  layers: Layer[];
  /** The chosen layers' ids, in no order. */
  ids: ReadonlySet<string>;
  chosen: Layer[];
  /** The side in millimetres, for measuring. */
  sheet: Sheet;
  /** Changes with the same key join into one undo step. */
  change: (doc: Doc, key?: string) => void;
  setLayers: (layers: Layer[], key?: string) => void;
  select: (ids: Iterable<string>) => void;
  /** Puts new layers on top and chooses them. */
  add: (layers: Layer[]) => void;
  remove: () => void;
  fail: (message: string | null) => void;
}
