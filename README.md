# merkle-city

Deterministic low-poly cities generated in Blender from the merkle root of a dataset.
The same input always produces the same city; similar datasets produce similar cities.

Status: early development. Each city has a style drawn from its root: today's
colourful city, a cyberpunk one (neon, holograms, smog and rain, megablocks and
favelas, an elevated railway), a metropolis of iconic glass towers among historic
walkups, a walled Roman town of domus, temples and insulae with an aqueduct, or a
medieval village of half-timbered cottages round its castle, among dense forests,
a farming town of barns, fields and pastures, a solarpunk city of green towers and
water plazas, a bright futuristic city of towers of impossible shapes, the ruins of an
ancient city overgrown by forest, sand and wide water, or an Asian town of curved roofs
and pagodas in a valley of steep mountains and karst pillars. Each city is a low-poly diorama of 1 to 9
blocks, laid out as a grid, a warped grid, winding organic lanes, a grid cut by
diagonal avenues into triangular blocks, or a radial plan with a round central
square and wedge-shaped blocks, with buildings turned to face their streets,
wedge and flatiron buildings on odd lots, small plazas on leftover triangles and
roundabouts with fountains, flower beds or statues:
rowhouses, walkups, apartments, offices and shops, each in its own colour
from a curated palette, with shop fronts and striped awnings, balconies, cornices
and rooftop tanks; a street network that mixes streets, lanes, boulevards,
pedestrian ways and linear gardens; parks; a winding river, a lake, a canal or a
seafront,
with bridges; at least one recognisable landmark (from a TV tower, triumphal arch or
domed cathedral in the centre to a windmill or radio mast in the countryside);
seasonal trees, street lights and traffic; lit windows at dusk and night.
Buildings come as bars, L and U plans with lower wings, corner towers with domes,
mansard and hip roofs, roof terraces, solar panels, greenhouses and vegetable
beds, two-tone facades and murals. Streets have traffic lights, bus stops,
café tables in front of shops, kiosks, planters, bicycles and hydrants; the water
has jetties, rowboats, sailboats, a ferry and ducks. Soft hills rise around the
flat city, the river runs between sloping banks, and the slab's cut shows the
layers under the hills. One city in four stands on uneven ground: it climbs a hillside up
to 70 m high, houses at its foot and towers at its top, or has a mountain over half a
block to four, sheer or ragged with crags, slopes, needles and peaks, with a hairpin road,
streets in tunnels, houses in the rock and towers on its summit. Bridges, cable cars and
funiculars, waterfalls, caves, mines and a sight in the city's style, from a glass skywalk to
a hanging temple, may stand on it; by the sea it ends in a cliff with a fishing hamlet and sea stacks. The render is a miniature: tilt-shift depth of field,
bloom after dusk, haze in foggy cities, low-poly clouds and birds, stars at
night, and one of four views chosen by the root. Bigger datasets make taller,
denser cities; the countryside can hold a railway with a station and a train,
striped fields, orchards and woods, and seafronts a container port; churches,
cinemas and theatres stand among the houses, and skyscrapers rise as bullets,
extended pyramids or stepped towers.

## Usage

```bash
uv run merkle-city build data/records.txt --out out/
```

The input is a text file (one leaf per line) or a directory (one leaf per file).
Up to 9 leaves give one block each; larger inputs are grouped into 9 blocks.
The output folder gets `plan.json`, `city.blend`, `city.png` (2048 × 1536 by
default, with the root printed at the bottom; `--no-overlay` removes it) and
`city.glb` (Draco-compressed; `--no-draco` for viewers without a Draco decoder;
`--holograms-in-glb` also puts a cyberpunk city's holograms in it).
`merkle-city plan` writes only the plan, without Blender; `merkle-city root`
prints the leaf hashes and the merkle root for independent verification.
When the output folder lies inside the input folder, it is left out of the
dataset, so building again gives the same city.

```bash
uv run merkle-city build --root 07d3cb061c955881b32915295272de60da323b95a216c48adb36558267513679 --out out/root
```

`--root` builds a city straight from a 64-digit merkle root, with no dataset
(`--blocks` 1–9, default 9); the same root always gives the same city.

```bash
uv run merkle-city prove data/photos trip/beach.jpg --out out/proof
```

`prove` checks that one file (or, for a text file, a line number) is in the
dataset: it writes `proof.json` with the merkle audit path and renders the city
with the block that holds it in colour and the rest faded.

The same input always gives the same plan and the same `city.glb` on the same
machine. The PNG is not bit-identical between runs (EEVEE sampling).

- Design decisions: [docs/project-brief.md](docs/project-brief.md)
- Merkle and randomness specification: [docs/merkle-spec.md](docs/merkle-spec.md)
- City plan format: [docs/plan-format.md](docs/plan-format.md)

## Docker

The image holds Blender 5.2.3 (checked against its SHA-256), the CLI and the web
builder. A container has no GPU, so cities render with Cycles on the CPU.

```bash
docker pull bissochan/merkle-city   # or build it: docker build -t merkle-city .
```

```bash
docker run --rm -p 7860:7860 -v merkle-city-data:/data bissochan/merkle-city
```

serves the site and its API on http://localhost:7860 (built cities are kept in the
`/data` volume), and

