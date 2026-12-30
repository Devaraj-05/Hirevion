import { useSyncExternalStore } from "react";

/**
 * Single-key shortcuts (C9-12). They can be turned off, since a stray key, or speech that types,
 * would set them off (WCAG 2.1.4); the choice is kept in this browser.
 */
const STORE = "hv_single_keys";
const CHANGED = "hv:single-keys";

export function singleKeysOn(): boolean {
  try {
    return window.localStorage.getItem(STORE) !== "off";
  } catch {
    // A browser that keeps nothing still has the shortcuts.
    return true;
  }
}

function turn(on: boolean) {
  try {
    if (on) window.localStorage.removeItem(STORE);
    else window.localStorage.setItem(STORE, "off");
  } catch {
    return;
  }
  window.dispatchEvent(new Event(CHANGED));
}

function listen(changed: () => void) {
  window.addEventListener(CHANGED, changed);
  window.addEventListener("storage", changed);
  return () => {
    window.removeEventListener(CHANGED, changed);
    window.removeEventListener("storage", changed);
  };
}

export function useSingleKeys() {
  return [useSyncExternalStore(listen, singleKeysOn, () => true), turn] as const;
}

/** Where keys are typed or already mean something: fields, menus and lists to choose from. */
const TAKEN = [
  "input:not([type=checkbox]):not([type=radio]):not([type=button])",
  "textarea",
  "select",
  "[contenteditable]:not([contenteditable=false])",
  "[role=menu]",
  "[role=listbox]",
  "[role=combobox]",
  "[role=slider]",
  "video",
].join(",");

interface Pressed {
  key: string;
  ctrlKey: boolean;
  metaKey: boolean;
  altKey: boolean;
  defaultPrevented: boolean;
  target: EventTarget | null;
}

/** The single key pressed as a shortcut, in lower case, or null when it isn't one: with a
 * modifier, typed into something, already used, or while single keys are turned off. */
export function shortcutKey(event: Pressed): string | null {
  if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return null;
  if (event.key.length !== 1 || event.key === " ") return null;
  if (event.target instanceof Element && event.target.closest(TAKEN)) return null;
  return singleKeysOn() ? event.key.toLowerCase() : null;
}

const DIALOGS = "[role=dialog][data-state=open], [role=alertdialog][data-state=open]";
const MENUS = "[role=menu][data-state=open], [role=listbox][data-state=open]";

/** What the reader is in: the dialog on top, else the page; null while a menu is open. */
export function layerOnTop(): HTMLElement | null {
  if (document.querySelector(MENUS)) return null;
  const dialogs = document.querySelectorAll<HTMLElement>(DIALOGS);
  return dialogs[dialogs.length - 1] ?? document.getElementById("main");
}

export function onPage(): boolean {
  return layerOnTop() === document.getElementById("main");
}
