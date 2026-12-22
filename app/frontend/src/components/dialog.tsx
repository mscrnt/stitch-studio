/**
 * One behaviour for everything that opens over the page: the keyboard starts inside, Tab stays inside, Escape closes
 * the topmost one, and afterwards the keyboard is back where it was. What somebody typed is never dropped without asking.
 */
import { useEffect, useId, useMemo, useRef, useState, useSyncExternalStore, type MouseEvent as PressEvent, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { currentVisit, isCurrent, onVisitEnd } from '../offline/visit.ts';
import { EndedNotice } from '../offline/Ended.tsx';
import { useApp } from '../projects/app.ts';
import '../projects/projects.css';
import './dialog.css';

interface Place { element: HTMLElement; before?: Place }
interface Open { box: HTMLElement; root: HTMLElement; modal: boolean; request: () => void; before?: Place }

const stack: Open[] = [];
let quiet: Element[] = [];
let pressed: HTMLElement | null = null;

const CONTROLS = 'a[href], button, input, select, textarea, summary, iframe, [contenteditable="true"], [tabindex]';
/** Inside a closed details only its own summary can be reached, though browsers may still give the rest a box. */
function folded(element: Element): boolean {
  let closed = element.closest('details:not([open])');
  if (closed && element.matches('summary') && element.parentElement === closed) closed = closed.parentElement?.closest('details:not([open])') ?? null;
  return closed !== null;
}
const shown = (element: Element) => element.getClientRects().length > 0 && getComputedStyle(element).visibility !== 'hidden' && !element.closest('[inert]') && !folded(element);

/** What Tab reaches, in order. Of a group of radio buttons that is only one. */
export function tabStops(box: HTMLElement): HTMLElement[] {
  const groups = new Map<string, HTMLInputElement>();
  const all = [...box.querySelectorAll<HTMLElement>(CONTROLS)].filter(element => element.tabIndex >= 0 && !element.matches(':disabled, [type=hidden]') && shown(element));
  for (const element of all) {
    if (element instanceof HTMLInputElement && element.type === 'radio' && (element.checked || !groups.has(element.name))) groups.set(element.name, element);
  }
  return all.filter(element => !(element instanceof HTMLInputElement) || element.type !== 'radio' || groups.get(element.name) === element);
}

/** Everything beside the topmost dialog is out of reach, for Tab as for a screen reader. */
function settle() {
  quiet.forEach(element => element.removeAttribute('inert'));
  quiet = [];
  const top = [...stack].reverse().find(entry => entry.modal);
  for (let node: HTMLElement | null = top?.root ?? null; node?.parentElement && node !== document.body; node = node.parentElement) {
    for (const beside of node.parentElement.children) {
      if (beside === node || beside.hasAttribute('inert') || beside.hasAttribute('data-backdrop') || /^(SCRIPT|STYLE|LINK)$/.test(beside.tagName)) continue;
      beside.setAttribute('inert', '');
      quiet.push(beside);
    }
  }
}

/** Whether a dialog or a small menu is open: then keys belong to it, not to the page below. */
export const dialogOpen = (): boolean => stack.length > 0;

/** Safari does not focus a button that is clicked, so what was pressed last counts as well. */
function here(): Place | undefined {
  const focused = document.activeElement instanceof HTMLElement && document.activeElement !== document.body ? document.activeElement : pressed ?? stack.at(-1)?.box;
  if (!focused) return undefined;
  return { element: focused, before: [...stack].reverse().find(entry => entry.box.contains(focused))?.before };
}

/** ST-159: a control in a menu that closed meanwhile gives the focus to the button of that menu, the one a person sees. */
function reachable(element: HTMLElement): HTMLElement {
  let menu = element.closest('details:not([open])');
  for (let outer = menu?.parentElement?.closest('details:not([open])'); outer; outer = outer.parentElement?.closest('details:not([open])')) menu = outer;
  return menu?.querySelector<HTMLElement>(':scope > summary') ?? element;
}

function goBack(place: Place | undefined) {
  for (let at = place; at; at = at.before) {
    const target = at.element.isConnected ? reachable(at.element) : at.element;
    if (target.isConnected && shown(target) && !target.matches(':disabled')) return target.focus({ preventScroll: true });
  }
  document.getElementById('page')?.focus({ preventScroll: true });
}

document.addEventListener('pointerdown', event => {
  pressed = event.target instanceof Element ? event.target.closest<HTMLElement>(CONTROLS) : null;
}, true);

document.addEventListener('keydown', event => {
  const top = stack.at(-1);
  if (!top || event.defaultPrevented || event.isComposing) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    top.request();
  } else if (event.key === 'Tab' && top.modal) {
    const stops = tabStops(top.box);
    const at = document.activeElement;
    if (at !== top.box && top.box.contains(at) && at !== (event.shiftKey ? stops[0] : stops.at(-1))) return;
    event.preventDefault();
    ((event.shiftKey ? stops.at(-1) : stops[0]) ?? top.box).focus();
  }
});

