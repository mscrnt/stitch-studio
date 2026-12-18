/**
 * Keys for working without touching the screen: an ordinary keyboard, or a Bluetooth remote that the device has
 * already paired and that types keys like one. The app never looks for, connects or pairs devices.
 *
 * One rule decides: a key acts only when the person turned keys on for this project, the page is in front, no dialog or
 * menu has the focus, and the key does not belong to what has the focus. A text field keeps its letters, a button its
 * Space and Enter, a list its arrows. Holding a key down acts once. While somebody composes a character (an input
 * method), nothing acts. Only keydown is read, so a key never acts twice.
 */

export type KeyAction =
  | { kind: 'count'; delta: 1 | -1 }
  | { kind: 'step'; direction: 1 | -1 }
  | { kind: 'counter'; direction: 1 | -1 }
  | { kind: 'undo' } | { kind: 'redo' }
  | { kind: 'focus' };

/** Documented in Help and on the workbench. One remote button usually sends one of the first keys of a line. */
export const BINDINGS: { keys: string[]; action: string }[] = [
  { keys: ['Space', '↑', '+'], action: 'keysCountUp' },
  { keys: ['↓', '−'], action: 'keysCountDown' },
  { keys: ['Page Down', '→'], action: 'keysNextStep' },
  { keys: ['Page Up', '←'], action: 'keysPreviousStep' },
  { keys: ['[', ']'], action: 'keysOtherCounter' },
  { keys: ['Ctrl+Z'], action: 'keysUndo' },
  { keys: ['Ctrl+Shift+Z', 'Ctrl+Y'], action: 'keysRedo' },
  { keys: ['F'], action: 'keysFocus' },
];

/** What a key event says, and what it was pressed on. A plain object, so that it can be tested without a browser. */
export interface KeyPress {
  key: string; repeat: boolean; isComposing: boolean; keyCode?: number;
  ctrlKey: boolean; metaKey: boolean; altKey: boolean; shiftKey: boolean;
  target: KeyTarget | null;
}
export interface KeyTarget {
  tagName: string; isContentEditable?: boolean; type?: string; role?: string | null;
  /** The nearest ancestor that is a dialog or a menu, open or not. */
  inDialog?: boolean;
}

export interface KeyContext {
  /** The person turned keys on for this project. */
  enabled: boolean;
  /** The page is in front, and this is still the visit and the person that it was opened for. */
  current: boolean;
  /** A dialog or a menu is open somewhere on the page. */
  covered: boolean;
}

const EDITABLE = new Set(['INPUT', 'TEXTAREA', 'SELECT']);
/** Controls that move with arrows or open with keys of their own. */
const OWN_KEYS = new Set(['slider', 'spinbutton', 'listbox', 'option', 'menu', 'menuitem', 'menubar', 'tab', 'tablist', 'combobox', 'radiogroup', 'radio', 'textbox', 'tree', 'grid']);
const ACTIVATES = new Set(['BUTTON', 'A', 'SUMMARY']);

/** What the key asks for here, or null: then the page and the browser do what they always do with it. */
export function keyAction(press: KeyPress, context: KeyContext): KeyAction | null {
  if (!context.enabled || !context.current || context.covered) return null;
  if (press.repeat || press.isComposing || press.keyCode === 229) return null;
  const { target } = press;
  if (target) {
    if (EDITABLE.has(target.tagName) || target.isContentEditable || target.inDialog) return null;
    if (target.role && OWN_KEYS.has(target.role)) return null;
  }
  const command = press.ctrlKey || press.metaKey;
  if (press.altKey) return null;
  if (command) {
    const key = press.key.toLowerCase();
    if (key === 'z') return press.shiftKey ? { kind: 'redo' } : { kind: 'undo' };
    if (key === 'y' && !press.shiftKey) return { kind: 'redo' };
    return null;
  }
  // A button, link or summary does its own thing with these, once.
  const activating = target !== null && (ACTIVATES.has(target.tagName) || target.role === 'button' || target.role === 'link' || target.role === 'checkbox' || target.role === 'switch');
  switch (press.key) {
    case ' ': case 'Spacebar': return activating ? null : { kind: 'count', delta: 1 };
    case 'Enter': return null;
    case 'ArrowUp': case '+': case '=': return { kind: 'count', delta: 1 };
    case 'ArrowDown': case '-': case '−': return { kind: 'count', delta: -1 };
    case 'PageDown': case 'ArrowRight': return { kind: 'step', direction: 1 };
    case 'PageUp': case 'ArrowLeft': return { kind: 'step', direction: -1 };
    case '[': return { kind: 'counter', direction: -1 };
    case ']': return { kind: 'counter', direction: 1 };
    case 'f': case 'F': return { kind: 'focus' };
    default: return null;
  }
}

/** The plain facts of a browser event. */
export function readPress(event: KeyboardEvent): KeyPress {
  const element = event.target instanceof Element ? event.target as HTMLElement : null;
  return {
    key: event.key, repeat: event.repeat, isComposing: event.isComposing, keyCode: event.keyCode,
    ctrlKey: event.ctrlKey, metaKey: event.metaKey, altKey: event.altKey, shiftKey: event.shiftKey,
    target: element && {
      tagName: element.tagName, isContentEditable: element.isContentEditable, type: (element as HTMLInputElement).type,
      role: element.getAttribute('role'), inDialog: Boolean(element.closest('[role="dialog"], [role="alertdialog"], [role="menu"], dialog')),
    },
  };
}

/**
 * Whether something on the page asks for the person's attention first. Panels that stay in the page while closed
 * (inert, hidden or not drawn) do not.
 */
export function pageCovered(root: ParentNode = document): boolean {
  return [...root.querySelectorAll<HTMLElement>('[aria-modal="true"], dialog[open], [role="menu"]')]
    .some(element => !element.closest('[inert], [hidden], [aria-hidden="true"]') && element.getClientRects().length > 0);
}