```bash
docker run --rm -v "$PWD:/work" -w /work bissochan/merkle-city merkle-city build data/records.txt --out out/
```

runs the CLI on the current folder.

## Website

`site/` is a static site (Vite, TypeScript): a gallery of one city and one mountain per
style with a 3D viewer (model-viewer, Draco decoder self-hosted), and a form that computes the merkle
root of text lines, files or a folder in the browser, exactly as the CLI does, then asks
a builder to make the city.

- **Builder**: `merkle-city-web` (the `web` extra: `uv sync --extra web`) serves the
  built site (`site/dist`) and an API: `POST /api/cities` with `text`, `files` or
  `root` (+ `blocks`), `GET /api/cities/{id}` for progress, and
  `GET /api/cities/{id}/city.png|city.glb|plan.json`. A city's id is its plan hash, so
  the same input is built once; one city is built at a time. Limits and paths are set
  in `.env` (see `.env.example`); `ALLOWED_ORIGINS` lets the GitHub Pages site call it.
- **Gallery**: `uv run python scripts/build_gallery.py` renders one city and one mountain
  per style into `site/public/cities/` (not tracked); an image built after it includes the gallery, and
  a site without one leaves the section out.
- **Development**: `cd site && npm ci && npm run dev` proxies `/api` to a local
  `merkle-city-web`; `npm test` checks the browser's merkle root against the
  specification's vectors.

### Deploying

- **Docker Hub**: the image is published as
  [`bissochan/merkle-city`](https://hub.docker.com/r/bissochan/merkle-city)
  (`docker pull bissochan/merkle-city`).
- **GitHub Pages** (the gallery and the form): with *Pages → Source* set to GitHub Actions
  and the repository variable `DOCKER_IMAGE` set to `bissochan/merkle-city`, the *Site*
  workflow renders the gallery with Blender (cached until the planner or the builder
  change), builds the site and deploys it. The form computes the merkle root in the
  browser and shows the Docker command that builds the city.
- **A hosted builder** (optional): the *Hugging Face Space* workflow pushes the repository
  to a Docker Space (secret `HF_TOKEN`, variable `HF_SPACE`, with
  `deploy/huggingface/README.md` as its README). Setting the repository variable
  `SPACE_URL` to it, and the Space variable `ALLOWED_ORIGINS` to the Pages origin, makes
  the Pages form build cities through it.

## Development

Requires [uv](https://docs.astral.sh/uv/) and Blender 5.2 LTS (configured in `.env`,
see `.env.example`).

```bash
uv sync --extra web
uv run pytest                  # includes real Blender builds when Blender is configured
uv run pytest -m "not blender" # core only
uv run ruff check .
```

## Continuous integration

`.github/workflows/ci.yml` runs on pushes to `main` and on pull requests:

- **Core** (Ubuntu 24.04 and Windows Server 2025): locked install, ruff, and the
  tests that need no Blender.
- **Blender** (both systems): Blender 5.2.3 is downloaded from
  download.blender.org, checked against its official SHA-256 and cached per
  release. The runners have no GPU, so the Blender tests render with Cycles on
  the CPU (`MERKLE_CITY_TEST_ENGINE=CYCLES`). Each system then builds the
  reference city in `tests/fixtures/ci_city.txt` and uploads its render.
- **Compare**: fails if the reference plan differs between the two systems, and
  reports in the job summary whether the glb is also identical (measured, not
  promised).

To reproduce the Blender job locally:

```bash
MERKLE_CITY_TEST_ENGINE=CYCLES uv run pytest -m blender
```

## License

MIT