interface Options {
  onClose: () => void;
  /** Something is under way that cannot be left now. */
  busy?: boolean;
  /** There is something to lose. */
  dirty?: boolean;
  open?: boolean;
  /** false: a small menu. The page stays in reach, and leaving the menu closes it. */
  modal?: boolean;
}

/** `box` is the dialog itself. Put `backdrop` on the element around it, if there is one. Every way out calls `request`. */
export function useDialog(box: RefObject<HTMLElement>, { onClose, busy = false, dirty = false, open = true, modal = true }: Options) {
  const { ask } = useQuestions();
  const now = useRef({ onClose, busy, dirty, ask });
  now.current = { onClose, busy, dirty, ask };
  const was = useRef(false);
  const before = useRef<Place>();
  // Looked at before the dialog is on the page, because one of its own fields may take the focus at once.
  if (open && !was.current) before.current = here();
  was.current = open;
  const asking = useRef(false);

  const request = useRef(() => {
    if (now.current.busy || asking.current) return;
    if (!now.current.dirty) return now.current.onClose();
    asking.current = true;
    void now.current.ask({ discard: true }).then(yes => { asking.current = false; if (yes) now.current.onClose(); });
  }).current;

  useEffect(() => {
    const element = box.current;
    if (!open || !element) return undefined;
    const entry: Open = { box: element, root: element.closest<HTMLElement>('[data-dialog-root]') ?? element, modal, request, before: before.current };
    stack.push(entry);
    settle();
    if (!element.contains(document.activeElement)) {
      const stops = tabStops(element);
      // On a phone a focused field would open the keyboard over half of the dialog.
      const field = matchMedia('(pointer: coarse)').matches ? null : stops.find(stop => stop.matches('input, select, textarea'));
      (element.querySelector<HTMLElement>('[data-autofocus]') ?? field ?? (modal ? element : stops[0] ?? element)).focus({ preventScroll: true });
    }
    // The button that opened a menu closes it by itself, and what the menu opened belongs to it.
    const left = (event: Event) => { if (stack.at(-1) === entry && ![element, entry.before?.element].some(part => event.target instanceof Node && part?.contains(event.target))) now.current.onClose(); };
    if (!modal) { document.addEventListener('focusin', left); document.addEventListener('pointerdown', left); }
    return () => {
      document.removeEventListener('focusin', left);
      document.removeEventListener('pointerdown', left);
      stack.splice(stack.indexOf(entry), 1);
      settle();
      // Not when the keyboard has already moved on to another place.
      const at = document.activeElement;
      if (!at || at === document.body || element.contains(at) || !shown(at)) goBack(entry.before);
    };
  }, [open, modal]);

  // A drag that ends beside the dialog is no click beside it.
  const beside = useRef(false);
  const backdrop = {
    'data-dialog-root': '',
    onMouseDown: (event: PressEvent) => {
      beside.current = event.target === event.currentTarget;
      if (beside.current) event.preventDefault(); // the field that somebody was in keeps the keyboard
    },
    onClick: (event: PressEvent) => { if (beside.current && event.target === event.currentTarget) request(); },
  };
  return { request, backdrop };
}

/** Whether the values of a form differ from those it was opened with. */
export function useDirty(values: unknown): boolean {
  const text = JSON.stringify(values);
  const first = useRef(text);
  return text !== first.current;
}

