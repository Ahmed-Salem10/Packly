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
  private failures = 0;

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

  /** The stored version the next save starts from. */
  get base(): number {
    return this.version;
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

  /** The page is gone: no more tries. */
  stop(): void {
    clearTimeout(this.timer);
    this.stopped = true;
  }

  private async run(): Promise<boolean> {
    const sent = JSON.stringify(this.latest);
    this.onStatus("saving");
    try {
      this.version = await this.save(this.latest, this.version);
      this.saved = sent;
      this.failures = 0;
      this.onStatus(this.dirty ? "pending" : "saved");
      return true;
    } catch (error) {
      this.stopped = this.isConflict(error);
      if (!this.stopped) {
        // Try again by itself, less often each time; any change tries at once.
        clearTimeout(this.timer);
        this.timer = setTimeout(() => void this.flush(), Math.min(60_000, 4_000 * 2 ** this.failures));
        this.failures += 1;
      }
      this.onStatus(this.stopped ? "conflict" : "failed", error);
      return false;
    } finally {
      this.running = null;
    }
  }
}
