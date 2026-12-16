// Pointer and keyboard movement for an absolutely positioned overlay panel.
// Store relative positions so a saved location also works on smaller screens.
export function makePanelMovable({ panel, handle, storageKey = 'robot-arm-position' }) {
  if (!panel || !handle) throw new TypeError('A panel and its drag handle are required.');
  const view = panel.ownerDocument?.defaultView ?? globalThis.window;
  const container = panel.closest?.('.experience') ?? panel.parentElement;
  const moveTarget = view?.addEventListener ? view : handle;
  const originalPanel = Object.fromEntries(['left', 'top', 'right', 'bottom', 'position']
    .map((property) => [property, panel.style[property] ?? '']));
  const originalHandleStyle = Object.fromEntries(['cursor', 'touchAction', 'userSelect']
    .map((property) => [property, handle.style[property] ?? '']));
  const originalAttributes = Object.fromEntries(['tabindex', 'role', 'aria-label', 'title']
    .map((attribute) => [attribute, handle.getAttribute(attribute)]));
  let storage = null;
  try { storage = view?.localStorage ?? null; } catch { /* Storage may be disabled. */ }
  let saved = null;
  try {
    const value = JSON.parse(storage?.getItem(storageKey) ?? 'null');
    if (value && Number.isFinite(value.x) && Number.isFinite(value.y)
      && value.x >= 0 && value.x <= 1 && value.y >= 0 && value.y <= 1) saved = value;
  } catch { /* An invalid saved value must not prevent moving the panel. */ }
  let drag = null;
  let positioned = false;
  let disposed = false;

  const clamp = (value, maximum) => Math.max(0, Math.min(value, maximum));
  const geometry = () => {
    const parent = container?.getBoundingClientRect?.()
      ?? { left: 0, top: 0, width: view.innerWidth, height: view.innerHeight };
    const rectangle = panel.getBoundingClientRect();
    return {
      rectangle, parent,
      maxX: Math.max(0, parent.width - rectangle.width),
      maxY: Math.max(0, parent.height - rectangle.height),
      visible: rectangle.width > 0 && rectangle.height > 0,
    };
  };
  const apply = (x, y, bounds = geometry()) => {
    if (!bounds.visible) return false;
    panel.style.position = 'absolute';
    panel.style.left = `${clamp(x, bounds.maxX)}px`;
    panel.style.top = `${clamp(y, bounds.maxY)}px`;
    panel.style.right = 'auto';
    panel.style.bottom = 'auto';
    positioned = true;
    return true;
  };
  const remember = () => {
    if (!positioned) return;
    const bounds = geometry();
    if (!bounds.visible) return;
    const x = clamp(bounds.rectangle.left - bounds.parent.left, bounds.maxX);
    const y = clamp(bounds.rectangle.top - bounds.parent.top, bounds.maxY);
    try {
      storage?.setItem(storageKey, JSON.stringify({
        x: bounds.maxX ? x / bounds.maxX : 0,
        y: bounds.maxY ? y / bounds.maxY : 0,
      }));
    } catch { /* Dragging still works without persistence. */ }
  };
  const interactive = (target) => Boolean(target?.closest?.(
    'button, input, select, textarea, a, [contenteditable="true"]'));
  const finish = (event, persist = true) => {
    if (!drag || (event?.pointerId !== undefined && event.pointerId !== drag.pointerId)) return;
    const { pointerId } = drag;
    drag = null;
    handle.style.cursor = 'grab';
    try {
      if (handle.hasPointerCapture?.(pointerId)) handle.releasePointerCapture(pointerId);
    } catch { /* The browser may already have released a cancelled pointer. */ }
    if (persist) remember();
  };
  const reset = () => {
    if (disposed) return;
    finish(null, false);
    Object.assign(panel.style, originalPanel);
    positioned = false;
    saved = null;
    try { storage?.removeItem(storageKey); } catch { /* Optional persistence. */ }
  };
  const pointerDown = (event) => {
    if (disposed || drag || interactive(event.target)
      || (event.button !== undefined && event.button !== 0)
      || !Number.isFinite(event.clientX) || !Number.isFinite(event.clientY)) return;
    const bounds = geometry();
    if (!bounds.visible) return;
    saved = null;
    drag = {
      pointerId: event.pointerId,
      offsetX: event.clientX - bounds.rectangle.left,
      offsetY: event.clientY - bounds.rectangle.top,
    };
    handle.style.cursor = 'grabbing';
    try { handle.setPointerCapture?.(event.pointerId); } catch { /* Window listeners remain a fallback. */ }
    event.preventDefault();
    event.stopPropagation?.();
  };
  const pointerMove = (event) => {
    if (disposed || !drag || event.pointerId !== drag.pointerId
      || !Number.isFinite(event.clientX) || !Number.isFinite(event.clientY)) return;
    const bounds = geometry();
    apply(event.clientX - bounds.parent.left - drag.offsetX,
      event.clientY - bounds.parent.top - drag.offsetY, bounds);
    event.preventDefault();
  };
  const keyDown = (event) => {
    if (disposed || interactive(event.target)) return;
    if (event.key === 'Home') {
      event.preventDefault();
      event.stopPropagation?.();
      reset();
      return;
    }
    const directions = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    const direction = directions[event.key];
    if (!direction) return;
    const bounds = geometry();
    if (!bounds.visible) return;
    event.preventDefault();
    event.stopPropagation?.();
    const amount = event.shiftKey ? 30 : 10;
    saved = null;
    apply(bounds.rectangle.left - bounds.parent.left + direction[0] * amount,
      bounds.rectangle.top - bounds.parent.top + direction[1] * amount, bounds);
    remember();
  };
  const doubleClick = (event) => {
    if (interactive(event.target)) return;
    event.preventDefault();
    reset();
  };
  const resize = () => {
    if (disposed) return;
    const bounds = geometry();
    if (!bounds.visible) return;
    if (saved) {
      if (apply(saved.x * bounds.maxX, saved.y * bounds.maxY, bounds)) saved = null;
    } else if (positioned) {
      apply(bounds.rectangle.left - bounds.parent.left, bounds.rectangle.top - bounds.parent.top, bounds);
      remember();
    }
  };
  const pointerEnd = (event) => finish(event);
  handle.style.cursor = 'grab';
  handle.style.touchAction = 'none';
  handle.style.userSelect = 'none';
  handle.setAttribute('tabindex', '0');
  if (originalAttributes.role === null) handle.setAttribute('role', 'group');
  if (originalAttributes['aria-label'] === null) handle.setAttribute('aria-label', 'Move pose window');
  if (originalAttributes.title === null) {
    handle.setAttribute('title', 'Drag to move. Arrow keys move; Shift moves faster; Home or double-click resets.');
  }
  handle.addEventListener('pointerdown', pointerDown);
  handle.addEventListener('keydown', keyDown);
  handle.addEventListener('dblclick', doubleClick);
  handle.addEventListener('lostpointercapture', pointerEnd);
  moveTarget.addEventListener('pointermove', pointerMove);
  moveTarget.addEventListener('pointerup', pointerEnd);
  moveTarget.addEventListener('pointercancel', pointerEnd);
  view?.addEventListener?.('resize', resize);
  const Observer = view?.ResizeObserver ?? globalThis.ResizeObserver;
  const observer = Observer ? new Observer(resize) : null;
  if (observer) {
    observer.observe(panel);
    if (container) observer.observe(container);
  }
  resize();
  return {
    reset,
    dispose() {
      if (disposed) return;
      finish(null);
      disposed = true;
      observer?.disconnect();
      handle.removeEventListener('pointerdown', pointerDown);
      handle.removeEventListener('keydown', keyDown);
      handle.removeEventListener('dblclick', doubleClick);
      handle.removeEventListener('lostpointercapture', pointerEnd);
      moveTarget.removeEventListener('pointermove', pointerMove);
      moveTarget.removeEventListener('pointerup', pointerEnd);
      moveTarget.removeEventListener('pointercancel', pointerEnd);
      view?.removeEventListener?.('resize', resize);
      Object.assign(handle.style, originalHandleStyle);
      for (const [attribute, value] of Object.entries(originalAttributes)) {
        if (value === null) handle.removeAttribute(attribute);
        else handle.setAttribute(attribute, value);
      }
    },
  };
}
