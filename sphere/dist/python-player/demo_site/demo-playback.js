// Replay captured simulator output through the same torus and arm views as a live run.
export function createDemoPlayback({ onFrame }) {
  const parameters = new URLSearchParams(window.location.search);
  const choice = parameters.get('demo');
  if (!choice) return null;
  const capture = parameters.get('capture') === '1';
  const container = document.createElement('section');
  container.className = 'demo-controls';
  container.setAttribute('aria-label', 'Recorded simulator demonstration');
  container.innerHTML = `
    <div class="demo-heading"><strong id="demo-title">Loading demonstration…</strong><span>Recorded simulator run</span></div>
    <p id="demo-description"></p>
    <div class="demo-buttons">
      <label>Method <select id="demo-method"><option value="both">Both demos</option><option value="quikr">QuIKR</option><option value="grover">Grover IK</option></select></label>
      <button id="demo-play" type="button">Pause</button>
      <button id="demo-next" type="button">Next →</button>
      <button id="demo-restart" type="button">Replay ↺</button>
      <output id="demo-step"></output>
      <a id="demo-live" href="./">Return to live mode</a>
    </div>`;
  document.querySelector('.experience').appendChild(container);
  document.querySelector('.experience').classList.add('demo-mode');
  const find = (id) => container.querySelector(`#${id}`);
  const method = find('demo-method');
  const play = find('demo-play');
  const next = find('demo-next');
  if (parameters.get('portable') === '1') {
    find('demo-live').hidden = true;
    document.querySelector('.experience').classList.add('portable-demo');
  }
  let playlist = [];
  let index = 0;
  let timer = null;
  let loadId = 0;
  let session = 0;
  let playing = true;
  let disposed = false;
  // The portable executable and recorded video use this same six-stage tour.
  const stageDurationMs = 5000;
  const pause = () => {
    clearTimeout(timer);
    timer = null;
    playing = false;
    play.textContent = 'Play';
  };
  const show = () => {
    const { recording, frameIndex } = playlist[index];
    const state = structuredClone(recording.frames[frameIndex]);
    state.sessionId = `recording-${recording.id}-${session}`;
    // One selected stage at a time; the real arm transition is retained in its frames.
    state.robot.poses = state.robot.poses.filter(pose => pose.step === state.progress.step);
    for (const pose of state.robot.poses) pose.sessionId = state.sessionId;
    onFrame(state);
    find('demo-title').textContent = recording.title;
    find('demo-description').textContent = recording.description;
    find('demo-step').textContent = method.value === 'both'
      ? `Tour ${index + 1} of ${playlist.length} · Stage ${frameIndex + 1} of ${recording.frames.length}`
      : `Stage ${frameIndex + 1} of ${recording.frames.length}`;
    container.setAttribute('data-demo', recording.id);
    container.setAttribute('data-stage', String(frameIndex));
    container.setAttribute('data-tour-index', String(index));
    next.disabled = index === playlist.length - 1;
    return state;
  };
  const schedule = () => {
    clearTimeout(timer);
    if (!playing || !playlist.length) return;
    timer = setTimeout(() => {
      if (index === playlist.length - 1) { pause(); return; }
      index += 1; show(); schedule();
    }, stageDurationMs);
  };
  const load = async () => {
    const current = ++loadId;
    pause();
    play.disabled = next.disabled = true;
    find('demo-restart').disabled = true;
    try {
      const names = method.value === 'both' ? ['quikr', 'grover'] : [method.value];
      const recordings = await Promise.all(names.map(async name => {
        const response = await fetch(`./demos/${name}.json`, { cache: 'no-store' });
        if (!response.ok) throw new Error('The demonstration recording is unavailable.');
        return response.json();
      }));
      if (current !== loadId || disposed) return;
      playlist = recordings.flatMap(recording => recording.frames.map((_, frameIndex) => ({ recording, frameIndex })));
      session += 1;
      index = 0;
      play.disabled = false;
      find('demo-restart').disabled = false;
      playing = !capture;
      play.textContent = playing ? 'Pause' : 'Play';
      show();
      schedule();
    } catch (cause) {
      if (current === loadId && !disposed) find('demo-description').textContent = cause.message;
    }
  };
  method.value = ['grover', 'both'].includes(choice) ? choice : 'quikr';
  method.addEventListener('change', () => void load());
  play.addEventListener('click', () => {
    if (playing) pause();
    else {
      if (!playlist.length) return;
      if (index === playlist.length - 1) { index = 0; session += 1; show(); }
      playing = true;
      play.textContent = 'Pause';
      schedule();
    }
  });
  next.addEventListener('click', () => {
    pause();
    if (index < playlist.length - 1) { index += 1; show(); }
  });
  find('demo-restart').addEventListener('click', () => {
    if (!playlist.length) return;
    pause(); index = 0; session += 1;
    show(); playing = true; play.textContent = 'Pause'; schedule();
  });
  const ready = load();
  return {
    ready,
    get states() { return playlist.map(({ recording, frameIndex }) => structuredClone(recording.frames[frameIndex])); },
    seek(stageIndex) {
      if (!Number.isInteger(stageIndex) || stageIndex < 0 || stageIndex >= playlist.length) throw new RangeError('Invalid demo stage.');
      pause();
      index = stageIndex;
      return show();
    },
    dispose() { disposed = true; loadId += 1; pause(); container.remove(); },
  };
}
