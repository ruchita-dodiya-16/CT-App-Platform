FROM node:20-alpine AS deps
WORKDIR /app
COPY mcp/package.json mcp/package-lock.json* ./
RUN npm install --no-audit --no-fund

FROM node:20-alpine AS builder
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY mcp/tsconfig.json ./
COPY mcp/src ./src
RUN npx tsc

FROM node:20-alpine AS runtime
RUN addgroup -S brain && adduser -S brain -G brain
WORKDIR /app
ENV NODE_ENV=production
COPY --from=deps /app/node_modules ./node_modules
COPY --from=builder /app/dist ./dist
COPY mcp/package.json ./
USER brain
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD node -e "process.exit(0)" || exit 1
CMD ["node", "dist/server.js"]
