/**
 * Interface density of the screen open in the page. Runs inside the browser (page.evaluate), so it
 * must stay self-contained: no imports, no references outside the function.
 *
 * A tap target is a control (button, link, field, ARIA widget) or an element that starts a
 * `cursor: pointer` region — React click handlers on plain elements. The bottom tab bar is counted
 * apart. When a modal sheet is open, only the sheet is measured.
 */
export interface Density {
  /** Targets whose centre is inside the viewport, without the tab bar. */
  firstScreen: number;
  /** Targets on the whole page or sheet, without the tab bar. */
  total: number;
  /** Buttons styled as the main action (`.button-primary`). */
  primary: number;
  /** Targets narrower or lower than 44 px (Apple HIG; Material asks 48 dp). Inline text links are exempt. */
  small: number;
  /** Words whose text is in the viewport. */
  words: number;
  /** Labels of the first-screen targets, to see what was counted. */
  labels: string[];
  /** Labels and sizes of the small targets. */
  smallLabels: string[];
}

export function measure(): Density {
  const MIN = 44;
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const CONTROL = [
    'button', 'a[href]', 'input:not([type=hidden])', 'select', 'textarea', 'summary',
    '[role=button]', '[role=tab]', '[role=link]', '[role=switch]', '[role=checkbox]', '[role=radio]',
    '[role=menuitem]', '[role=option]', '[tabindex]:not([tabindex="-1"])',
  ].join(', ');

  const shown = (el: Element): boolean => {
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return false;
    for (let e: Element | null = el; e; e = e.parentElement) {
      const cs = getComputedStyle(e);
      if (cs.visibility === 'hidden' || cs.display === 'none' || Number(cs.opacity) === 0) return false;
    }
    return true;
  };
  const centreInView = (r: DOMRect): boolean => {
    const x = r.left + r.width / 2;
    const y = r.top + r.height / 2;
    return x >= 0 && x <= vw && y >= 0 && y <= vh;
  };

  const modal = [...document.querySelectorAll('[aria-modal=true], dialog[open]')].find(shown);
  const root = modal ?? document.body;
  const all = [...root.querySelectorAll('*')];
  const controls = all.filter((el) => el.matches(CONTROL));
  const isControl = new Set(controls);
  const pointer = all.filter((el) => !isControl.has(el) && !el.closest(CONTROL)
    && getComputedStyle(el).cursor === 'pointer'
    && !(el.parentElement && getComputedStyle(el.parentElement).cursor === 'pointer'));

  const targets = [...controls, ...pointer].filter(shown).map((el) => {
    // A checkbox or radio inside a <label> is tapped through the whole label.
    const label = el.matches('input[type=checkbox], input[type=radio]') ? el.closest('label') : null;
    const r = (label ?? el).getBoundingClientRect();
    const name = (el.getAttribute('aria-label') || (el as HTMLElement).innerText || (label?.innerText ?? '')
      || (el as HTMLInputElement).placeholder || el.tagName).trim().replace(/\s+/g, ' ').slice(0, 40);
    return {
      r,
      name,
      nav: !!el.closest('.tabbar'),
      primary: el.matches('.button-primary'),
      // The slider's thumb, not its thin track, is what the finger hits.
      exempt: el.matches('input[type=range]')
        || (el.tagName === 'A' && getComputedStyle(el).display === 'inline'),
    };
  }).filter((t) => !t.nav);

  const first = targets.filter((t) => centreInView(t.r));
  const small = targets.filter((t) => !t.exempt && (t.r.width < MIN || t.r.height < MIN));

  let words = 0;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = node.textContent?.trim();
    if (!text || !node.parentElement || !shown(node.parentElement)) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    if (centreInView(range.getBoundingClientRect())) words += text.split(/\s+/).length;
  }

  return {
    firstScreen: first.length,
    total: targets.length,
    primary: targets.filter((t) => t.primary).length,
    small: small.length,
    words,
    labels: first.map((t) => t.name + (t.primary ? ' [главная]' : '')),
    smallLabels: small.map((t) => `${t.name} (${Math.round(t.r.width)}×${Math.round(t.r.height)})`),
  };
}
