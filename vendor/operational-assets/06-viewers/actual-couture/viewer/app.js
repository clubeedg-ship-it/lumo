const viewer = document.querySelector('#building');
const status = document.querySelector('#viewer-status');
const threeD = document.querySelector('#view-3d');
const top = document.querySelector('#view-top');
const rotate = document.querySelector('#rotate');
let manifest;
let fittedRadius;
window.__viewerReady = false;

function camera(mode = '3d') {
  viewer.autoRotate = false;
  rotate.setAttribute('aria-pressed', 'false');
  viewer.cameraTarget = 'auto auto auto';
  const radius = fittedRadius ? `${fittedRadius}m` : 'auto';
  viewer.cameraOrbit = mode === 'top' ? `0deg 0deg ${radius}` : `35deg 65deg ${radius}`;
  viewer.fieldOfView = '30deg';
  viewer.jumpCameraToGoal();
  threeD.setAttribute('aria-pressed', String(mode !== 'top'));
  top.setAttribute('aria-pressed', String(mode === 'top'));
}

threeD.addEventListener('click', () => camera());
top.addEventListener('click', () => camera('top'));
document.querySelector('#reset').addEventListener('click', () => camera());
rotate.addEventListener('click', () => {
  viewer.autoRotate = !viewer.autoRotate;
  rotate.setAttribute('aria-pressed', String(viewer.autoRotate));
});
viewer.addEventListener('load', () => {
  // Leave room for the overlaid controls without covering the building base.
  fittedRadius = viewer.getCameraOrbit().radius * 1.2;
  window.__viewerReady = true;
  status.textContent = '3D geometry loaded · exterior model only';
  document.querySelector('#loading').hidden = true;
  camera();
});
viewer.addEventListener('error', (event) => {
  window.__viewerReady = false;
  status.textContent = '3D could not load on this browser. The source records and model downloads remain available below.';
  status.classList.add('load-error');
  console.error('Model viewer error:', event.detail);
});

async function boot() {
  await customElements.whenDefined('model-viewer');
  const response = await fetch('model.json', {cache: 'no-store'});
  if (!response.ok) throw new Error(`Evidence manifest returned ${response.status}`);
  manifest = await response.json();
  viewer.poster = manifest.poster;
  viewer.src = manifest.model;
  document.querySelector('#download-glb').href = manifest.model;
  document.querySelector('#download-blend').href = manifest.blend;
  document.querySelector('#reference-pdf').href = manifest.reference_pdf;
  document.querySelector('#aerial').src = manifest.aerial;
  document.querySelector('#source-3dbag').href = manifest.sources.three_d_bag;
  document.querySelector('#source-bag-building').href = manifest.sources.bag_building;
  document.querySelector('#source-bag-address').href = manifest.sources.bag_address;
  document.querySelector('#survey-year').textContent = manifest.point_cloud_source_year;
  document.querySelector('#footprint-area').firstChild.textContent = `${manifest.footprint_area_display} m² `;
  document.querySelector('#evidence-date').textContent = `Viewer prepared ${manifest.prepared_at_utc.slice(0, 10)}. Raw retrieved source responses are preserved with this project.`;
}
boot().catch((error) => {
  status.textContent = `Viewer unavailable: ${error.message}`;
  status.classList.add('load-error');
  console.error(error);
});
