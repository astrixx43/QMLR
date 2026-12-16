// Deterministically render the SAME six-stage replay used by the portable player.
// HyperFrames dispatches hf-seek for every requested movie frame.
export async function setupDemoCapture({ playback, robotArm, render }) {
  try {
    if (!playback) throw new Error('The recorded demo player is unavailable.');
    await playback.ready;
    const states = playback.states;
    if (states.length !== 6) throw new Error('The movie requires all six recorded demo stages.');
    const urls = new Set(states.flatMap(state => state.robot.poses.flatMap(pose => pose.recordedFrames ?? [])));
    const images = await Promise.all([...urls].map(async url => {
      const image = new Image();
      image.src = url;
      await image.decode();
      return image;
    }));
    // Keep decoded images alive throughout capture, including nonsequential seeks.
    window.__torusCaptureImages = images;
    let selectedStage = -1;
    let selectedRobotFrame = -1;
    let state = null;
    const seek = seconds => {
      const time = Math.max(0, Math.min(30 - 1e-7, Number(seconds) || 0));
      const stageIndex = Math.min(5, Math.floor(time / 5));
      if (stageIndex !== selectedStage) {
        state = playback.seek(stageIndex);
        selectedStage = stageIndex;
        selectedRobotFrame = -1;
        render();
      }
      const elapsedMs = (time - stageIndex * 5) * 1000;
      const duration = Math.max(1, state.robot.durationMs);
      const frame = Math.min(state.robot.frameCount - 1,
        Math.floor(elapsedMs / duration * (state.robot.frameCount - 1)));
      if (frame !== selectedRobotFrame) {
        robotArm.setRecordedFrame(state, frame);
        selectedRobotFrame = frame;
      }
      document.getElementById('demo-play').textContent = 'Pause';
    };
    window.addEventListener('hf-seek', event => {
      seek(event.detail.time);
      // The preloaded image is already decoded; waitUntil also guarantees the
      // current img swap has reached its decoded state before a screenshot.
      const image = document.getElementById('robot-arm-image');
      event.detail.waitUntil?.(image.decode());
    });
    window.__torusCapture = { seek, duration: 30, stageSeconds: 5 };
    seek(0);
    window.__torusCaptureReady?.resolve();
  } catch (error) {
    window.__torusCaptureReady?.reject(error);
    throw error;
  }
}
