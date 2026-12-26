import '@fontsource-variable/geist';
import '@fontsource-variable/geist-mono';
import './styles.css';
import type { ModelViewerElement } from '@google/model-viewer';
import { code, loader, moon, sun } from './icons';
import { fileLeaves, hex, lineLeaves, merkleRoot, type NamedFile } from './merkle';

const BASE = import.meta.env.BASE_URL;
/** Where the builder API lives: '' on the server that serves this site, else its URL. */
const API = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '');
const REPO = import.meta.env.VITE_REPO_URL ?? '';
/** The Docker image on Docker Hub (`user/merkle-city`), for building cities locally. */
const IMAGE = import.meta.env.VITE_DOCKER_IMAGE ?? '';

/** model-viewer (with three.js) is large: load it when a city is first shown. */
let viewerReady: Promise<unknown> | null = null;
function loadViewer() {
  viewerReady ??= import('@google/model-viewer').then(({ ModelViewerElement }) => {
    ModelViewerElement.dracoDecoderLocation = `${BASE}draco/`;
  });
  return viewerReady;
}

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;

interface Summary {
  root: string;
  style: string;
  season: string;
  time_of_day: string;
  layout: string;
  water: string;
  terrain: string;
  sights: string[];
  view: string;
  landmarks: string[];
  blocks: number;
  leaves: number;
  source: string;
}

// ----- Theme (same localStorage key as the personal site) -----

const toggle = $('theme-toggle');
function paintToggle() {
  toggle.innerHTML = document.documentElement.classList.contains('dark') ? sun : moon;
}
toggle.addEventListener('click', () => {
  const dark = document.documentElement.classList.toggle('dark');
  try {
    localStorage.setItem('theme', dark ? 'dark' : 'light');
  } catch {
    /* private mode: the choice lasts this page only */
  }
  paintToggle();
});
paintToggle();

if (REPO) {
  const repo = $<HTMLAnchorElement>('repo-link');
  repo.href = REPO;
  repo.innerHTML = code;
  repo.hidden = false;
}

// ----- Viewer -----

function badges(city: Summary): string {
  const water = city.water === 'none' ? 'inland' : city.water;
  const items = [city.style, city.season, city.time_of_day.replace('_', ' '), water, city.layout];
  if (city.terrain !== 'flat') items.splice(1, 0, city.terrain);
  return items
    .map((item, k) => `<span class="badge${k === 0 ? ' brand' : ''}">${escape(item)}</span>`)
    .join('');
}

function escape(text: string): string {
  return text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}

/** The render's camera heading for each `view` trait, and its tilt (VIEW_YAW and CAMERA_TILT in
 *  blender/build.py): model-viewer measures both angles the same way. */
const VIEW_YAW: Record<string, number> = {
  southeast: 45,
  northeast: 135,
  northwest: 225,
  southwest: 315,
};
const CAMERA_TILT = 58;

async function showCity(
  city: Summary,
  files: { png: string; glb: string; plan: string },
  title: string,
) {
  $('viewer').hidden = false;
  $('viewer-title').textContent = title;
  await loadViewer();
  const model = $<ModelViewerElement>('model');
  // Open from the side of the picture, also after the visitor has turned the last city.
  model.cameraOrbit = `${VIEW_YAW[city.view] ?? 45}deg ${CAMERA_TILT}deg auto`;
  model.src = files.glb;
  model.jumpCameraToGoal();
  $<HTMLImageElement>('viewer-png').src = files.png;
  $('viewer-badges').innerHTML = badges(city);
  const landmarks = [...city.landmarks, ...city.sights].map((k) => k.replace(/_/g, ' ')).join(', ');
  $('viewer-root').textContent = `root ${city.root} · ${city.blocks} blocks · ${landmarks}`;
  $<HTMLAnchorElement>('download-png').href = files.png;
  $<HTMLAnchorElement>('download-glb').href = files.glb;
  $<HTMLAnchorElement>('download-plan').href = files.plan;
  $('viewer').scrollIntoView({ block: 'start' });
}

