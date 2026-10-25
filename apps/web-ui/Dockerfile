FROM node:22-alpine AS builder
WORKDIR /repo
RUN corepack enable
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY packages/shared-types ./packages/shared-types
COPY apps/web-ui/package.json ./apps/web-ui/package.json
RUN pnpm install --filter @thesis/web-ui... --no-frozen-lockfile --config.dangerouslyAllowAllBuilds=true
COPY apps/web-ui ./apps/web-ui
RUN pnpm --filter @thesis/web-ui build

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production
COPY --from=builder /repo/apps/web-ui/.next/standalone ./
COPY --from=builder /repo/apps/web-ui/.next/static ./apps/web-ui/.next/static
COPY --from=builder /repo/apps/web-ui/public ./apps/web-ui/public
EXPOSE 3001
CMD ["node", "apps/web-ui/server.js"]
