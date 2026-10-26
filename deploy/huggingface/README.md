---
title: merkle-city
emoji: 🏙️
colorFrom: green
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
license: mit
short_description: Deterministic low-poly cities from a dataset's merkle root
---

# merkle-city

Give it lines of text, a folder of files or a merkle root: their hashes become a
low-poly city, built in Blender. The same data always gives the same city.

This Space runs the project's Docker image: the site, and an API that builds cities
with Blender on the CPU (a city takes a minute or two; one is built at a time).
