import * as THREE from 'three';
import { OrbitControls } from 'three/addons/OrbitControls.js';
import { buildTorusLattice, buildTorusGraph, torusSurfacePoint, selectTorusGraphPoints, torusDotOpacity } from './torus-lattice.js';
import { createCrossSection } from './cross-section.js';
import { maximumProbability, probabilityOpacity } from './probability-style.js';
import { createProbabilitySurface, heatColor } from './probability-surface.js?scale=absolute';
import { createRobotArm } from './robot-arm.js?v=20261216-arm-orbit-fast';
import { createDemoPlayback } from './demo-playback.js';
import { initialVisualizerView, isSpatialInput, requiresArmView } from './visualizer-mode.js';

const stage = document.getElementById('stage');
const loading = document.getElementById('loading');
const error = document.getElementById('error');
const wireframeButton = document.getElementById('wireframe');
const resetButton = document.getElementById('reset');
const shellButton = document.getElementById('shell');
const linesButton = document.getElementById('lines');
const latticeSelect = document.getElementById('lattice-mode');
const bitSelect = document.getElementById('bit-count');
const bitsField = document.getElementById('bits-field');
const startSimulationButton = document.getElementById('start-simulation');
const cancelSimulationButton = document.getElementById('cancel-simulation');
const simulationStatus = document.getElementById('simulation-status');
const announcement = document.getElementById('announcement');
const targetLabel = document.getElementById('target-label');
const targetAngles = document.getElementById('target-angles');
const crossSectionToggle = document.getElementById('cross-section-toggle');
const crossSectionPanel = document.getElementById('cross-section-panel');
const heatmapCheckbox = document.getElementById('probability-heatmap');
const heatmapLegend = document.getElementById('probability-legend');
const heatmapMaximum = document.getElementById('probability-maximum');
const pauseAfterStep = document.getElementById('pause-after-step');
const nextStepButton = document.getElementById('next-step');
const skipToEndButton = document.getElementById('skip-to-end');
const visualizerView = document.getElementById('visualizer-view');
const viewTitle = document.getElementById('view-title');
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

function showError(message) {
  loading.hidden = true;
  error.textContent = message;
  error.hidden = false;
  stage.setAttribute('aria-busy', 'false');
  wireframeButton.disabled = true;
  resetButton.disabled = true;
  shellButton.disabled = true;
  linesButton.disabled = true;
  latticeSelect.disabled = true;
  bitSelect.disabled = true;
  startSimulationButton.disabled = true;
  cancelSimulationButton.disabled = true;
  crossSectionToggle.disabled = true;
  heatmapCheckbox.disabled = true;
  pauseAfterStep.disabled = true;
  nextStepButton.disabled = true;
  skipToEndButton.disabled = true;
}

