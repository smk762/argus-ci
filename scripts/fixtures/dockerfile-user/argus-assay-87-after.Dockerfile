# After argus-assay#87 (head 72c86c31db91b4139666c9c720516eb0033f480e): USER node
FROM node:22-alpine AS build
WORKDIR /app
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ .
# Baked in: the browser calls argus-mint at this URL. With ASSAY_MINT_PROXY set, use /mint and
# assay proxies argus-mint itself (one origin, one port).
ARG NEXT_PUBLIC_MINT_URL=http://localhost:8108
ARG ASSAY_MINT_PROXY=
ENV NEXT_PUBLIC_MINT_URL=$NEXT_PUBLIC_MINT_URL ASSAY_MINT_PROXY=$ASSAY_MINT_PROXY
RUN npm run build

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production
# The port next listens on; compose publishes the same number so the logs match the URL.
ENV PORT=3108
# Run as the image's unprivileged `node` user, not root. It owns /app so next can write .next/cache.
COPY --from=build --chown=node:node /app ./
USER node
EXPOSE 3108
CMD ["npm", "start"]
