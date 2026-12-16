import { makePanelMovable } from './panel-drag.js';
import { makePanelResizable } from './panel-resize.js';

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
  const panelResize = makePanelResizable({ panel, handle: document.getElementById('robot-arm-resize') });
  const panelMovement = makePanelMovable({ panel, handle: document.getElementById('robot-arm-handle') });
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

  const stepLabel = (pose) => pose.step === null
    ? `Distribution ${pose.id}`
    : pose.kind === 'sector' ? `Sector stage ${pose.step}/${pose.totalSteps} · ${pose.stageLabel}`
    : pose.step === 0 ? `Preparation · step 0/${pose.totalSteps}`
      : `Grover step ${pose.step}/${pose.totalSteps}`;

  const cancelFrames = () => {
    generation += 1;
    controller?.abort();
    controller = null;
    running = false;
  };
  const hold = (message = 'Arm held at the last displayed pose.') => {
    cancelFrames();
    queue = [];
    currentPose = null;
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
    const sampled = pose.probabilitySource === 'shot_frequency';
    angles.textContent = `${sector ? 'Yaw' : 'θ'} ${((pose.theta ?? 0) * 180 / Math.PI).toFixed(1)}° · ${sector ? 'Pitch' : 'φ'} ${((pose.phi ?? 0) * 180 / Math.PI).toFixed(1)}°`;
    heading.textContent = sampled ? 'Most frequent pose' : 'Most likely pose';
    probability.textContent = pose.weighted ? `${(pose.probability * 100).toFixed(2)}% ${sampled ? 'sampled frequency' : 'probability'}` : 'Unweighted selection';
    ties.textContent = pose.weighted
      ? pose.tieCount > 1 ? `${pose.tieCount} poses tie for the maximum${sampled ? ' observed frequency' : ''}; showing the lowest basis index.` : sampled ? 'Highest observed frequency in these shots.' : 'Unique most likely pose.'
      : `${pose.tieCount} candidates; showing a representative, without a probability claim.`;
    if (pose.targetPosition && sector) {
      const radius = 1 + Math.cos(pose.phi);
      const endpoint = [radius * Math.cos(pose.theta), radius * Math.sin(pose.theta), 1 + Math.sin(pose.phi)];
      const residual = Math.hypot(...endpoint.map((value, index) => value - pose.targetPosition[index]));
      ties.textContent += ` FK error to requested target: ${residual.toPrecision(3)} link units.`;
    }
    image.alt = `MuJoCo ${sector ? 'yaw-pitch' : 'planar two-link'} robot at ${label}. ${sector ? 'Yaw' : 'Theta'} ${(pose.theta * 180 / Math.PI).toFixed(1)} degrees, ${sector ? 'pitch' : 'relative phi'} ${(pose.phi * 180 / Math.PI).toFixed(1)} degrees.`;
  };
  const showFrame = async (pose, frame, signal, currentGeneration) => {
    const query = new URLSearchParams({ sessionId: pose.sessionId, id: pose.id, frame });
    const recording = pose.recordedFrames?.[frame];
    if (recording && !/^\.\/demos\/(quikr|grover)\/pose-\d+-\d+\.png$/.test(recording)) {
      throw new Error('Invalid demonstration frame path.');
    }
    const response = await fetch(recording || `/api/robot/frame?${query}`, {
      cache: 'no-store', signal: AbortSignal.any([signal, AbortSignal.timeout(30000)]),
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(error.error || `MuJoCo frame failed (${response.status}).`);
    }
    const blob = await response.blob();
    if (currentGeneration !== generation || disposed) return;
    const nextUrl = URL.createObjectURL(blob);
    image.src = nextUrl;
    try {
      await image.decode();
    } catch (cause) {
      URL.revokeObjectURL(nextUrl);
      throw cause;
    }
    if (currentGeneration !== generation || disposed) {
      URL.revokeObjectURL(nextUrl);
      return;
    }
    if (imageUrl) URL.revokeObjectURL(imageUrl);
    imageUrl = nextUrl;
    image.hidden = false;
    placeholder.hidden = true;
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
      retry.hidden = true;
      if (pose.empty) {
        image.hidden = true;
        placeholder.hidden = false;
        placeholder.textContent = 'No measurable pose in this distribution.';
        status.textContent = stepLabel(pose);
        angles.textContent = '—';
        probability.textContent = 'No pose selected';
        ties.textContent = 'Empty, zero-weight, or incomplete probability data.';
        currentPose = null;
        continue;
      }
      try {
        describe(pose, true);
        const start = (window.__hfThreeTime * 1000 || 0);
        const firstFrame = reducedMotion.matches ? frameCount - 1 : 0;
        for (let frame = firstFrame; frame < frameCount; frame += 1) {
          await showFrame(pose, frame, animation.signal, currentGeneration);
          if (currentGeneration !== generation) return;
          if (frame < frameCount - 1) {
            await wait(start + (frame + 1) * durationMs / (frameCount - 1) - (window.__hfThreeTime * 1000 || 0), animation.signal);
          }
        }
        describe(pose, false);
        // Keep even unchanged poses visible as distinct Grover steps.
        await wait(reducedMotion.matches ? 200 : 120, animation.signal);
        currentPose = null;
      } catch (cause) {
        if (currentGeneration !== generation || disposed) return;
        queue.unshift(pose);
        currentPose = null;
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
    if (disposed || !state?.input || !state.robot || state.status !== 'ready') return;
    if (state.sessionId !== sessionId) {
      hold('Waiting for the first probability distribution…');
      sessionId = state.sessionId;
      lastQueuedId = 0;
      image.hidden = true;
      placeholder.hidden = false;
      placeholder.textContent = 'The arm follows the most likely joint-angle pair at each step.';
      angles.textContent = 'θ — · φ —';
      probability.textContent = 'Waiting for probabilities';
      ties.textContent = 'Two unit-length links. φ is relative to the first link.';
      if (state.input.robotModel === 'sector_yaw_pitch') {
        ties.textContent = 'Yaw around +Z; pitch raises the final link. Waiting for circuit stages.';
      }
    }
    frameCount = state.robot.frameCount;
    durationMs = state.robot.durationMs;
    for (const pose of state.robot.poses) {
      if (pose.id > lastQueuedId) {
        queue.push(pose);
        lastQueuedId = pose.id;
      }
    }
    if (!retry.hidden) return;
    void play();
  };
  const setVisible = () => {
    panel.hidden = !toggle.checked;
    document.querySelector('.experience').classList.toggle('robot-open', toggle.checked);
    if (!toggle.checked) {
      // Retain pending steps for when the panel is reopened.
      if (currentPose) queue.unshift(currentPose);
      currentPose = null;
      cancelFrames();
    } else void play();
  };
  toggle.addEventListener('change', setVisible);
  document.getElementById('robot-arm-close').addEventListener('click', () => {
    toggle.checked = false;
    setVisible();
  });
  retry.addEventListener('click', () => { retry.hidden = true; void play(); });
  setVisible();
  return {
    update, hold,
    // Synchronous access for the video renderer. The capture module preloads
    // these same MuJoCo PNGs before exposing its seekable timeline.
    setRecordedFrame(state, frameIndex) {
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
      describe(pose, frameIndex < state.robot.frameCount - 1);
    },
    dispose() {
      disposed = true;
      hold();
      panelMovement.dispose();
      panelResize.dispose();
      if (imageUrl) URL.revokeObjectURL(imageUrl);
    },
  };
}
