# syntax=docker/dockerfile:1
# Heredoc below requires BuildKit (default in Docker Desktop / compose v2).
FROM node:20-alpine AS builder
WORKDIR /app

COPY package*.json ./
RUN npm ci

COPY . .

ARG NEXT_PUBLIC_API_URL
ARG NEXT_PUBLIC_PLATFORM_URL
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL
ENV NEXT_PUBLIC_PLATFORM_URL=$NEXT_PUBLIC_PLATFORM_URL

RUN npm run build

# ── Production with Nginx ──
FROM nginx:1.27-alpine AS runner

# Copy static export
COPY --from=builder /app/out /usr/share/nginx/html

# Nginx config for SPA routing and performance (BuildKit heredoc — preserves $uri etc.)
RUN <<'EOT' cat > /etc/nginx/conf.d/default.conf
server {
    listen 3000;
    server_name _;
    root /usr/share/nginx/html;
    index index.html;
    absolute_redirect off;
    port_in_redirect off;

    # Gzip compression
    gzip on;
    gzip_vary on;
    gzip_min_length 1024;
    gzip_proxied any;
    gzip_types text/plain text/css text/xml text/javascript application/javascript application/x-javascript application/xml application/json image/svg+xml;
    gzip_comp_level 6;

    # Static asset caching (immutable for hashed files)
    location /_next/static/ {
        expires 1y;
        add_header Cache-Control "public, immutable";
    }

    # SVG and other assets
    location ~* \.(svg|ico|png|jpg|jpeg|gif|webp|woff|woff2|ttf|eot)$ {
        expires 30d;
        add_header Cache-Control "public, no-transform";
    }

    # CSS and JS
    location ~* \.(css|js)$ {
        expires 7d;
        add_header Cache-Control "public, no-transform";
    }

    error_page 404 /404.html;

    location = /404.html {
        internal;
    }

    location = /robots.txt {
        default_type text/plain;
        try_files /robots.txt =404;
    }

    location = /llms.txt {
        default_type text/plain;
        try_files /llms.txt =404;
    }

    location = /llms-full.txt {
        default_type text/plain;
        try_files /llms-full.txt =404;
    }

    location = /sitemap.xml {
        default_type application/xml;
        try_files /sitemap.xml =404;
    }

    location = /ai-sitemap.xml {
        default_type application/xml;
        try_files /ai-sitemap.xml =404;
    }

    location = /site-entities.json {
        default_type application/json;
        try_files /site-entities.json =404;
    }

    # Static exported Next.js routes - unknown paths should 404, not fall back
    # to the homepage, otherwise crawlers see false positives for missing URLs.
    location / {
        try_files $uri $uri/ $uri.html =404;
    }

    # Security headers
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-XSS-Protection "1; mode=block" always;
}
EOT

EXPOSE 3000

CMD ["nginx", "-g", "daemon off;"]
