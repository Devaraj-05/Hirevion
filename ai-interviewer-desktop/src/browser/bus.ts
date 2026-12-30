/** The events the desktop's Rust sends its page, passed inside the page instead. */
export class Bus {
  private readonly handlers = new Map<string, Set<(payload: unknown) => void>>();

  on(event: string, handler: (payload: unknown) => void): () => void {
    const all = this.handlers.get(event) ?? new Set();
    all.add(handler);
    this.handlers.set(event, all);
    return () => all.delete(handler);
  }

  emit(event: string, payload: unknown = null): void {
    for (const handler of [...(this.handlers.get(event) ?? [])]) handler(payload);
  }
}

/** Something the page draws and that changes: read with `useSyncExternalStore`. */
export class Watched<T> {
  private readonly listeners = new Set<() => void>();

  constructor(private value: T) {}

  readonly get = (): T => this.value;

  set(value: T): void {
    this.value = value;
    for (const listener of [...this.listeners]) listener();
  }

  readonly subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };
}
