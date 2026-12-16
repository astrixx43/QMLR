import { makePanelMovable } from './panel-drag.js';
import { makePanelResizable } from './panel-resize.js';
import { makePoseWindowExpandable } from './pose-window.js';
import { poseCandidates, candidatePose } from './pose-candidates.js';
import { requiresArmView } from './visualizer-mode.js';
import { makeArmCameraControls } from './arm-camera.js';

// The browser plays actual MuJoCo-rendered frames; Three.js only draws the torus.
export function createRobotArm() {
  const toggle = document.getElementById('robot-arm-toggle');
  const panel = document.getElementById('robot-arm-panel');
  const image = document.getElementById('robot-arm-image');
  const placeholder = document.getElementById('robot-arm-placeholder');
  const status = document.getElementById('robot-arm-status');
  const angles = document.getElementById('robot-arm-angles');
  const probability = document.getElementById('robot-arm-probability');
  const ties = document.getElementById('robot-arm-ties');
  const retry = document.getElementById('robot-arm-retry');
  const heading = document.getElementById('robot-arm-heading');
  const viewport = document.getElementById('robot-arm-viewport');
  const cameraHint = document.getElementById('robot-camera-hint');
  const previous = document.getElementById('robot-pose-previous');
  const next = document.getElementById('robot-pose-next');
  const candidateReadout = document.getElementById('robot-pose-position');
  const modelReadout = document.getElementById('robot-arm-model');
  let panelResize = null;
  let panelMovement = null;
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  let sessionId = null;
  let lastQueuedId = 0;
  let queue = [];
  let generation = 0;
  let running = false;
  let controller = null;
  let imageUrl = null;
  let frameCount = 16;
  let durationMs = 650;
  let disposed = false;
  let currentPose = null;
  let displayedPose = null;
  let candidates = [];
  let candidateIndex = -1;
  let browsing = false;
  let retryPose = null;
  let wheelDistance = 0;
  let previewActive = false;
  const portable = new URLSearchParams(window.location?.search ?? '').get('portable') === '1';
  let cameraControls = null;
  let cameraRevision = 0;
  let frameRequestSerial = 0;
  let displayedRequestSerial = 0;
  let cameraTimer = null;
  let cameraBusy = false;
  let cameraController = null;
  let shownPose = null;
  let shownFrame = null;
  let activeFrame = null;
  const attachPanelControls = () => {
    if (disposed || panelResize || panelMovement) return;
    panelResize = makePanelResizable({ panel, handle: document.getElementById('robot-arm-resize') });
    panelMovement = makePanelMovable({ panel, handle: document.getElementById('robot-arm-handle') });
  };
  attachPanelControls();
  const expanding = makePoseWindowExpandable({ panel, reducedMotion,
    onSuspend() {
      panelResize?.dispose(); panelMovement?.dispose();
      panelResize = panelMovement = null;
    }, onResume: attachPanelControls,
  });
  const updateCandidateControls = () => {
    previous.disabled = candidateIndex <= 0;
    next.disabled = candidateIndex < 0 || candidateIndex >= candidates.length - 1;
    candidateReadout.textContent = candidates.length
      ? `${candidateIndex + 1} / ${candidates.length} above 1%`
      : displayedPose?.weighted ? 'No configurations above 1% in this step.'
        : 'Configurations with probability >1%';
    if (cameraHint) cameraHint.textContent = portable ? 'Recorded MuJoCo view'
      : candidates.length > 1 ? 'Drag to orbit · Scroll to browse · Ctrl+scroll to zoom'
        : 'Drag to orbit · Scroll to zoom';
  };
  const setBrowsePose = pose => {
    displayedPose = pose;
    candidates = pose?.candidates ?? [];
    const matching = candidates.findIndex(candidate => String(candidate.basisIndex) === String(pose?.basisIndex));
    candidateIndex = candidates.length ? Math.max(0, matching) : -1;
    browsing = false;
    retryPose = null;
    wheelDistance = 0;
    updateCandidateControls();
  };

  const stepLabel = (pose) => pose.step === null
    ? `Distribution ${pose.id}`
    : pose.kind === 'sector' ? `Sector stage ${pose.step}/${pose.totalSteps} · ${pose.stageLabel}`
    : pose.step === 0 ? `Preparation · step 0/${pose.totalSteps}`
      : `Grover step ${pose.step}/${pose.totalSteps}`;

  const cancelCameraRefresh = () => {
    clearTimeout(cameraTimer);
    cameraTimer = null;
    cameraController?.abort();
    cameraController = null;
    cameraRevision += 1;
  };
  const cancelFrames = () => {
    generation += 1;
    controller?.abort();
    controller = null;
    running = false;
    cancelCameraRefresh();
  };
  const hold = (message = 'Arm held at the last displayed pose.') => {
    cancelFrames();
    queue = [];
    currentPose = null;
    previewActive = false;
    shownPose = null;
    shownFrame = null;
    setBrowsePose(null);
    status.textContent = message;
    retry.hidden = true;
  };
  const wait = (milliseconds, signal) => new Promise((resolve, reject) => {
    const stop = () => {
      clearTimeout(timer);
      reject(new DOMException('Animation stopped.', 'AbortError'));
    };
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', stop);
      resolve();
    }, Math.max(0, milliseconds));
    if (signal.aborted) stop();
    else signal.addEventListener('abort', stop, { once: true });
  });
  const describe = (pose, moving) => {
    const label = stepLabel(pose);
    status.textContent = `${moving ? 'Moving to ' : ''}${label}${queue.length ? ` · ${queue.length} queued` : ''}`;
    const sector = pose.model === 'sector_yaw_pitch';
    const yawPitch = sector || pose.model === 'spatial_chain';
    const sampled = pose.probabilitySource === 'shot_frequency';
    const values = pose.angles ?? [pose.theta ?? 0, pose.phi ?? 0];
    angles.textContent = values.length !== 2 || pose.model === 'franka_panda'
      ? values.map((angle, index) => `q${index + 1} ${(angle * 180 / Math.PI).toFixed(1)}°`).join(' · ')
      : `${yawPitch ? 'Yaw' : 'θ'} ${(values[0] * 180 / Math.PI).toFixed(1)}° · ${yawPitch ? 'Pitch' : 'φ'} ${(values[1] * 180 / Math.PI).toFixed(1)}°`;
    heading.textContent = pose.browsed ? 'Joint configurations' : sampled ? 'Most frequent pose' : 'Most likely pose';
    probability.textContent = pose.weighted ? `${(pose.probability * 100).toFixed(2)}% ${sampled ? 'sampled frequency' : 'probability'}` : 'Unweighted selection';
    ties.textContent = pose.weighted
      ? pose.tieCount > 1 ? `${pose.tieCount} poses tie for the maximum${sampled ? ' observed frequency' : ''}; showing the lowest basis index.` : sampled ? 'Highest observed frequency in these shots.' : 'Unique most likely pose.'
      : `${pose.tieCount} candidates; showing a representative, without a probability claim.`;
    if (pose.browsed) ties.textContent = `Browsing configuration ${pose.browseIndex + 1} of ${pose.browseCount} with probability >1%.`;
    modelReadout.textContent = pose.model === 'franka_panda'
      ? pose.previewOnly || pose.solverModel === 'planar_unit'
        ? `Franka joint-angle preview · ${values.length} active joints${values.length < 7 ? '; unused joints held fixed' : ''}.`
        : `Franka Panda · ${values.length} spatial joints.`
      : pose.model === 'spatial_chain' ? `${values.length} unit-length links in 3D; base yaw followed by pitch joints.`
        : pose.model === 'sector_yaw_pitch' ? '3D yaw/pitch arm with a fixed unit riser.'
          : pose.model === 'planar_chain' ? `${values.length} unit-length links; joint angles are relative to the preceding link.` : '';
    modelReadout.hidden = !modelReadout.textContent;
    if (pose.targetPosition && sector) {
      const radius = 1 + Math.cos(pose.phi);
      const endpoint = [radius * Math.cos(pose.theta), radius * Math.sin(pose.theta), 1 + Math.sin(pose.phi)];
      const residual = Math.hypot(...endpoint.map((value, index) => value - pose.targetPosition[index]));
      ties.textContent += ` FK error to requested target: ${residual.toPrecision(3)} link units.`;
    }
    image.alt = `MuJoCo ${sector ? 'yaw-pitch' : pose.model === 'franka_panda' ? 'Franka Panda' : `${values.length}-joint`} robot at ${label}. ${angles.textContent}.`;
  };
  const showFrame = async (pose, frame, signal, currentGeneration) => {
    const requestSerial = ++frameRequestSerial;
    const cameraAtRequest = cameraControls?.view;
    const query = new URLSearchParams({ sessionId: pose.sessionId, id: pose.id, frame });
    if (pose.candidateBasisIndex !== undefined) query.set('candidate', pose.candidateBasisIndex);
    const cameraQuery = new URLSearchParams(cameraAtRequest ?? {});
    if (cameraAtRequest) cameraQuery.set('format', 'jpeg');
    if (cameraAtRequest) for (const [name, value] of cameraQuery) query.set(name, value);
    const recording = pose.recordedFrames?.[frame];
    if (recording && !/^\.\/demos\/(quikr|grover)\/pose-\d+-\d+\.png$/.test(recording)) {
      throw new Error('Invalid demonstration frame path.');
    }
    const demoQuery = new URLSearchParams({ demo: pose.demo, step: pose.step,
      basisIndex: pose.candidateBasisIndex ?? pose.basisIndex, frame });
    if (cameraAtRequest) for (const [name, value] of cameraQuery) demoQuery.set(name, value);
    const url = pose.defaultPreview ? `/api/robot/default-frame${cameraAtRequest ? `?${cameraQuery}` : ''}`
      : recording && !cameraAtRequest ? recording : pose.demo
        ? `/api/robot/demo-frame?${demoQuery}` : `/api/robot/frame?${query}`;
    const response = await fetch(url, {
      cache: 'no-store', signal: AbortSignal.any([signal, AbortSignal.timeout(30000)]),
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(error.error || `MuJoCo frame failed (${response.status}).`);
    }
    const blob = await response.blob();
    if (currentGeneration !== generation || requestSerial < displayedRequestSerial || disposed) return;
    const nextUrl = URL.createObjectURL(blob);
    try {
      if (typeof Image === 'function') {
        const decoded = new Image();
        decoded.src = nextUrl;
        await decoded.decode();
      } else await image.decode();
    } catch (cause) {
      URL.revokeObjectURL(nextUrl);
      throw cause;
    }
    if (currentGeneration !== generation || requestSerial < displayedRequestSerial || disposed) {
      URL.revokeObjectURL(nextUrl);
      return;
    }
    displayedRequestSerial = requestSerial;
    if (imageUrl) URL.revokeObjectURL(imageUrl);
    imageUrl = nextUrl;
    image.src = nextUrl;
    image.hidden = false;
    placeholder.hidden = true;
    shownPose = pose;
    shownFrame = frame;
  };
  const scheduleCameraFrame = () => {
    if (portable || disposed || !toggle.checked || cameraTimer || cameraBusy
      || (!currentPose && !shownPose)) return;
    cameraTimer = setTimeout(async () => {
      cameraTimer = null;
      const pose = currentPose ?? shownPose;
      const frame = currentPose ? activeFrame : shownFrame;
      if (!pose || frame === null || disposed || !toggle.checked) return;
      const revision = cameraRevision;
      const currentGeneration = generation;
      const request = new AbortController();
      cameraBusy = true;
      cameraController = request;
      try {
        await showFrame(pose, frame, request.signal, currentGeneration);
      } catch (cause) {
        if (currentGeneration === generation && !request.signal.aborted && !disposed) {
          status.textContent = `Camera view unavailable: ${cause.message}`;
        }
      } finally {
        if (cameraController === request) cameraController = null;
        cameraBusy = false;
        if (revision !== cameraRevision) scheduleCameraFrame();
      }
    }, 0);
  };
  if (!portable) cameraControls = makeArmCameraControls({ viewport,
    shouldZoomWheel: event => event.ctrlKey || candidates.length <= 1,
    onChange: () => { cameraRevision += 1; scheduleCameraFrame(); },
  });
  const showDefault3D = async () => {
    if (disposed) return false;
    hold('Loading the 3D arm preview…');
    previewActive = true;
    sessionId = null;
    lastQueuedId = 0;
    toggle.checked = true;
    panel.hidden = false;
    document.querySelector('.experience').classList.toggle('robot-open', true);
    expanding.setExpanded(true);
    heading.textContent = '3D robot arm';
    angles.textContent = '3-joint yaw/pitch arm';
    probability.textContent = 'Preview only';
    ties.textContent = 'Start Simulation to display the measured joint configurations.';
    modelReadout.textContent = 'Base yaw and two pitch joints · unit-length links.';
    modelReadout.hidden = false;
    image.hidden = true;
    placeholder.hidden = false;
    placeholder.textContent = 'Loading the MuJoCo 3D arm…';
    shownPose = { defaultPreview: true };
    shownFrame = 15;
    const currentGeneration = generation;
    const preview = new AbortController();
    controller = preview;
    try {
      await showFrame({ defaultPreview: true }, 15, preview.signal, currentGeneration);
      if (currentGeneration !== generation || disposed) return false;
      status.textContent = '3D arm preview · ready for simulation';
      image.alt = 'MuJoCo 3D unit-link arm with a base yaw joint and two pitch joints. Preview pose, without a probability claim.';
      return true;
    } catch (cause) {
      if (currentGeneration === generation && !disposed) {
        status.textContent = `3D preview unavailable: ${cause.message}`;
        placeholder.textContent = 'Start the Python visualizer server with MuJoCo installed, then choose Retry MuJoCo.';
        retry.hidden = false;
      }
      return false;
    } finally {
      if (currentGeneration === generation) controller = null;
    }
  };
  const showTorusView = () => {
    hold('Waiting for a planar IK simulation.');
    expanding.setExpanded(false);
    image.hidden = true;
    placeholder.hidden = false;
    placeholder.textContent = 'Start a planar simulation to animate the most likely pose at each step.';
    heading.textContent = 'Most likely pose';
    angles.textContent = 'θ — · φ —';
    probability.textContent = 'Waiting for probabilities';
    ties.textContent = 'Two unit-length links. φ is relative to the first link.';
    modelReadout.hidden = true;
  };
  const play = async () => {
    if (running || !toggle.checked || disposed || !queue.length) return;
    running = true;
    const currentGeneration = generation;
    const animation = new AbortController();
    controller = animation;
    while (queue.length && currentGeneration === generation && toggle.checked && !disposed) {
      const pose = queue.shift();
      currentPose = pose;
      setBrowsePose(pose);
      retry.hidden = true;
      if (pose.empty) {
        shownPose = null;
        shownFrame = null;
        image.hidden = true;
        placeholder.hidden = false;
        placeholder.textContent = 'No measurable pose in this distribution.';
        status.textContent = stepLabel(pose);
        angles.textContent = '—';
        probability.textContent = 'No pose selected';
        ties.textContent = 'Empty, zero-weight, or incomplete probability data.';
        modelReadout.hidden = true;
        currentPose = null;
        continue;
      }
      try {
        describe(pose, true);
        const start = performance.now();
        const firstFrame = reducedMotion.matches ? frameCount - 1 : 0;
        shownPose = pose;
        shownFrame = firstFrame;
        for (let frame = firstFrame; frame < frameCount; frame += 1) {
          activeFrame = frame;
          await showFrame(pose, frame, animation.signal, currentGeneration);
          if (currentGeneration !== generation) return;
          if (frame < frameCount - 1) {
            await wait(start + (frame + 1) * durationMs / (frameCount - 1) - performance.now(), animation.signal);
          }
        }
        describe(pose, false);
        // Keep even unchanged poses visible as distinct Grover steps.
        await wait(reducedMotion.matches ? 200 : 120, animation.signal);
        currentPose = null;
        activeFrame = null;
      } catch (cause) {
        if (currentGeneration !== generation || disposed) return;
        queue.unshift(pose);
        currentPose = null;
        activeFrame = null;
        status.textContent = `MuJoCo unavailable: ${cause.message}`;
        retry.hidden = false;
        break;
      }
    }
    if (currentGeneration === generation) {
      running = false;
      controller = null;
    }
  };
  const update = (state) => {
    if (disposed) return;
    // Keep the current geometry while the next run's joint count is unknown.
    if (!state?.input) return;
    if (!state.robot || state.status !== 'ready') return;
    const numJoints = state.input.numJoints ?? 2;
    expanding.setExpanded(requiresArmView(state.input));
    if (previewActive) hold('Waiting for the first probability distribution…');
    if (state.sessionId !== sessionId) {
      hold('Waiting for the first probability distribution…');
      sessionId = state.sessionId;
      lastQueuedId = 0;
      image.hidden = true;
      placeholder.hidden = false;
      placeholder.textContent = 'The arm follows the most likely joint configuration at each step.';
      angles.textContent = 'θ — · φ —';
      probability.textContent = 'Waiting for probabilities';
      ties.textContent = numJoints > 2 ? `${numJoints} joints. Waiting for the first configuration distribution.`
        : 'Two unit-length links. φ is relative to the first link.';
      modelReadout.hidden = true;
      modelReadout.textContent = '';
      heading.textContent = state.input.probabilitySource === 'shot_frequency' ? 'Most frequent pose' : 'Most likely pose';
      if (state.input.robotModel === 'sector_yaw_pitch') {
        ties.textContent = 'Yaw around +Z; pitch raises the final link. Waiting for circuit stages.';
      }
    }
    frameCount = state.robot.frameCount;
    durationMs = state.robot.durationMs;
    const fresh = state.robot.poses.filter(pose => pose.id > lastQueuedId);
    if (fresh.length && browsing) {
      cancelFrames(); queue = []; browsing = false;
    }
    for (const pose of fresh) {
      if (pose.id > lastQueuedId) {
        const recording = /^\.\/demos\/(quikr|grover)\//.exec(pose.recordedFrames?.[0] ?? '');
        queue.push({ ...pose, numJoints, model: pose.model ?? state.input.robotModel,
          robotDimension: state.input.robotDimension, solverModel: state.input.solverModel,
          candidates: poseCandidates(state, pose), demo: recording?.[1] });
        lastQueuedId = pose.id;
      }
    }
    if (!retry.hidden) return;
    void play();
  };
  const browse = async target => {
    if (!displayedPose || target < 0 || target >= candidates.length || disposed) return false;
    const pose = candidatePose(displayedPose, candidates[target], target, candidates.length);
    cancelFrames(); queue = []; currentPose = null;
    browsing = true;
    shownPose = pose;
    shownFrame = frameCount - 1;
    candidateIndex = target;
    updateCandidateControls();
    retry.hidden = true;
    const currentGeneration = generation;
    const navigation = new AbortController();
    controller = navigation;
    describe(pose, false);
    image.hidden = true;
    placeholder.hidden = false;
    placeholder.textContent = 'Rendering joint configuration…';
    retryPose = pose;
    try {
      await showFrame(pose, frameCount - 1, navigation.signal, currentGeneration);
      if (currentGeneration === generation) retryPose = null;
    } catch (cause) {
      if (currentGeneration === generation && !disposed) {
        status.textContent = `MuJoCo unavailable: ${cause.message}`;
        placeholder.textContent = 'Could not render this configuration. Choose Retry MuJoCo to try again.';
        retry.hidden = false;
      }
    } finally {
      if (currentGeneration === generation) controller = null;
    }
    return true;
  };
  previous.addEventListener('click', () => void browse(candidateIndex - 1));
  next.addEventListener('click', () => void browse(candidateIndex + 1));
  viewport.addEventListener('wheel', event => {
    if (!candidates.length || !Number.isFinite(event.deltaY) || event.ctrlKey) return;
    wheelDistance += event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? 200 : 1);
    if (Math.abs(wheelDistance) < 35) return;
    const target = candidateIndex + Math.sign(wheelDistance);
    wheelDistance = 0;
    if (target >= 0 && target < candidates.length) {
      event.preventDefault();
      void browse(target);
    }
  }, { passive: false });
  viewport.addEventListener('keydown', event => {
    const target = event.key === 'Home' ? 0 : event.key === 'End' ? candidates.length - 1
      : ['ArrowRight', 'ArrowDown'].includes(event.key) ? candidateIndex + 1
        : ['ArrowLeft', 'ArrowUp'].includes(event.key) ? candidateIndex - 1 : null;
    if (target === null || target < 0 || target >= candidates.length) return;
    event.preventDefault(); event.stopPropagation?.();
    void browse(target);
  });
  const setVisible = () => {
    panel.hidden = !toggle.checked;
    document.querySelector('.experience').classList.toggle('robot-open', toggle.checked);
    if (!toggle.checked) {
      // Retain pending steps for when the panel is reopened.
      if (currentPose) queue.unshift(currentPose);
      currentPose = null;
      cancelFrames();
    } else if (previewActive && image.hidden) void showDefault3D();
    else if (browsing && displayedPose && candidateIndex >= 0) void browse(candidateIndex);
    else void play();
  };
  toggle.addEventListener('change', setVisible);
  document.getElementById('robot-arm-close').addEventListener('click', () => {
    toggle.checked = false;
    setVisible();
  });
  retry.addEventListener('click', () => { retry.hidden = true; if (previewActive) void showDefault3D(); else if (retryPose) void browse(candidateIndex); else void play(); });
  setVisible();
  updateCandidateControls();
  return {
    update, hold, showDefault3D, showTorusView,
    // Synchronous access for the video renderer. The capture module preloads
    // these same MuJoCo PNGs before exposing its seekable timeline.
    setRecordedFrame(state, frameIndex) {
      expanding.setExpanded(requiresArmView(state.input));
      const pose = state.robot.poses[0];
      const recording = pose?.recordedFrames?.[frameIndex];
      if (!recording || !/^\.\/demos\/(quikr|grover)\/pose-\d+-\d+\.png$/.test(recording)) {
        throw new Error('Invalid recorded arm frame.');
      }
      cancelFrames();
      queue = [];
      image.src = recording;
      image.hidden = false;
      placeholder.hidden = true;
      retry.hidden = true;
      const recordedMethod = /^\.\/demos\/(quikr|grover)\//.exec(pose.recordedFrames[0]);
      setBrowsePose({ ...pose, candidates: poseCandidates(state, pose), demo: recordedMethod?.[1] });
      shownPose = { ...pose, demo: recordedMethod?.[1] };
      shownFrame = frameIndex;
      describe(pose, frameIndex < state.robot.frameCount - 1);
    },
    dispose() {
      disposed = true;
      hold();
      expanding.dispose();
      panelMovement?.dispose();
      panelResize?.dispose();
      cameraControls?.dispose();
      if (imageUrl) URL.revokeObjectURL(imageUrl);
    },
  };
}