// ----- Gallery -----

interface GalleryCity extends Summary {
  folder: string;
  section: 'styles' | 'mountains';
}

async function loadGallery() {
  let cities: GalleryCity[] = [];
  try {
    const response = await fetch(`${BASE}cities/index.json`);
    if (response.ok) cities = await response.json();
  } catch {
    /* no gallery rendered */
  }
  // A copy of the site without a rendered gallery (a fresh Space) leaves the section out.
  if (!cities.length) {
    $('gallery').hidden = true;
    document.querySelector<HTMLElement>('a[href="#gallery"]')?.setAttribute('hidden', '');
    return;
  }
  $('mountains').hidden = !cities.some((city) => city.section === 'mountains');
  for (const city of cities) {
    const mountain = city.section === 'mountains';
    const name = mountain ? `${city.style} mountain` : city.style;
    const folder = `${BASE}cities/${city.folder}/`;
    const card = document.createElement('button');
    card.type = 'button';
    card.className = 'card city-card';
    card.innerHTML = `<img src="${folder}city.png" alt="A ${escape(city.style)} city${mountain ? ' around a mountain' : ''}" loading="lazy" />
      <div class="meta"><span class="name">${escape(name)}</span>
      <div class="badges">${badges(city)}</div>
      <span class="mono root">${city.root.slice(0, 16)}…</span></div>`;
    card.addEventListener('click', () =>
      void showCity(city, { png: `${folder}city.png`, glb: `${folder}city.glb`, plan: `${folder}plan.json` }, `A ${city.style} ${mountain ? 'mountain' : 'city'}`),
    );
    $(mountain ? 'mountains-grid' : 'gallery-grid').append(card);
  }
}

// ----- Build -----

type Tab = 'text' | 'files' | 'root';
let tab: Tab = 'text';
let files: NamedFile[] = [];
let uploads: { file: File; path: string }[] = [];
let builder = false;

for (const button of document.querySelectorAll<HTMLButtonElement>('.tab')) {
  button.addEventListener('click', () => {
    tab = button.dataset.tab as Tab;
    for (const other of document.querySelectorAll<HTMLButtonElement>('.tab')) {
      other.setAttribute('aria-selected', String(other === button));
    }
    for (const panel of document.querySelectorAll<HTMLElement>('.panel')) {
      panel.hidden = panel.dataset.panel !== tab;
    }
    void refresh();
  });
}

function pick(input: HTMLInputElement, folder: boolean) {
  input.addEventListener('change', () => {
    const picked = Array.from(input.files ?? []);
    // A folder's files are named from inside it, like `merkle-city build FOLDER`.
    uploads = picked.map((file) => ({
      file,
      path: folder ? file.webkitRelativePath.split('/').slice(1).join('/') : file.name,
    }));
    files = uploads.map(({ file, path }) => ({
      path,
      bytes: async () => new Uint8Array(await file.arrayBuffer()),
    }));
    const size = picked.reduce((n, f) => n + f.size, 0);
    $('file-summary').textContent = picked.length
      ? `${picked.length} files, ${(size / 1048576).toFixed(1)} MB`
      : 'No files picked.';
    void refresh();
  });
}
pick($<HTMLInputElement>('file-input'), false);
pick($<HTMLInputElement>('folder-input'), true);

const textInput = $<HTMLTextAreaElement>('text-input');
const rootInput = $<HTMLInputElement>('root-input');
const blocksInput = $<HTMLSelectElement>('blocks-input');
let timer = 0;
for (const input of [textInput, rootInput, blocksInput]) {
  input.addEventListener('input', () => {
    clearTimeout(timer);
    timer = window.setTimeout(refresh, 250);
  });
}

