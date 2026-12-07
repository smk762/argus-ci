# After argus-cull#157: USER node on the final stage
FROM node:22-alpine AS build
WORKDIR /app
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ .
ARG NEXT_PUBLIC_CURATOR_URL=http://localhost:8101
ENV NEXT_PUBLIC_CURATOR_URL=$NEXT_PUBLIC_CURATOR_URL
RUN npm run build

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production
COPY --from=build /app ./
# The image's own node user: the app files stay root-owned and read-only to it. It writes only
# the labels bind mount (/labels), which must be writable by uid 1000 (see README).
USER node
EXPOSE 3000
CMD ["npm", "start"]