function createTorus() {
  const parameters = new URLSearchParams(window.location.search);
  const capture = parameters.get('capture') === '1';
  const recordedDemo = parameters.has('demo');
  const robotArm = createRobotArm();
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(36, 1, 0.1, 100);
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.setClearColor(0x000000, 0);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.15;
  const canvas = renderer.domElement;
  canvas.tabIndex = 0;
  canvas.setAttribute('role', 'img');
  canvas.setAttribute('aria-label', 'Interactive torus lattice. Drag to orbit and scroll to zoom.');
  canvas.setAttribute('aria-describedby', 'instructions keyboard-help');
  stage.appendChild(canvas);

  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = !reducedMotion.matches;
  controls.dampingFactor = 0.075;
  controls.enablePan = false;
  controls.minDistance = 2.8;
  controls.maxDistance = 10;
  controls.rotateSpeed = 0.7;
  controls.zoomSpeed = 0.8;
  controls.cursorStyle = 'grab';
  controls.touches.TWO = THREE.TOUCH.DOLLY_ROTATE;
  controls.target.set(0, 0, 0);

  const majorRadius = 1.35;
  const tubeRadius = 0.4;
  const dotSpacing = 0.14;
  let linesVisible = true;
  let stageWidth = 1;
  let stageHeight = 1;
  let waitingForSimulation = false;
  let simulationController = null;
  let activeSessionId = null;
  let hasSimulationPoint = false;
  let simulationInput = null;
  let crossSectionVisible = false;
  let selectedPoints = null;
  let currentBitGraph = null;
  let lastSimulationState = null;
  let playbackControlBusy = false;
  let multiJointMode = false;
  let sectionBeforeArmView = false;

  const geometry = new THREE.TorusGeometry(majorRadius, tubeRadius, 48, 128);
  const material = new THREE.MeshPhysicalMaterial({
    color: 0x9381cc,
    roughness: 0.03,
    metalness: 0.12,
    clearcoat: .3,
    clearcoatRoughness: 0.4,
    transparent: true,
    opacity: 0.10,
    depthWrite: false,
    side: THREE.DoubleSide,
  });
  const torus = new THREE.Mesh(geometry, material);
  // The shell and volume lattice share your horizontal orientation.
  const torusGroup = new THREE.Group();
  torusGroup.rotation.x = Math.PI / 2;
  // These are azimuth angles around the major circle, in the torus's own frame.
  const labelRadius = majorRadius + tubeRadius + 0.2;
  const angleLabels = [
    ['angle-zero', 0],
    ['angle-quarter', Math.PI / 2],
    ['angle-pi', Math.PI],
    ['angle-three-quarter', 3 * Math.PI / 2],
  ].map(([id, angle]) => ({
    element: document.getElementById(id),
    position: new THREE.Vector3(labelRadius * Math.cos(angle), labelRadius * Math.sin(angle), 0),
  }));
  const projectedLabel = new THREE.Vector3();
  const cameraSpaceLabel = new THREE.Vector3();
  const updateAngleLabels = () => {
    for (const { element, position } of angleLabels) {
      projectedLabel.copy(position).applyMatrix4(torusGroup.matrixWorld);
      cameraSpaceLabel.copy(projectedLabel).applyMatrix4(camera.matrixWorldInverse);
      projectedLabel.project(camera);
      const x = (projectedLabel.x + 1) * stageWidth / 2;
      const y = (1 - projectedLabel.y) * stageHeight / 2;
      element.hidden = cameraSpaceLabel.z >= -camera.near || projectedLabel.z < -1 || projectedLabel.z > 1
        || x < 38 || x > stageWidth - 38 || y < 16 || y > stageHeight - 16;
      if (!element.hidden) {
        element.style.left = `${x}px`;
        element.style.top = `${y}px`;
      }
    }
    // The reference is independent of the measurable-state selection. Keep
    // its label anchored above the orange dot, even through empty outcomes.
    targetLabel.hidden = !hasSimulationPoint;
    if (hasSimulationPoint) {
      projectedLabel.fromBufferAttribute(simulationPointGeometry.getAttribute('position'), 0)
        .applyMatrix4(torusGroup.matrixWorld).project(camera);
      const x = (projectedLabel.x + 1) * stageWidth / 2 + 12;
      const y = (1 - projectedLabel.y) * stageHeight / 2 - 12;
      targetLabel.style.left = `${THREE.MathUtils.clamp(x, 12, Math.max(12, stageWidth - 174))}px`;
      targetLabel.style.top = `${THREE.MathUtils.clamp(y, 64, Math.max(64, stageHeight - 24))}px`;
    }
  };
  torusGroup.add(torus);
  torus.renderOrder = 1;
  const lineGeometry = new THREE.BufferGeometry();
  const lineMaterial = new THREE.LineBasicMaterial({ color: 0x645080, transparent: true, opacity: 0.3, depthWrite: false });
  const connections = new THREE.LineSegments(lineGeometry, lineMaterial);
  connections.renderOrder = 2;
  torusGroup.add(connections);

  // A circular sprite gives round dots using one efficient Points object.
  const dotCanvas = document.createElement('canvas');
  dotCanvas.width = dotCanvas.height = 64;
  const dotContext = dotCanvas.getContext('2d');
  dotContext.fillStyle = '#ffffff';
  dotContext.beginPath();
  dotContext.arc(32, 32, 29, 0, Math.PI * 2);
  dotContext.fill();
  const dotTexture = new THREE.CanvasTexture(dotCanvas);
  const dotGeometry = new THREE.BufferGeometry();
  const dotMaterial = new THREE.PointsMaterial({
    color: 0x16875b, size: 0.033, sizeAttenuation: true,
    map: dotTexture, alphaTest: 0.02, transparent: true, depthWrite: false,
  });

  const dots = new THREE.Points(dotGeometry, dotMaterial);
  dots.renderOrder = 3;
  torusGroup.add(dots);
  // The probability fills can become almost transparent. Keep a separate
  // hollow reference mark at every surface grid site, without changing any
  // outcome's probability alpha or implying that an empty site is measurable.
  const outlineCanvas = document.createElement('canvas');
  outlineCanvas.width = outlineCanvas.height = 64;
  const outlineContext = outlineCanvas.getContext('2d');
  outlineContext.beginPath();
  outlineContext.arc(32, 32, 25, 0, Math.PI * 2);
  outlineContext.strokeStyle = '#292138';
  outlineContext.lineWidth = 14;
  outlineContext.stroke();
  outlineContext.strokeStyle = '#ffffff';
  outlineContext.lineWidth = 8;
  outlineContext.stroke();
  const outlineTexture = new THREE.CanvasTexture(outlineCanvas);
  outlineTexture.colorSpace = THREE.SRGBColorSpace;
  const outlineMaterial = new THREE.PointsMaterial({
    color: 0xffffff, size: 8, sizeAttenuation: false,
    map: outlineTexture, alphaTest: 0.02, transparent: true,
    opacity: 1, depthWrite: false, depthTest: false, toneMapped: false,
  });
  const latticeOutlines = new THREE.Points(new THREE.BufferGeometry(), outlineMaterial);
  latticeOutlines.renderOrder = 2.8;
  torusGroup.add(latticeOutlines);
  const centerDotMaterial = dotMaterial.clone();
  centerDotMaterial.color.setHex(0xc88024);
  centerDotMaterial.size = 0.09;
  const centerDots = new THREE.Points(new THREE.BufferGeometry(), centerDotMaterial);
  torusGroup.add(centerDots);
  const centerLineMaterial = new THREE.LineBasicMaterial({ color: 0xbb853b, transparent: true, opacity: 0.85, depthWrite: false });
  const centerLines = new THREE.LineSegments(new THREE.BufferGeometry(), centerLineMaterial);
  centerLines.renderOrder = 3;
  torusGroup.add(centerLines);
  const simulationPointGeometry = new THREE.BufferGeometry();
  simulationPointGeometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(3), 3));
  const simulationPointMaterial = dotMaterial.clone();
  simulationPointMaterial.color.setHex(0xff7518);
  simulationPointMaterial.size = 0.14;
  simulationPointMaterial.opacity = 1;
  simulationPointMaterial.depthTest = false;
  const simulationPoint = new THREE.Points(simulationPointGeometry, simulationPointMaterial);
  simulationPoint.visible = false;
  simulationPoint.renderOrder = 6;
  torusGroup.add(simulationPoint);
  scene.add(torusGroup);
  const probabilitySurface = createProbabilitySurface({ majorRadius, tubeRadius });
  probabilitySurface.object.renderOrder = 1.5;
  torusGroup.add(probabilitySurface.object);
  const updateHeatmap = () => {
    if (multiJointMode) {
      probabilitySurface.object.visible = false;
      heatmapLegend.hidden = true;
      return;
    }
    const bitMode = latticeSelect.value === 'bits';
    const supported = selectedPoints === null || selectedPoints.every((point) => Number.isFinite(point.probability));
    const visible = heatmapCheckbox.checked && bitMode && supported && !waitingForSimulation;
    heatmapCheckbox.disabled = !bitMode;
    probabilitySurface.update({ numBits: Number(bitSelect.value), points: supported ? selectedPoints : [], visible });
    heatmapLegend.hidden = !visible;
    heatmapMaximum.textContent = '100%';
  };
  heatmapCheckbox.addEventListener('change', updateHeatmap);

  // A geometric tube cut connects the 2D section panel with the 3D model.
  const sectionRingMaterial = new THREE.LineBasicMaterial({ color: 0xdf8a40, transparent: true, opacity: 0.9, depthWrite: false, depthTest: false });
  const sectionRing = new THREE.LineLoop(new THREE.BufferGeometry(), sectionRingMaterial);
  sectionRing.renderOrder = 5;
  sectionRing.visible = false;
  torusGroup.add(sectionRing);
  const sectionDiscMaterial = new THREE.MeshBasicMaterial({ color: 0xdf8a40, transparent: true, opacity: 0.12, side: THREE.DoubleSide, depthWrite: false, depthTest: false });
  const sectionDisc = new THREE.Mesh(new THREE.BufferGeometry(), sectionDiscMaterial);
  sectionDisc.renderOrder = 4;
  sectionDisc.visible = false;
  torusGroup.add(sectionDisc);
  const updateSectionCut = (phi) => {
    const ringPositions = [], discPositions = [];
    const center = [majorRadius * Math.cos(phi), majorRadius * Math.sin(phi), 0];
    const circumference = Array.from({ length: 64 }, (_, index) => {
      const { x, y, z } = torusSurfacePoint({ majorRadius, tubeRadius, theta: index * Math.PI * 2 / 64, phi });
      return [x, y, z];
    });
    for (let index = 0; index < 64; index++) {
      ringPositions.push(...circumference[index]);
      discPositions.push(...center, ...circumference[index], ...circumference[(index + 1) % 64]);
    }
    sectionRing.geometry.dispose();
    sectionDisc.geometry.dispose();
    sectionRing.geometry = new THREE.BufferGeometry();
    sectionRing.geometry.setAttribute('position', new THREE.Float32BufferAttribute(ringPositions, 3));
    sectionDisc.geometry = new THREE.BufferGeometry();
    sectionDisc.geometry.setAttribute('position', new THREE.Float32BufferAttribute(discPositions, 3));
  };
  const section = createCrossSection({
    canvas: document.getElementById('cross-section-canvas'),
    slider: document.getElementById('cross-section-slider'),
    output: document.getElementById('cross-section-angle'),
    previousButton: document.getElementById('cross-section-previous'),
    nextButton: document.getElementById('cross-section-next'),
    targetButton: document.getElementById('cross-section-target'),
    note: document.getElementById('cross-section-note'),
    tubeRadius, onSliceChange: updateSectionCut,
  });
  const setCrossSectionVisible = (visible) => {
    visible = Boolean(visible) && !multiJointMode;
    crossSectionVisible = visible;
    document.querySelector('.experience').classList.toggle('section-open', visible);
    crossSectionPanel.hidden = !visible;
    crossSectionToggle.setAttribute('aria-pressed', String(visible));
    sectionRing.visible = visible;
    sectionDisc.visible = visible;
    section.setVisible(visible);
    if (visible) updateSectionCut(section.angle);
  };
  crossSectionToggle.addEventListener('click', () => setCrossSectionVisible(!crossSectionVisible));
  document.getElementById('cross-section-close').addEventListener('click', () => {
    setCrossSectionVisible(false);
    crossSectionToggle.focus();
  });

  const setMultiJointMode = (enabled) => {
    const changed = multiJointMode !== enabled;
    if (enabled && changed) sectionBeforeArmView = crossSectionVisible;
    multiJointMode = enabled;
    document.querySelector('.experience').classList.toggle('multi-joint-mode', enabled);
    stage.hidden = enabled;
    torusGroup.visible = !enabled;
    if (enabled) setCrossSectionVisible(false);
    else if (changed && sectionBeforeArmView) setCrossSectionVisible(true);
    for (const control of [shellButton, linesButton, wireframeButton, resetButton, crossSectionToggle]) {
      control.disabled = enabled;
    }
    crossSectionToggle.hidden = enabled;
    heatmapCheckbox.disabled = enabled || latticeSelect.value !== 'bits';
    heatmapCheckbox.closest('label').hidden = enabled;
    latticeSelect.disabled = enabled || waitingForSimulation;
    bitSelect.disabled = enabled || waitingForSimulation || latticeSelect.value !== 'bits';
    if (enabled) heatmapLegend.hidden = true;
    visualizerView.value = enabled ? 'arm' : 'torus';
    viewTitle.textContent = enabled ? 'Robot IK' : 'Torus';
    const spatial = !simulationInput || isSpatialInput(simulationInput);
    document.querySelector('.subtitle').textContent = enabled
      ? simulationInput ? `${simulationInput.numJoints ?? 2} joints · ${spatial ? '3D' : 'planar'} arm · MuJoCo`
        : '3D robot arm · MuJoCo'
      : '2D planar joint angles · φ around the torus.';
  };

  const refreshVisibility = () => {
    if (multiJointMode) {
      probabilitySurface.object.visible = false;
      heatmapLegend.hidden = true;
      return;
    }
    const bitMode = latticeSelect.value === 'bits';
    dots.visible = !waitingForSimulation;
    latticeOutlines.visible = bitMode && !waitingForSimulation;
    centerDots.visible = bitMode && selectedPoints === null && !waitingForSimulation;
    centerLines.visible = bitMode && selectedPoints === null && linesVisible && !waitingForSimulation;
    connections.visible = linesVisible && !waitingForSimulation;
    simulationPoint.visible = hasSimulationPoint;
    // Waiting hides the old distribution, while the target remains visible.
    probabilitySurface.object.visible = heatmapCheckbox.checked && bitMode
      && !waitingForSimulation && (selectedPoints === null || selectedPoints.every((point) => Number.isFinite(point.probability)));
    heatmapLegend.hidden = !probabilitySurface.object.visible;
  };
  const updateLattice = (announce = true) => {
    if (multiJointMode) return;
    const bitMode = latticeSelect.value === 'bits';
    const numBits = Number(bitSelect.value);
    const selectionMode = bitMode && selectedPoints !== null;
    if (bitMode && currentBitGraph?.numBits !== numBits) {
      currentBitGraph = buildTorusGraph({ majorRadius, tubeRadius, numBits });
      latticeOutlines.geometry.dispose();
      latticeOutlines.geometry = new THREE.BufferGeometry();
      latticeOutlines.geometry.setAttribute('position', new THREE.BufferAttribute(currentBitGraph.surroundingDotPositions, 3));
    }
    const lattice = selectionMode
      ? selectTorusGraphPoints(currentBitGraph, selectedPoints)
      : bitMode
      ? currentBitGraph
      : buildTorusLattice({ majorRadius, tubeRadius, spacing: dotSpacing });
    if (selectionMode) {
      lattice.count = lattice.nodes.length;
      lattice.totalCount = (2 ** numBits) ** 2;
      lattice.opacity = torusDotOpacity(lattice.count, lattice.totalCount);
    }
    const weighted = selectionMode && selectedPoints.length > 0
      && selectedPoints.every((point) => Number.isFinite(point.probability));
    const nextLines = new THREE.BufferGeometry();
    nextLines.setAttribute('position', new THREE.BufferAttribute(bitMode && !selectionMode ? lattice.connectionLinePositions : lattice.linePositions, 3));
    const nextDots = new THREE.BufferGeometry();
    nextDots.setAttribute('position', new THREE.BufferAttribute(bitMode && !selectionMode ? lattice.surroundingDotPositions : lattice.dotPositions, 3));
    if (weighted) {
      // These are unconditional probabilities of joint-angle measurements.
      // Each dot's alpha is relative to the strongest outcome in this frame.
      // Uniform probabilities therefore start at full opacity, not 1/K.
      const count = 2 ** numBits;
      const keyFor = ({ theta, phi }) =>
        `${Math.round(theta * count / (2 * Math.PI)) % count}:${Math.round(phi * count / (2 * Math.PI)) % count}`;
      const probabilities = new Map(selectedPoints.map((point) => [keyFor(point), point.probability]));
      const maximum = maximumProbability(selectedPoints);
      const colors = lattice.nodes.flatMap((node) => {
        const probability = probabilities.get(keyFor(node)) ?? 0;
        // Hue uses the fixed 0–100% legend; alpha still emphasizes likely dots.
        const [red, green, blue] = heatColor(probability);
        const color = new THREE.Color().setRGB(red, green, blue, THREE.SRGBColorSpace);
        return [color.r, color.g, color.b, probabilityOpacity(probability, maximum)];
      });
      // Three.js enables per-vertex alpha for a four-component color attribute.
      nextDots.setAttribute('color', new THREE.Float32BufferAttribute(colors, 4));
    }
    if (dotMaterial.vertexColors !== weighted) {
      dotMaterial.vertexColors = weighted;
      dotMaterial.needsUpdate = true;
    }
    dotMaterial.color.setHex(weighted ? 0xffffff : 0x16875b);
    // The old alpha cutoff would discard weak nonzero outcomes completely.
    dotMaterial.alphaTest = weighted ? 0 : 0.02;
    const nextCenterDots = new THREE.BufferGeometry();
    nextCenterDots.setAttribute('position', new THREE.BufferAttribute(bitMode && !selectionMode ? lattice.centerDotPositions : new Float32Array(), 3));
    const nextCenterLines = new THREE.BufferGeometry();
    nextCenterLines.setAttribute('position', new THREE.BufferAttribute(bitMode && !selectionMode ? lattice.centerLinePositions : new Float32Array(), 3));
    connections.geometry.dispose();
    dots.geometry.dispose();
    centerDots.geometry.dispose();
    centerLines.geometry.dispose();
    connections.geometry = nextLines;
    dots.geometry = nextDots;
    centerDots.geometry = nextCenterDots;
    centerLines.geometry = nextCenterLines;
    refreshVisibility();
    // Probability colors should remain readable at the default camera zoom.
    // Screen-sized reference markers remain legible over the heatmap. Reduce
    // their diameter on dense grids; the probability fills fit inside them.
    const outlineSize = Math.max(2.5, Math.min(8, 24 / Math.sqrt(2 ** numBits)));
    outlineMaterial.size = outlineSize;
    if (dotMaterial.sizeAttenuation !== !bitMode) {
      dotMaterial.sizeAttenuation = !bitMode;
      dotMaterial.needsUpdate = true;
    }
    dotMaterial.size = bitMode ? outlineSize * (weighted ? 0.62 : 0.5) : 0.033;
    dotMaterial.opacity = weighted ? 1 : selectionMode ? lattice.opacity : bitMode ? 1 : 0.3;
    centerDotMaterial.opacity = dotMaterial.opacity;
    lineMaterial.opacity = bitMode ? 0.7 : 0.3;
    bitsField.hidden = !bitMode;
    bitSelect.disabled = !bitMode || waitingForSimulation;
    document.getElementById('lattice-info').textContent = selectionMode
      ? weighted ? `${lattice.count} measurable angle pairs · outlines show the grid; fill opacity shows probability`
      : `${lattice.count} of ${lattice.totalCount} surface dots · ${Math.round(lattice.opacity * 100)}% opacity`
      : bitMode
      ? `${lattice.centerIndices.length.toLocaleString()} center dots · ${lattice.surroundingDotPositions.length / 3} surrounding dots`
      : `${lattice.nodes.length.toLocaleString()} dots · spacing ${dotSpacing}`;
    const latticeDescription = weighted
      ? `${lattice.count} measurable angle pairs. Outlines mark all angle-grid locations. Fill opacity is each probability divided by the largest probability`
      : selectionMode
      ? `${lattice.count} selected surface dots at ${Math.round(lattice.opacity * 100)} percent opacity`
      : bitMode
      ? 'gold dots on the middle circle, each surrounded by a circle of green dots'
      : 'a volume lattice';
    canvas.setAttribute('aria-label', `Interactive torus with ${latticeDescription}. Drag to orbit and scroll to zoom.`);
    section.update({ numBits, points: selectedPoints, input: hasSimulationPoint ? simulationInput : null, bitMode, volumeSites: lattice.sites ?? [] });
    updateHeatmap();
    if (announce) {
      announcement.textContent = bitMode
        ? `Bit lattice selected. ${lattice.centerIndices.length} gold center dots, each surrounded by ${2 ** numBits} green dots. ${lattice.nodes.length} dots in total.`
        : `Volume lattice selected. ${lattice.nodes.length} dots.`;
    }
  };
  const useManualView = (view = 'torus') => {
    robotArm.hold('Manual lattice view. Arm held at the last displayed pose.');
    const previousController = simulationController;
    simulationController = null;
    activeSessionId = null;
    previousController?.abort();
    // A paused producer must be released when its page leaves simulation mode.
    if (lastSimulationState?.sessionId && !lastSimulationState.progress?.completed) {
      requestSimulation('/api/simulation/cancel', { method: 'POST', body: { sessionId: lastSimulationState.sessionId } }).catch(() => {});
    }
    lastSimulationState = null;
    simulationInput = null;
    hasSimulationPoint = false;
    targetLabel.hidden = true;
    updatePlaybackControls(null);
    selectedPoints = null;
    setWaiting(false);
    setMultiJointMode(view === 'arm');
    if (view === 'arm') {
      void robotArm.showDefault3D();
      setSimulationStatus('3D arm ready. Start to receive a robot IK simulation.', 'idle');
    } else {
      robotArm.showTorusView();
      updateLattice();
      setSimulationStatus('2D torus view. Start to receive a planar IK simulation.', 'idle');
    }
  };
  latticeSelect.addEventListener('change', () => useManualView('torus'));
  bitSelect.addEventListener('change', () => useManualView('torus'));
  visualizerView.addEventListener('change', () => useManualView(visualizerView.value));
  updateLattice(false);
  linesButton.addEventListener('click', () => {
    linesVisible = !linesVisible;
    refreshVisibility();
    linesButton.setAttribute('aria-pressed', String(linesVisible));
    announcement.textContent = linesVisible ? 'Lattice lines visible.' : 'Lattice lines hidden.';
  });

  const setSimulationStatus = (text, state) => {
    simulationStatus.textContent = text;
    simulationStatus.dataset.state = state;
  };
  const setWaiting = (waiting) => {
    waitingForSimulation = waiting;
    startSimulationButton.disabled = waiting;
    startSimulationButton.textContent = waiting ? 'Waiting…' : 'Start Simulation';
    cancelSimulationButton.hidden = !(simulationController && activeSessionId);
    cancelSimulationButton.textContent = waiting ? 'Cancel wait' : 'Stop simulation';
    latticeSelect.disabled = waiting || multiJointMode;
    bitSelect.disabled = waiting || multiJointMode || latticeSelect.value !== 'bits';
    visualizerView.disabled = waiting || recordedDemo;
    refreshVisibility();
  };
  const requestSimulation = async (path, { method = 'GET', body, signal } = {}) => {
    const timeout = AbortSignal.timeout(10000);
    const response = await fetch(path, {
      method,
      cache: 'no-store',
      signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
      headers: { Accept: 'application/json', ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
    });
    if (!response.headers.get('content-type')?.includes('application/json')) {
      throw new Error('Restart the torus server to enable simulations.');
    }
    const state = await response.json();
    if (!response.ok) throw new Error(state.error || `Simulation request failed (${response.status}).`);
    return state;
  };
  const updatePlaybackControls = (state) => {
    const active = state?.sessionId === activeSessionId && simulationController
      && ['waiting', 'ready'].includes(state?.status) && !state.progress?.completed;
    const playback = state?.playback;
    nextStepButton.disabled = !active || !playback?.waitingForContinue || playbackControlBusy;
    skipToEndButton.disabled = !active || playback?.skipToEnd || playbackControlBusy;
    pauseAfterStep.disabled = playbackControlBusy || Boolean(active && playback?.skipToEnd);
    if (active && playback) pauseAfterStep.checked = playback.pauseAfterStep;
    cancelSimulationButton.hidden = !active;
    cancelSimulationButton.textContent = waitingForSimulation ? 'Cancel wait' : 'Stop simulation';
    visualizerView.disabled = Boolean(active) || recordedDemo;
  };
  const applyPlaybackState = (state) => {
    if (lastSimulationState?.sessionId === state.sessionId && state.revision < lastSimulationState.revision) {
      return false;
    }
    lastSimulationState = state;
    if (!capture) robotArm.update(state);
    updatePlaybackControls(state);
    if (state.playback?.waitingForContinue && !state.progress?.completed) {
      const progress = state.progress;
      if (progress.kind === 'sector') {
        setSimulationStatus(`Paused at sector stage ${progress.step}/${progress.totalSteps} · ${progress.stageLabel}. ${progress.retainedShots}/${progress.shots} shots retained. Choose Next step or Skip to end.`, 'paused');
      } else {
        setSimulationStatus(`Paused after ${progress.step === 0 ? 'preparation' : `Grover step ${progress.step}`} (${progress.step}/${progress.totalSteps}) · accepted ${(100 * progress.successProbability).toFixed(2)}%. Choose Next step or Skip to end.`, 'paused');
      }
    }
    return true;
  };
  const controlPlayback = async (action) => {
    if (!activeSessionId || !simulationController || playbackControlBusy) return;
    const sessionId = activeSessionId;
    const controller = simulationController;
    const step = lastSimulationState?.playback?.pausedStep;
    playbackControlBusy = true;
    updatePlaybackControls(lastSimulationState);
    try {
      const state = await requestSimulation('/api/simulation/control', {
        method: 'POST', signal: controller.signal,
        body: { sessionId, action, ...(action === 'next' ? { step } : {}) },
      });
      if (simulationController !== controller || sessionId !== activeSessionId) return;
      if (!applyPlaybackState(state)) return;
      if (!state.playback?.waitingForContinue) {
        setSimulationStatus(action === 'skip' ? 'Running remaining steps without pauses…' : 'Continuing simulation…', 'selected');
      }
    } catch (cause) {
      if (simulationController === controller && cause.name !== 'AbortError') {
        setSimulationStatus(`${cause.message} Restart the server if playback controls are unavailable.`, 'error');
      }
    } finally {
      playbackControlBusy = false;
      updatePlaybackControls(lastSimulationState);
    }
  };
  nextStepButton.addEventListener('click', () => controlPlayback('next'));
  skipToEndButton.addEventListener('click', () => controlPlayback('skip'));
  pauseAfterStep.addEventListener('change', () => controlPlayback(pauseAfterStep.checked ? 'pause' : 'resume'));
  const pausePolling = (signal) => new Promise((resolve, reject) => {
    const stop = () => {
      clearTimeout(timer);
      reject(new DOMException('Simulation cancelled.', 'AbortError'));
    };
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', stop);
      resolve();
    }, 500);
    if (signal.aborted) stop();
    else signal.addEventListener('abort', stop, { once: true });
  });
  const applySimulationResult = (input) => {
    if (!input || !Number.isInteger(input.numBits) || input.numBits < 1 || input.numBits > 6) {
      throw new Error('The server returned an invalid bit count.');
    }
    latticeSelect.value = 'bits';
    bitSelect.value = String(input.numBits);
    selectedPoints = null;
    simulationInput = input;
    setMultiJointMode(requiresArmView(input));
    if (multiJointMode) {
      hasSimulationPoint = false;
      targetLabel.hidden = true;
      setWaiting(false);
      document.getElementById('lattice-info').textContent = `${input.numJoints ?? 2} joints · joint configurations are shown in the arm view`;
      setSimulationStatus(`${input.algorithm === 'sector' ? 'Sector' : 'Grover'} IK connected · ${input.numJoints ?? 2} joints. Waiting for joint configurations…`, 'selected');
      announcement.textContent = simulationStatus.textContent;
      return;
    }
    const point = torusSurfacePoint({ majorRadius, tubeRadius, theta: input.theta, phi: input.phi });
    const attribute = simulationPointGeometry.getAttribute('position');
    attribute.setXYZ(0, point.x, point.y, point.z);
    attribute.needsUpdate = true;
    simulationPointGeometry.computeBoundingSphere();
    hasSimulationPoint = input.showTarget !== false;
    targetLabel.querySelector('strong').textContent = input.algorithm === 'sector' ? 'Target direction reference' : 'Target';
    targetAngles.textContent = `θ = ${(input.theta * 180 / Math.PI).toFixed(1)}° · φ = ${(input.phi * 180 / Math.PI).toFixed(1)}°`;
    targetLabel.hidden = !hasSimulationPoint;
    document.getElementById('probability-caption').textContent = input.probabilitySource === 'shot_frequency' ? 'Sampled outcome frequency' : 'Measurement probability';
    updateLattice(false);
    setWaiting(false);
    setSimulationStatus(input.algorithm === 'sector'
      ? 'Sector IK connected. θ is yaw; φ is pitch. Waiting for circuit stages…'
      : `Orange point: θ = ${input.theta.toFixed(4)}, φ = ${input.phi.toFixed(4)} rad. Waiting for point lists…`, 'complete');
    announcement.textContent = `Initial input received. ${input.numBits} bits. Orange surface point at theta ${input.theta} and phi ${input.phi} radians. Listening for selected lattice points.`;
  };
  const applySelectedPoints = (points, progress = null) => {
    if (multiJointMode) {
      const candidates = points.filter(point => point.probability > 0.01).length;
      if (progress?.kind === 'sector') {
        setSimulationStatus(`${progress.completed ? 'Completed · ' : ''}Sector stage ${progress.step}/${progress.totalSteps} · ${progress.stageLabel} · ${candidates} configurations above 1% · ${progress.retainedShots}/${progress.shots} shots retained. ${progress.conditional ? 'Frequencies conditioned on the selected coordinate.' : 'Unconditional sampled frequencies.'}`, progress.completed ? 'complete' : 'selected');
        announcement.textContent = simulationStatus.textContent;
        return;
      }
      const stage = progress ? `${progress.completed ? 'Completed' : 'Grover'} step ${progress.step}/${progress.totalSteps}` : 'Grover';
      const accepted = progress ? ` · accepted ${(100 * progress.successProbability).toFixed(2)}%` : '';
      setSimulationStatus(`${stage} · ${simulationInput.numJoints ?? 2} joints · ${candidates} configurations above 1%${accepted}.`, progress?.completed ? 'complete' : 'selected');
      announcement.textContent = simulationStatus.textContent;
      return;
    }
    selectedPoints = points;
    updateLattice(false);
    const count = dots.geometry.getAttribute('position').count;
    const total = (2 ** Number(bitSelect.value)) ** 2;
    if (progress) {
      if (progress.kind === 'sector') {
        setSimulationStatus(`${progress.completed ? 'Completed · ' : ''}Sector stage ${progress.step}/${progress.totalSteps} · ${progress.stageLabel} · ${count} angle pairs · ${progress.retainedShots}/${progress.shots} shots retained. ${progress.conditional ? 'Frequencies conditioned on the selected coordinate.' : 'Unconditional sampled frequencies.'}`, progress.completed ? 'complete' : 'selected');
        announcement.textContent = simulationStatus.textContent;
        return;
      }
      const state = progress.completed ? 'Completed' : 'Grover';
      setSimulationStatus(`${state} step ${progress.step}/${progress.totalSteps} · ${count} measurable angle pairs · accepted ${(100 * progress.successProbability).toFixed(2)}%. More opaque dots are more likely.`, progress.completed ? 'complete' : 'selected');
      announcement.textContent = simulationStatus.textContent;
    } else {
      setSimulationStatus(`${count} of ${total} surface dots retained · ${Math.round(torusDotOpacity(count, total) * 100)}% opacity. Listening for updates…`, 'selected');
      announcement.textContent = `${count} selected surface dots remain. All other dots hidden. Opacity ${Math.round(dotMaterial.opacity * 100)} percent.`;
    }
  };
  const watchSimulation = async (presentationSession = null) => {
    if (waitingForSimulation) return;
    const previousSessionId = activeSessionId;
    if (previousSessionId && !lastSimulationState?.progress?.completed) {
      requestSimulation('/api/simulation/cancel', { method: 'POST', body: { sessionId: previousSessionId } }).catch(() => {});
    }
    simulationController?.abort();
    const controller = new AbortController();
    simulationController = controller;
    activeSessionId = null;
    lastSimulationState = null;
    updatePlaybackControls(null);
    setWaiting(true);
    robotArm.hold('Waiting for a new simulation…');
    cancelSimulationButton.disabled = true;
    setSimulationStatus(presentationSession ? 'Connecting to the presentation run…' : 'Starting simulation…', 'waiting');
    try {
      const started = presentationSession
        ? await requestSimulation(`/api/simulation?sessionId=${encodeURIComponent(presentationSession)}`, { signal: controller.signal })
        : await requestSimulation('/api/simulation/start', { method: 'POST', body: { pauseAfterStep: pauseAfterStep.checked }, signal: controller.signal });
      if (controller.signal.aborted) return;
      if (presentationSession && started.sessionId !== presentationSession) {
        throw new Error('This presentation run is no longer active. Launch a new run from the slide.');
      }
      activeSessionId = started.sessionId;
      if (!['waiting', 'ready'].includes(started.status) || !activeSessionId) throw new Error('The server could not connect to a simulation.');
      if (pauseAfterStep.checked && !started.playback) throw new Error('Restart the torus server to enable manual step controls.');
      applyPlaybackState(started);
      cancelSimulationButton.disabled = false;
      setSimulationStatus('Waiting for numBits and joint angles…', 'waiting');
      let receivedInitialInput = false;
      let lastRevision = -1;
      let state = started;
      while (!controller.signal.aborted) {
        if (state.sessionId !== activeSessionId) throw new Error('Another simulation was started. Start again to receive a result here.');
        // A control reply can arrive before an older in-flight polling reply.
        if (lastSimulationState?.sessionId === state.sessionId && state.revision < lastSimulationState.revision) {
          await pausePolling(controller.signal);
          state = await requestSimulation(`/api/simulation?sessionId=${encodeURIComponent(activeSessionId)}`, { signal: controller.signal });
          continue;
        }
        if (state.status === 'ready') {
          if (!receivedInitialInput) {
            applySimulationResult(state.input);
            receivedInitialInput = true;
          }
          if (state.revision !== lastRevision && state.points !== null && state.points !== undefined) {
            applySelectedPoints(state.points, state.progress);
          }
          lastRevision = state.revision;
          applyPlaybackState(state);
          if (state.progress?.completed) break;
        }
        if (state.status === 'cancelled') throw new DOMException('Simulation cancelled.', 'AbortError');
        if (state.status === 'waiting') applyPlaybackState(state);
        if (!['waiting', 'ready'].includes(state.status)) throw new Error('The server is no longer waiting. Start a new simulation.');
        await pausePolling(controller.signal);
        state = await requestSimulation(`/api/simulation?sessionId=${encodeURIComponent(activeSessionId)}`, { signal: controller.signal });
      }
    } catch (cause) {
      if (simulationController === controller) {
        robotArm.hold(cause.name === 'AbortError'
          ? 'Simulation stopped. Arm held at the last displayed pose.'
          : 'Simulation stream ended. Arm held at the last displayed pose.');
        if (cause.name === 'AbortError') setSimulationStatus('Simulation stopped.', 'idle');
        else setSimulationStatus(cause.message || 'The simulation server could not be reached.', 'error');
      }
    } finally {
      if (simulationController === controller) {
        simulationController = null;
        activeSessionId = null;
        setWaiting(false);
        updatePlaybackControls(null);
      }
    }
  };
  startSimulationButton.addEventListener('click', () => watchSimulation());
  const presentationSession = new URLSearchParams(location.search).get('presentationSession');
  if (/^[a-f0-9]{32}$/.test(presentationSession ?? '')) watchSimulation(presentationSession);
  cancelSimulationButton.addEventListener('click', async () => {
    if (!simulationController || !activeSessionId) return;
    const controller = simulationController;
    const sessionId = activeSessionId;
    cancelSimulationButton.disabled = true;
    try {
      const state = await requestSimulation('/api/simulation/cancel', { method: 'POST', body: { sessionId } });
      if (simulationController !== controller || activeSessionId !== sessionId) return;
      // A result that arrived just before cancellation is still displayed.
      if (state.status === 'cancelled') {
        robotArm.hold('Simulation stopped. Arm held at the last displayed pose.');
        controller.abort();
      }
    } catch (cause) {
      if (simulationController === controller) {
        setSimulationStatus(`Could not cancel: ${cause.message}`, 'error');
        cancelSimulationButton.disabled = false;
      }
    }
  });

  scene.add(new THREE.HemisphereLight(0xf0eaff, 0x514366, 2.4));
  const key = new THREE.DirectionalLight(0xfff5ec, 4.2);
  key.position.set(-3, 5, 4);
  scene.add(key);
  const fill = new THREE.DirectionalLight(0xc4c4ff, 1.6);
  fill.position.set(4, 1, 2);
  scene.add(fill);
  const rim = new THREE.DirectionalLight(0xf8dfff, 3);
  rim.position.set(1, 2, -4);
  scene.add(rim);

  const initialPosition = new THREE.Vector3(3.4, 4.6, 5.8).normalize();
  let homeDistance = 7.6;
  const resize = () => {
    const { width, height } = stage.getBoundingClientRect();
    // The arm-only view hides this stage; keep the camera and WebGL target intact.
    if (width < 1 || height < 1) return;
    stageWidth = width;
    stageHeight = height;
    camera.aspect = width / Math.max(height, 1);
    // Keep the torus comfortably inside portrait displays without clipping.
    const nextDistance = Math.max(7.6, 6 / Math.max(camera.aspect, 0.4));
    const relativeDistance = camera.position.distanceTo(controls.target) / homeDistance;
    homeDistance = nextDistance;
    controls.maxDistance = Math.max(10, homeDistance * 1.7);
    if (camera.position.lengthSq() === 0) {
      camera.position.copy(initialPosition).multiplyScalar(homeDistance);
    } else {
      camera.position.sub(controls.target).normalize().multiplyScalar(
        THREE.MathUtils.clamp(relativeDistance * homeDistance, controls.minDistance, controls.maxDistance),
      ).add(controls.target);
    }
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
    section.resize();
    controls.update();
  };
  // A new camera starts at the origin; resize sets a responsive initial view.
  camera.position.set(0, 0, 0);
  resize();
  const resizeObserver = new ResizeObserver(resize);
  resizeObserver.observe(stage);

  const resetView = () => {
    // Reset OrbitControls first to clear any remaining drag inertia.
    controls.reset();
    controls.target.set(0, 0, 0);
    camera.position.copy(initialPosition).multiplyScalar(homeDistance);
    controls.update();
    announcement.textContent = 'View reset.';
  };
  controls.saveState();
  resetButton.addEventListener('click', resetView);
  wireframeButton.addEventListener('click', () => {
    material.wireframe = !material.wireframe;
    torus.visible = true;
    material.opacity = material.wireframe ? 0.14 : 0.10;
    shellButton.setAttribute('aria-pressed', 'true');
    wireframeButton.setAttribute('aria-pressed', String(material.wireframe));
    announcement.textContent = material.wireframe ? 'Wireframe enabled.' : 'Solid surface enabled.';
  });

  shellButton.addEventListener('click', () => {
    torus.visible = !torus.visible;
    shellButton.setAttribute('aria-pressed', String(torus.visible));
    announcement.textContent = torus.visible ? 'Torus shell visible.' : 'Torus shell hidden. Lattice remains visible.';
  });

  canvas.addEventListener('keydown', (event) => {
    const supported = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', '+', '=', '-', '_', 'Home'];
    if (!supported.includes(event.key)) return;
    event.preventDefault();
    if (event.key === 'Home') return resetView();
    const offset = camera.position.clone().sub(controls.target);
    const spherical = new THREE.Spherical().setFromVector3(offset);
    const angle = Math.PI / 24;
    if (event.key === 'ArrowLeft') spherical.theta -= angle;
    if (event.key === 'ArrowRight') spherical.theta += angle;
    if (event.key === 'ArrowUp') spherical.phi -= angle;
    if (event.key === 'ArrowDown') spherical.phi += angle;
    if (event.key === '+' || event.key === '=') spherical.radius *= 0.9;
    if (event.key === '-' || event.key === '_') spherical.radius *= 1.1;
    spherical.radius = THREE.MathUtils.clamp(spherical.radius, controls.minDistance, controls.maxDistance);
    spherical.makeSafe();
    camera.position.setFromSpherical(spherical).add(controls.target);
    controls.update();
  });
  reducedMotion.addEventListener('change', () => { controls.enableDamping = !reducedMotion.matches; });

  canvas.addEventListener('webglcontextlost', (event) => {
    event.preventDefault();
    renderer.setAnimationLoop(null);
    showError('The 3D display was interrupted. Reload this page to restore your torus.');
  });
  loading.hidden = true;
  stage.setAttribute('aria-busy', 'false');
  const render = () => {
    if (multiJointMode) return;
    controls.update();
    renderer.render(scene, camera);
    // Project after rendering, when the world and camera matrices are current.
    updateAngleLabels();
  };
  if (!capture) renderer.setAnimationLoop(render);
  const initialView = initialVisualizerView(window.location.search);
  if (recordedDemo || presentationSession || capture) {
    setMultiJointMode(initialView === 'arm');
  } else {
    useManualView(initialView);
  }
  let demonstrationSession = null;
  const demonstration = createDemoPlayback({ onFrame: (state) => {
    if (demonstrationSession !== state.sessionId) {
      demonstrationSession = state.sessionId;
      applySimulationResult(state.input);
    }
    applySelectedPoints(state.points, state.progress);
    applyPlaybackState(state);
    latticeSelect.disabled = true;
    bitSelect.disabled = true;
  } });
  if (capture) {
    import('./demo-capture.js').then(({ setupDemoCapture }) =>
      setupDemoCapture({ playback: demonstration, robotArm, render })).catch((cause) => {
        console.error(cause);
        showError(`Video capture could not start: ${cause.message}`);
      });
  }
  window.addEventListener('pagehide', (event) => {
    if (event.persisted) return;
    demonstration?.dispose();
    renderer.setAnimationLoop(null);
    resizeObserver.disconnect();
    controls.dispose();
    if (lastSimulationState?.sessionId && !lastSimulationState.progress?.completed && simulationController) {
      // Releasing the server wait on reload/close prevents a stranded producer.
      navigator.sendBeacon('/api/simulation/cancel', new Blob(
        [JSON.stringify({ sessionId: lastSimulationState.sessionId })], { type: 'application/json' },
      ));
    }
    simulationController?.abort();
    scene.traverse((object) => {
      object.geometry?.dispose();
    });
    material.dispose();
    lineMaterial.dispose();
    dotMaterial.dispose();
    centerDotMaterial.dispose();
    centerLineMaterial.dispose();
    simulationPointMaterial.dispose();
    outlineMaterial.dispose();
    outlineTexture.dispose();
    sectionRingMaterial.dispose();
    sectionDiscMaterial.dispose();
    section.dispose();
    probabilitySurface.dispose();
    dotTexture.dispose();
    renderer.dispose();
    robotArm.dispose();
  }, { once: true });
}

try {
  createTorus();
} catch (cause) {
  console.error(cause);
  showError('The torus needs a browser with WebGL 2 enabled. Try a current version of Edge, Chrome, or Firefox with graphics acceleration turned on.');
}