let computed = '';
async function refresh() {
  computed = '';
  let leaves = '';
  if (tab === 'root') {
    const root = rootInput.value.trim().toLowerCase();
    if (/^[0-9a-f]{64}$/.test(root)) {
      computed = root;
      leaves = `a city of ${blocksInput.value} blocks from the root alone`;
    }
  } else {
    const hashes = tab === 'text' ? await lineLeaves(textInput.value) : await fileLeaves(files);
    if (hashes.length) {
      computed = hex(await merkleRoot(hashes));
      leaves = `${hashes.length} leaves`;
    }
  }
  $('computed-root').textContent = computed || '—';
  $('computed-leaves').textContent = leaves;
  $<HTMLButtonElement>('build-button').disabled = !computed || !builder;
  $('offline-command').textContent = offlineCommand();
}

function offlineCommand(): string {
  const args =
    tab === 'root'
      ? `--root ${computed || '<root>'} --blocks ${blocksInput.value}`
      : tab === 'text'
        ? 'lines.txt'
        : 'my-folder/';
  const note = tab === 'text' ? '# with your lines saved in lines.txt\n' : '';
  const image = IMAGE || 'merkle-city';
  return `${note}docker run --rm -v "$PWD:/work" -w /work ${image} \\\n  merkle-city build ${args} --out out/`;
}

async function detectBuilder() {
  try {
    const response = await fetch(`${API}/api/health`, { signal: AbortSignal.timeout(6000) });
    builder = response.ok && (await response.json()).ok === true;
  } catch {
    builder = false;
  }
  $('offline').hidden = builder;
  if (!builder && IMAGE) {
    $<HTMLAnchorElement>('image-link').href = `https://hub.docker.com/r/${IMAGE}`;
    $('image-hint').hidden = false;
  }
  await refresh();
}

const status = $('build-status');
const buildButton = $<HTMLButtonElement>('build-button');

buildButton.addEventListener('click', async () => {
  const form = new FormData();
  if (tab === 'root') {
    form.append('root', computed);
    form.append('blocks', blocksInput.value);
  } else if (tab === 'text') {
    form.append('text', textInput.value);
  } else {
    for (const { file, path } of uploads) form.append('files', file, path);
  }
  buildButton.disabled = true;
  status.innerHTML = `<span class="spin" style="display:inline-flex;width:1rem">${loader}</span> sending…`;
  try {
    const response = await fetch(`${API}/api/cities`, { method: 'POST', body: form });
    const body = await response.json();
    if (!response.ok) throw new Error(body.detail ?? response.statusText);
    if (tab !== 'root' && body.merkle_root !== computed) {
      throw new Error('the server computed a different merkle root');
    }
    await follow(body.id);
  } catch (error) {
    status.textContent = `Could not build: ${(error as Error).message}`;
  } finally {
    buildButton.disabled = !computed || !builder;
  }
});

async function follow(id: string) {
  const started = Date.now();
  for (;;) {
    const response = await fetch(`${API}/api/cities/${id}`);
    const body = await response.json();
    if (!response.ok) throw new Error(body.detail ?? response.statusText);
    const seconds = Math.round((Date.now() - started) / 1000);
    if (body.status === 'done') {
      status.textContent = `Built in ${seconds} s.`;
      const files = `${API}/api/cities/${id}`;
      await showCity(body.city, { png: `${files}/city.png`, glb: `${files}/city.glb`, plan: `${files}/plan.json` }, 'Your city');
      return;
    }
    if (body.status === 'error') throw new Error(body.error);
    if (body.status === 'missing') throw new Error('the server lost the city; try again');
    const where = body.status === 'queued' ? `waiting, ${body.ahead} cities ahead` : 'Blender is building it';
    status.innerHTML = `<span class="spin" style="display:inline-flex;width:1rem">${loader}</span> ${where} · ${seconds} s`;
    await new Promise((resolve) => setTimeout(resolve, 3000));
  }
}

void loadGallery();
void detectBuilder();
