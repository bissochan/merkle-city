# merkle-city

Deterministic low-poly cities generated in Blender from the merkle root of a dataset.
The same input always produces the same city; similar datasets produce similar cities.

Status: early development. The core plans neighbourhoods, streets, blocks, lots,
buildings (houses, apartments, shops, stepped towers, flat or gable roofs), water
(river or coast) and bridges (beam, arch, suspension), and the Blender builder
translates them 1:1. Windows, landmarks, trees, street lights and vehicles are not
planned yet.

## Usage

```bash
uv run merkle-city build data/records.txt --out out/
```

The input is a text file (one leaf per line) or a directory (one leaf per file).
The output folder gets `plan.json`, `city.blend`, `city.png` and `city.glb`.
`merkle-city plan` writes only the plan, without Blender; `merkle-city root`
prints the leaf hashes and the merkle root for independent verification.

The same input always gives the same plan and the same `city.glb` on the same
machine. The PNG is not bit-identical between runs (EEVEE sampling).

- Design decisions: [docs/project-brief.md](docs/project-brief.md)
- Merkle and randomness specification: [docs/merkle-spec.md](docs/merkle-spec.md)

## Development

Requires [uv](https://docs.astral.sh/uv/) and Blender 5.2 LTS (configured in `.env`,
see `.env.example`).

```bash
uv sync
uv run pytest                  # includes real Blender builds when Blender is configured
uv run pytest -m "not blender" # core only
uv run ruff check .
```

## License

MIT
