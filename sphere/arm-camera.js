// Mouse/touch camera orbit for the MuJoCo image. The server renders each view.
export function makeArmCameraControls({ viewport, onChange, shouldZoomWheel = () => true }) {
  let azimuth = 0;
  let elevation = 0;
  let zoom = 1;
  let pointer = null;
  const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
  const view = () => azimuth === 0 && elevation === 0 && zoom === 1 ? null
    : { cameraAzimuth: Number(azimuth.toFixed(1)), cameraElevation: Number(elevation.toFixed(1)),
        cameraZoom: Number(zoom.toFixed(3)) };
  const changed = () => onChange(view());
  const pointerDown = event => {
    if (pointer || (event.pointerType !== 'touch' && event.button !== 0) || event.isPrimary === false) return;
    pointer = { id: event.pointerId, x: event.clientX, y: event.clientY };
    viewport.setPointerCapture?.(event.pointerId);
    viewport.classList?.add('camera-dragging');
    event.preventDefault?.();
  };
  const pointerMove = event => {
    if (!pointer || event.pointerId !== pointer.id) return;
    const dx = event.clientX - pointer.x;
    const dy = event.clientY - pointer.y;
    pointer.x = event.clientX;
    pointer.y = event.clientY;
    if (!dx && !dy) return;
    azimuth = ((azimuth + dx * .5 + 180) % 360 + 360) % 360 - 180;
    elevation = clamp(elevation + dy * .35, -180, 180);
    changed();
    event.preventDefault?.();
  };
  const pointerEnd = event => {
    if (!pointer || event.pointerId !== pointer.id) return;
    pointer = null;
    viewport.classList?.remove('camera-dragging');
    if (viewport.hasPointerCapture?.(event.pointerId)) viewport.releasePointerCapture(event.pointerId);
  };
  const wheel = event => {
    if (!shouldZoomWheel(event) || !Number.isFinite(event.deltaY)) return;
    const delta = event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? 200 : 1);
    const next = clamp(zoom * Math.exp(delta * .0014), .4, 4);
    if (next === zoom) return;
    zoom = next;
    changed();
    event.preventDefault();
  };
  const keyDown = event => {
    if (['+', '=', '-', '_'].includes(event.key)) {
      zoom = clamp(zoom * (['+', '='].includes(event.key) ? 1 / 1.2 : 1.2), .4, 4);
    } else if (event.key === 'r' || event.key === 'R') {
      azimuth = elevation = 0;
      zoom = 1;
    } else return;
    changed();
    event.preventDefault();
    event.stopPropagation?.();
  };
  viewport.addEventListener('pointerdown', pointerDown);
  viewport.addEventListener('pointermove', pointerMove);
  viewport.addEventListener('pointerup', pointerEnd);
  viewport.addEventListener('pointercancel', pointerEnd);
  viewport.addEventListener('lostpointercapture', pointerEnd);
  viewport.addEventListener('wheel', wheel, { passive: false });
  viewport.addEventListener('keydown', keyDown);
  return {
    get view() { return view(); },
    dispose() {
      viewport.removeEventListener('pointerdown', pointerDown);
      viewport.removeEventListener('pointermove', pointerMove);
      viewport.removeEventListener('pointerup', pointerEnd);
      viewport.removeEventListener('pointercancel', pointerEnd);
      viewport.removeEventListener('lostpointercapture', pointerEnd);
      viewport.removeEventListener('wheel', wheel);
      viewport.removeEventListener('keydown', keyDown);
      viewport.classList?.remove('camera-dragging');
      pointer = null;
    },
  };
}
