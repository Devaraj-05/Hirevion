/**
 * MediaPipe's WebAssembly loader, an ES module here, sets `globalThis.ModuleFactory` once, when it
 * is first imported, and every task MediaPipe creates takes the factory and clears it. A second
 * task in the same worker then fails with "ModuleFactory not set": the gaze landmarker after the
 * face detector (the owner's eye check of 2026-12-04 never got a reading), or the CPU detector
 * after a GPU failure. This puts the factory back from the loader's export before a task is made.
 */
export async function readyModuleFactory(
  loaderPath: string,
  scope: { ModuleFactory?: unknown } = globalThis as { ModuleFactory?: unknown },
  load: (url: string) => Promise<{ default: unknown }> = (url) =>
    import(/* @vite-ignore */ url) as Promise<{ default: unknown }>,
): Promise<void> {
  if (scope.ModuleFactory) return;
  scope.ModuleFactory = (await load(loaderPath)).default;
}
