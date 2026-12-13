# argus-sightline: Alpine adduser, and the username is its last operand.
FROM node:22-alpine AS base
FROM base AS runner
RUN addgroup --system --gid 1001 nodejs && adduser --system --uid 1001 nextjs
USER nextjs
