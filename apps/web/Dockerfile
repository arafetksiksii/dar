FROM node:24-alpine AS build
RUN corepack enable
WORKDIR /app
# Dependencies first, in their own layer: a code change then rebuilds without reinstalling.
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
# The /api rewrite to the Dar API is fixed at build time, so the API's address is a build argument.
ARG API_URL=http://localhost:8000
ENV API_URL=$API_URL NEXT_TELEMETRY_DISABLED=1
RUN pnpm build
# Better Auth's migration needs the full install: build with --target build, then run
#   node scripts/migrate-auth.mts

FROM node:24-alpine
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=5000 HOSTNAME=0.0.0.0
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
USER node
EXPOSE 5000
CMD ["node", "server.js"]
