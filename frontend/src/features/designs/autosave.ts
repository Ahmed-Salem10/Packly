export type SaveStatus = "saved" | "pending" | "saving" | "failed" | "conflict";

/**
 * Saves a moment after the last change, one request at a time, each naming the
 * version it started from. A conflict stops it: the page must load the newer one.
 */
export class Autosaver<T> {
  private timer: ReturnType<typeof setTimeout> | undefined;
  private running: Promise<boolean> | null = null;
  private saved: string;
  private latest: T;
  private stopped = false;

  constructor(
    initial: T,
    private version: number,
    private readonly save: (value: T, version: number) => Promise<number>,
    private readonly isConflict: (error: unknown) => boolean,
    private readonly onStatus: (status: SaveStatus, error?: unknown) => void,
    private readonly delay = 1200,
  ) {
    this.latest = initial;
    this.saved = JSON.stringify(initial);
  }

  get dirty(): boolean {
    return !this.stopped && JSON.stringify(this.latest) !== this.saved;
  }

  change(value: T): void {
    this.latest = value;
    clearTimeout(this.timer);
    if (!this.dirty) return;
    this.onStatus("pending");
    this.timer = setTimeout(() => void this.flush(), this.delay);
  }

  /** Save now; true once the newest change is stored. */
  async flush(): Promise<boolean> {
    clearTimeout(this.timer);
    for (;;) {
      // Another flush may start one while this one waits, so look again.
      if (this.running) await this.running;
      else if (!this.dirty) return !this.stopped;
      else {
        this.running = this.run();
        if (!(await this.running)) return false;
      }
    }
  }

  private async run(): Promise<boolean> {
    const sent = JSON.stringify(this.latest);
    this.onStatus("saving");
    try {
      this.version = await this.save(this.latest, this.version);
      this.saved = sent;
      this.onStatus(this.dirty ? "pending" : "saved");
      return true;
    } catch (error) {
      this.stopped = this.isConflict(error);
      this.onStatus(this.stopped ? "conflict" : "failed", error);
      return false;
    } finally {
      this.running = null;
    }
  }
}
