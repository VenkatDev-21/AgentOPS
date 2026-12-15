# ---------------------------------------------------------------------------
# AgentOps Intelligence - frontend image
# Multi-stage: Vite builds the SPA, nginx serves it and proxies /api.
# ---------------------------------------------------------------------------
FROM node:22-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY . .

# Same-origin by design: nginx proxies /api to the backend container.
ARG VITE_API_BASE_URL=/api/v1
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}

# The demo-account panel is compiled out of production builds. Pass
# --build-arg VITE_DEMO_ACCOUNTS=true only for a deliberate demo image; never
# for an image other people can reach.
ARG VITE_DEMO_ACCOUNTS=
ENV VITE_DEMO_ACCOUNTS=${VITE_DEMO_ACCOUNTS}

RUN npm run build

FROM nginx:1.27-alpine AS runtime

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1/ || exit 1
