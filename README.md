# merkle-city

Deterministic low-poly cities generated in Blender from the merkle root of a dataset.
The same input always produces the same city; similar datasets produce similar cities.

Status: early development. The pure-Python core (merkle tree, input leaves, random
streams) is in place; city planning and the Blender builder are next.

- Design decisions: [docs/project-brief.md](docs/project-brief.md)
- Merkle and randomness specification: [docs/merkle-spec.md](docs/merkle-spec.md)

## Development

Requires [uv](https://docs.astral.sh/uv/) and Blender 5.2 LTS (configured in `.env`,
see `.env.example`).

```bash
uv sync
uv run pytest
uv run ruff check .
```

## License

MIT
