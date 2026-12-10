FROM public.ecr.aws/docker/library/node:22-bookworm-slim

ENV APT_OPTS="-o Acquire::Retries=5 -o Acquire::http::Timeout=30 -o Acquire::http::Pipeline-Depth=0"

RUN apt-get update && apt-get install -y --no-install-recommends $APT_OPTS \
    ca-certificates \
    ffmpeg \
    fonts-liberation \
    fonts-dejavu-core \
    fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/*

RUN apt-get update && apt-get install -y --no-install-recommends $APT_OPTS \
    chromium \
    && rm -rf /var/lib/apt/lists/*

ENV PUPPETEER_EXECUTABLE_PATH=/usr/bin/chromium \
    STORAGE_ROOT=/storage

WORKDIR /app

COPY video-engine/remotion/package.json ./remotion/package.json
WORKDIR /app/remotion
RUN npm install --no-audit --no-fund --fetch-retries=5 --fetch-retry-mintimeout=20000

COPY video-engine/remotion ./
COPY video-engine/ffmpeg /app/ffmpeg

RUN npm run build

CMD ["node", "render.mjs", "--test"]