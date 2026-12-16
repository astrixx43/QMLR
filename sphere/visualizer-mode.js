// A torus represents exactly the two angles of the planar arm. Spatial
// geometry always stays in the arm view, even when it has only two joints.
const SPATIAL_MODELS = new Set(['spatial_chain', 'sector_yaw_pitch', 'franka_panda']);

export function isSpatialInput(input) {
  return input?.robotDimension === 3 || SPATIAL_MODELS.has(input?.robotModel ?? input?.model);
}

export function requiresArmView(input) {
  return isSpatialInput(input) || (input?.numJoints ?? 2) !== 2;
}

export function initialVisualizerView(search = '') {
  const parameters = new URLSearchParams(search);
  // A captured run selects its real geometry; a URL override cannot project
  // the spatial QuIKR run onto a planar torus.
  if (parameters.has('demo')) return parameters.get('demo') === 'grover' ? 'torus' : 'arm';
  return parameters.get('view') === 'torus' ? 'torus' : 'arm';
}
