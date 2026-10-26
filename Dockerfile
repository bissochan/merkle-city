# merkle-city: the CLI, Blender and the web builder in one image.
#
#   docker build -t merkle-city .
#   docker run --rm -p 7860:7860 merkle-city                    # the site and its API
#   docker run --rm -v "$PWD:/work" -w /work merkle-city \
#       merkle-city build data/records.txt --out out/          # the CLI
#
# There is no GPU in a container: cities render with Cycles on the CPU.

# ----- The site (Vite) -----
FROM node:22-bookworm-slim AS site
WORKDIR /site
COPY site/package.json site/package-lock.json ./
RUN npm ci
COPY site/ ./
# Served by the Python server at the root, with its API on the same origin.
RUN npm run build

# ----- Blender, Python and the package -----
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

# The wrapper refuses any other major.minor; the release is pinned with its checksum,
# as in .github/workflows/ci.yml.
ARG BLENDER_VERSION=5.2
ARG BLENDER_RELEASE=5.2.3
ARG BLENDER_SHA256=78486c018b4443efe5e75ab54c290ed8c15abafd249b862c2c9ce2530a918eec

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates curl xz-utils \
        libx11-6 libxi6 libxxf86vm1 libxfixes3 libxrender1 libxkbcommon0 \
        libsm6 libice6 libgl1 libegl1 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL --retry 3 -o /tmp/blender.tar.xz \
        "https://download.blender.org/release/Blender${BLENDER_VERSION}/blender-${BLENDER_RELEASE}-linux-x64.tar.xz" \
    && echo "${BLENDER_SHA256}  /tmp/blender.tar.xz" | sha256sum --check --strict \
    && mkdir -p /opt/blender \
    && tar -xJf /tmp/blender.tar.xz -C /opt/blender --strip-components=1 \
    && rm /tmp/blender.tar.xz \
    && /opt/blender/blender --factory-startup --version | head -n 1

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
# Dependencies first, so editing the code does not reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --extra web --no-install-project
COPY README.md LICENSE ./
COPY src/ ./src/
RUN uv sync --locked --no-dev --extra web
COPY --from=site /site/dist ./site/dist

# Hugging Face Spaces run the container as user 1000.
RUN useradd --create-home --uid 1000 user && mkdir -p /data && chown user /data
USER user

ENV PATH="/app/.venv/bin:$PATH" \
    HOME=/home/user \
    BLENDER_PATH=/opt/blender/blender \
    BLENDER_VERSION=${BLENDER_VERSION} \
    RENDER_ENGINE=CYCLES \
    WEB_RESOLUTION=1024 \
    OUTPUT_DIR=/data/out \
    CACHE_DIR=/data/cities \
    SITE_DIR=/app/site/dist \
    PORT=7860
EXPOSE 7860
CMD ["merkle-city-web"]