/** A dialog that draws its own inside. `children` gets the way out that asks first. */
export function Dialog({ label, labelledBy, className, overlay = 'modal-overlay', role = 'dialog', children, ...options }: Options & {
  label?: string; labelledBy?: string; className: string; overlay?: string; role?: 'dialog' | 'alertdialog'; children: (close: () => void) => ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const { request, backdrop } = useDialog(box, options);
  return createPortal(
    <div className={overlay} {...backdrop}>
      <div ref={box} className={className} role={role} aria-modal="true" aria-label={label} aria-labelledby={labelledBy} tabIndex={-1}>
        {role === 'dialog' && <EndedNotice />}
        {children(request)}
      </div>
    </div>,
    document.body,
  );
}

// ── Questions and messages, in place of the ones of the browser ──────────────

interface Asking { title?: string; text?: string; confirm?: string; cancel?: string; danger?: boolean; discard?: boolean;
  choice?: { label: string; hint: string; confirmWhenChecked?: string; onConfirm: (checked: boolean) => void } }
interface Question extends Asking { only?: boolean; owner: object; answer: (yes: boolean) => void }

let questions: Question[] = [];
const listeners = new Set<() => void>();
const change = (next: Question[]) => { questions = next; listeners.forEach(listener => listener()); };

/** Nobody will answer these any more, and that is a no. */
function cancel(which: (question: Question) => boolean) {
  const gone = questions.filter(which);
  if (!gone.length) return;
  change(questions.filter(question => !which(question)));
  gone.forEach(question => question.answer(false));
}
onVisitEnd(() => cancel(() => true));   // who signs in again on top of the page has to decide anew

/**
 * `ask` resolves to whether the person agreed. Once the sign-in, the library or the page that asks is gone, nobody can.
 * Only what was typed may be given up while the sign-in is over, because that happens on this page alone.
 * `tell` is for something the person has to know, also when the page is already closed. Forms show their own errors instead.
 */
export function useQuestions() {
  const { visit } = useApp();
  const owner = useRef({ here: true }).current;
  useEffect(() => {
    owner.here = true;
    return () => { owner.here = false; cancel(question => question.owner === owner && !question.only); };
  }, [owner]);
  return useMemo(() => {
    const put = (question: Asking & { only?: boolean }) => (isCurrent(visit) || (question.discard && visit === currentVisit())
      ? new Promise<boolean>(answer => change([...questions, { ...question, owner, answer }])) : Promise.resolve(false));
    return {
      ask: (question: Asking) => (owner.here ? put(question) : Promise.resolve(false)),
      tell: (text: string) => put({ text, only: true }),
    };
  }, [visit, owner]);
}

/** Belongs on the page once. */
export function Questions() {
  const { t } = useApp();
  const question = useSyncExternalStore(listener => { listeners.add(listener); return () => listeners.delete(listener); }, () => questions[0]);
  return question ? <Asked key={questions.length} question={question} t={t} /> : null;
}

function Asked({ question, t }: { question: Question; t: (key: string) => string }) {
  const id = useId();
  const [checked, setChecked] = useState(false);
  useEffect(() => setChecked(false), [question]);
  const answer = (yes: boolean) => { if (yes) question.choice?.onConfirm(checked); change(questions.filter(item => item !== question)); question.answer(yes); };
  const { discard, only } = question;
  const title = question.title ?? (discard ? t('discardTitle') : '');
  return (
    <Dialog role="alertdialog" className="project-dialog question" overlay="modal-overlay question-overlay" onClose={() => answer(false)}
      labelledBy={`${id}-text`}>
      {close => <>
        <div id={`${id}-text`} className="project-dialog-body">{title && <h2>{title}</h2>}<p>{question.text ?? t('discardText')}</p>
          {question.choice && <div><label className="project-check"><input type="checkbox" checked={checked} onChange={event => setChecked(event.target.checked)} />{question.choice.label}</label>
            {checked && <p className="project-hint">{question.choice.hint}</p>}</div>}</div>
        <footer>
          {!only && <button type="button" className="project-button" onClick={close} data-autofocus>{question.cancel ?? t(discard ? 'discardKeep' : 'cancel')}</button>}
          <button type="button" className={`project-button project-button--${question.danger || discard ? 'danger' : 'main'}`} data-autofocus={only ? '' : undefined}
            onClick={() => answer(true)}>{(checked && question.choice?.confirmWhenChecked) || question.confirm || t(only ? 'ok' : discard ? 'discardYes' : 'confirm')}</button>
        </footer>
      </>}
    </Dialog>
  );
}
