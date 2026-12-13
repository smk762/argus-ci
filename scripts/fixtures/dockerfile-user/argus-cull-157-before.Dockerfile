# Before argus-cull#157, Dockerfile at 97c31e7a9fec5015f63acd82220f7be87b2e8d4b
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
EXPOSE 3000
CMD ["npm", "start"]
