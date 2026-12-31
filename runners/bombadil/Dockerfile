FROM myoung34/github-runner:ubuntu-noble

LABEL org.opencontainers.image.source="https://github.com/smk762/argus-ci" \
      org.opencontainers.image.description="Ephemeral GitHub Actions runner with Chromium shared libraries for Bombadil UI tests"

ENV DEBIAN_FRONTEND=noninteractive \
    RUN_AS_ROOT=false

# Shared libraries for Chrome for Testing (downloaded by antithesishq/bombadil-action)
# plus curl and jq used by bombadil.yml. Do not install Ubuntu's `chromium` apt package:
# on Ubuntu 24.04 it is a Snap wrapper that does not work in containers.
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    fonts-liberation \
    jq \
    libasound2t64 \
    libatk-bridge2.0-0t64 \
    libatk1.0-0t64 \
    libatspi2.0-0t64 \
    libcairo2 \
    libcups2t64 \
    libdrm2 \
    libgbm1 \
    libnspr4 \
    libnss3 \
    libpango-1.0-0 \
    libvulkan1 \
    libxcomposite1 \
    libxdamage1 \
    libxfixes3 \
    libxkbcommon0 \
    libxrandr2 \
    xdg-utils \
    && rm -rf /var/lib/apt/lists/*

# Non-root `runner` user created by the base image (uid 1001, gid 121).
USER 1001:121
