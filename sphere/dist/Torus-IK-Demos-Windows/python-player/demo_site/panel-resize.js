export function makePanelResizable({ panel, handle, storageKey = 'robot-arm-size' }) {
  const view = panel.ownerDocument?.defaultView ?? window;
  const container = panel.closest?.('.experience') ?? panel.parentElement;
  const events = view?.addEventListener ? view : handle;
  const original = Object.fromEntries(['width', 'height', 'maxWidth', 'maxHeight']
    .map(name => [name, panel.style[name] ?? '']));
  let storage;
  try { storage = view.localStorage; } catch { /* Optional persistence. */ }
  let preferred = null;
  try {
    const saved = JSON.parse(storage?.getItem(storageKey) ?? 'null');
    if (saved && Number.isFinite(saved.width) && Number.isFinite(saved.height)
      && saved.width > 0 && saved.height > 0) preferred = saved;
  } catch { /* Ignore disabled storage or invalid saved values. */ }
  let drag = null;
  let disposed = false;
  const clamp = (value, minimum, maximum) => Math.max(minimum, Math.min(value, maximum));
  const bounds = () => container?.getBoundingClientRect?.()
    ?? { left: 0, top: 0, width: view.innerWidth, height: view.innerHeight };
  const position = (rectangle, parent, width, height) => {
    panel.style.left = `${clamp(rectangle.left - parent.left, 0, Math.max(0, parent.width - width))}px`;
    panel.style.top = `${clamp(rectangle.top - parent.top, 0, Math.max(0, parent.height - height))}px`;
    panel.style.right = panel.style.bottom = 'auto';
  };
  const fit = (width, height, origin = null) => {
    const parent = bounds();
    const rectangle = panel.getBoundingClientRect();
    if (!rectangle.width || !rectangle.height || !parent.width || !parent.height) return;
    const left = origin ? origin.left - parent.left : 0;
    const top = origin ? origin.top - parent.top : 0;
    const maximumWidth = Math.max(0, parent.width - left);
    const maximumHeight = Math.max(0, parent.height - top);
    const nextWidth = clamp(width, Math.min(260, maximumWidth), maximumWidth);
    const nextHeight = clamp(height, Math.min(260, maximumHeight), maximumHeight);
    panel.setAttribute('data-resized', 'true');
    panel.style.maxWidth = panel.style.maxHeight = 'none';
    panel.style.width = `${nextWidth}px`;
    panel.style.height = `${nextHeight}px`;
    position(origin ?? panel.getBoundingClientRect(), parent, nextWidth, nextHeight);
    return { width: nextWidth, height: nextHeight };
  };
  const remember = () => {
    try { if (preferred) storage?.setItem(storageKey, JSON.stringify(preferred)); } catch { /* Still resizable. */ }
  };
  const end = (event) => {
    if (!drag || (event?.pointerId !== undefined && event.pointerId !== drag.id)) return;
    const id = drag.id;
    drag = null;
    try { if (handle.hasPointerCapture?.(id)) handle.releasePointerCapture(id); } catch { /* Already released. */ }
    remember();
  };
  const down = (event) => {
    if (disposed || drag || (event.button !== undefined && event.button !== 0)) return;
    const rectangle = panel.getBoundingClientRect();
    if (!rectangle.width || !rectangle.height) return;
    position(rectangle, bounds(), rectangle.width, rectangle.height);
    drag = { id: event.pointerId, x: event.clientX, y: event.clientY, rectangle: panel.getBoundingClientRect() };
    handle.setPointerCapture?.(event.pointerId);
    handle.focus?.({ preventScroll: true });
    event.preventDefault();
    event.stopPropagation?.();
  };
  const move = (event) => {
    if (!drag || event.pointerId !== drag.id) return;
    preferred = fit(drag.rectangle.width + event.clientX - drag.x,
      drag.rectangle.height + event.clientY - drag.y, drag.rectangle) ?? preferred;
    event.preventDefault();
    event.stopPropagation?.();
  };
  const reset = () => {
    if (disposed) return;
    end();
    preferred = null;
    Object.assign(panel.style, original);
    panel.removeAttribute('data-resized');
    try { storage?.removeItem(storageKey); } catch { /* Optional persistence. */ }
    const rectangle = panel.getBoundingClientRect();
    if (rectangle.width && rectangle.height) position(rectangle, bounds(), rectangle.width, rectangle.height);
  };
  const key = (event) => {
    if (event.key === 'Home') reset();
    else {
      const direction = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
      if (!direction) return;
      const rectangle = panel.getBoundingClientRect();
      const step = event.shiftKey ? 30 : 10;
      preferred = fit(rectangle.width + direction[0] * step, rectangle.height + direction[1] * step, rectangle);
      remember();
    }
    event.preventDefault();
    event.stopPropagation?.();
  };
  const resize = () => { if (!disposed && !drag && preferred) fit(preferred.width, preferred.height); };
  const doubleClick = (event) => { event.preventDefault(); event.stopPropagation?.(); reset(); };
  handle.addEventListener('pointerdown', down);
  handle.addEventListener('keydown', key);
  handle.addEventListener('dblclick', doubleClick);
  handle.addEventListener('lostpointercapture', end);
  events.addEventListener('pointermove', move);
  events.addEventListener('pointerup', end);
  events.addEventListener('pointercancel', end);
  view.addEventListener?.('resize', resize);
  const Observer = view.ResizeObserver ?? globalThis.ResizeObserver;
  const observer = Observer ? new Observer(resize) : null;
  if (observer) { observer.observe(panel); if (container) observer.observe(container); }
  resize();
  return {
    reset,
    dispose() {
      if (disposed) return;
      disposed = true;
      end();
      observer?.disconnect();
      handle.removeEventListener('pointerdown', down);
      handle.removeEventListener('keydown', key);
      handle.removeEventListener('dblclick', doubleClick);
      handle.removeEventListener('lostpointercapture', end);
      events.removeEventListener('pointermove', move);
      events.removeEventListener('pointerup', end);
      events.removeEventListener('pointercancel', end);
      view.removeEventListener?.('resize', resize);
    },
  };
}
