// FLIP keeps text and the image moving together as the pose window expands.
// Geometry is temporary: saved drag/resize preferences belong to the small view.
export function makePoseWindowExpandable({ panel, reducedMotion, onSuspend, onResume }) {
  const view = panel.ownerDocument?.defaultView ?? window;
  const container = panel.closest?.('.experience') ?? panel.parentElement;
  const properties = ['position', 'left', 'top', 'right', 'bottom', 'width', 'height', 'maxWidth', 'maxHeight'];
  let expanded = false;
  let original = null;
  let animation = null;
  let version = 0;
  let disposed = false;
  const rectangle = () => panel.getBoundingClientRect();
  const animateFrom = from => {
    const to = rectangle();
    const current = ++version;
    animation?.cancel();
    animation = null;
    if (reducedMotion.matches || typeof panel.animate !== 'function'
      || !from.width || !from.height || !to.width || !to.height) {
      container?.classList?.toggle('pose-window-transitioning', false);
      if (!expanded) onResume?.();
      return;
    }
    container?.classList?.toggle('pose-window-transitioning', true);
    animation = panel.animate([
      { transformOrigin: 'top left', transform: `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${from.width / to.width}, ${from.height / to.height})` },
      { transformOrigin: 'top left', transform: 'translate(0px, 0px) scale(1, 1)' },
    ], { duration: 520, easing: 'cubic-bezier(.2,.8,.2,1)' });
    animation.finished.then(() => {
      if (disposed || version !== current) return;
      animation = null;
      container?.classList?.toggle('pose-window-transitioning', false);
      if (!expanded) onResume?.();
    }).catch(() => {});
  };
  const fitExpanded = () => {
    const parent = container?.getBoundingClientRect?.()
      ?? { left: 0, top: 0, width: view.innerWidth, height: view.innerHeight };
    // Controls remain above this pane in z-order. Reserve only the branding
    // column, so a tall toolbar does not collapse the robot to a thin strip.
    const branding = panel.ownerDocument?.querySelector?.('.header > div')?.getBoundingClientRect?.();
    const toolbar = panel.ownerDocument?.querySelector?.('.demo-controls')?.getBoundingClientRect?.();
    const gutter = parent.width <= 650 ? 12 : 24;
    const top = Math.min(Math.max(gutter, (branding?.bottom ?? parent.top) - parent.top + 12), Math.max(gutter, parent.height - 260));
    const bottom = toolbar?.height ? Math.max(gutter, parent.top + parent.height - toolbar.top + 12) : gutter;
    const placement = {
      position: 'absolute', left: `${gutter}px`, top: `${top}px`, right: 'auto', bottom: 'auto',
      width: `${Math.max(0, parent.width - gutter * 2)}px`,
      height: `${Math.max(80, parent.height - top - bottom)}px`, maxWidth: 'none', maxHeight: 'none',
    };
    const changed = Object.entries(placement).some(([name, value]) => panel.style[name] !== value);
    if (changed) Object.assign(panel.style, placement);
    return changed;
  };
  const setExpanded = value => {
    if (disposed || Boolean(value) === expanded) return;
    const from = rectangle();
    animation?.cancel();
    animation = null;
    if (value) {
      if (!original) original = Object.fromEntries(properties.map(name => [name, panel.style[name] ?? '']));
      onSuspend?.();
      expanded = true;
      panel.setAttribute('data-expanded', 'true');
      container?.classList?.toggle('pose-window-expanded', true);
      fitExpanded();
    } else {
      expanded = false;
      panel.removeAttribute('data-expanded');
      container?.classList?.toggle('pose-window-expanded', false);
      if (original) Object.assign(panel.style, original);
      original = null;
    }
    animateFrom(from);
  };
  const resize = () => {
    if (!expanded || disposed) return;
    if (!fitExpanded()) return;
    ++version;
    animation?.cancel(); animation = null;
    container?.classList?.toggle('pose-window-transitioning', false);
  };
  view.addEventListener?.('resize', resize);
  const Observer = view.ResizeObserver ?? globalThis.ResizeObserver;
  const observer = Observer ? new Observer(resize) : null;
  if (observer && container) observer.observe(container);
  const header = panel.ownerDocument?.querySelector?.('.header');
  if (observer && header) observer.observe(header);
  return {
    setExpanded,
    get expanded() { return expanded; },
    dispose() {
      if (disposed) return;
      disposed = true; ++version;
      animation?.cancel();
      observer?.disconnect();
      view.removeEventListener?.('resize', resize);
      if (original) Object.assign(panel.style, original);
      panel.removeAttribute('data-expanded');
      container?.classList?.toggle('pose-window-expanded', false);
      container?.classList?.toggle('pose-window-transitioning', false);
    },
  };
}
