---
title: SSL Setup
tags: [ssl, tls, lets-encrypt, nginx, certbot, self-signed, domain, ip-mode, nip-io]
---

# SSL Setup

SSL termination is handled by the **proxy container** (nginx + certbot). No host-level nginx or certbot is required.

---

## Domain Mode (Let's Encrypt)

Set the `DOMAIN_*` variables in `.env`:

```bash
DOMAIN_API=api.yourdomain.com
DOMAIN_PLATFORM=app.yourdomain.com
DOMAIN_WEBSITE=yourdomain.com
DOMAIN_MCP=mcp.yourdomain.com

SSL_EMAIL=admin@yourdomain.com
```

When these are set:
1. The proxy starts nginx with self-signed certs.
2. Certbot completes an ACME HTTP-01 challenge (port 80 must be reachable).
3. Nginx reloads with the real certificates.
4. A background loop renews certificates every 12 hours.

Certificates are stored in `volumes/proxy/letsencrypt/`.

---

## IP Mode (Self-Signed + optional nip.io Let's Encrypt)

Leave `DOMAIN_*` variables empty. The proxy generates a self-signed certificate on first start.

### Self-signed certificate

The certificate covers:
- `IP:<PUBLIC_IP>` — raw IP access
- `DNS:<PUBLIC_IP>.nip.io` — nip.io DNS alias (when PUBLIC_IP is a public address)
- `DNS:localhost`, `IP:127.0.0.1` — local access

Stored in `volumes/proxy/certs/selfsigned.crt`.

```bash
# Inspect the generated cert
docker compose exec proxy openssl x509 \
    -in /etc/nginx/certs/selfsigned.crt -text -noout \
    | grep -E "Subject:|DNS:|IP Address:|Not After"
```

Browser warnings are expected with a self-signed cert — use `curl -k` for API testing, or import the cert into your OS/browser trust store once.

### nip.io subdomains with Let's Encrypt

[nip.io](https://nip.io) is a wildcard DNS service: any prefix that embeds an IP resolves to that IP. This gives every service its own real DNS name and a valid Let's Encrypt certificate — no `/etc/hosts` edits, no custom CA import.

When `PUBLIC_IP` is a real public address and **all** `DOMAIN_*` vars are empty, the proxy automatically populates one subdomain per service:

| Service | Env var | Auto nip.io subdomain |
|---|---|---|
| Marketing website | `DOMAIN_WEBSITE` | `www-<IP>.nip.io` |
| Platform app | `DOMAIN_PLATFORM` | `app-<IP>.nip.io` |
| Backend API | `DOMAIN_API` | `api-<IP>.nip.io` |
| MCP gateway | `DOMAIN_MCP` | `mcp-<IP>.nip.io` |
| Brain API *(optional)* | `DOMAIN_BRAIN` | `brain-<IP>.nip.io` |
| Internal docs *(optional)* | `DOMAIN_DOCS` | `docs-<IP>.nip.io` |

Only two variables are needed in `.env`:

```bash
# .env.local (VM / cloud server)
PUBLIC_IP=34.135.35.134
SSL_EMAIL=admin@yourco.com
```

Access via:

```
https://www-34.135.35.134.nip.io/     ← marketing website
https://app-34.135.35.134.nip.io/     ← platform app
https://api-34.135.35.134.nip.io/     ← backend API
https://mcp-34.135.35.134.nip.io/     ← MCP gateway
https://brain-34.135.35.134.nip.io/   ← brain API   (requires brain compose)
https://docs-34.135.35.134.nip.io/    ← internal docs (requires dev compose)
```

Raw IP access (`http://34.135.35.134/` or `https://34.135.35.134/`) is redirected to `www-<IP>.nip.io`.

Override any individual subdomain by setting its `DOMAIN_*` variable — the rest stay on nip.io auto-mode.

> **Optional services**: `DOMAIN_BRAIN` (`brain-api:8080`) and `DOMAIN_DOCS` (`mkdocs:80`) only serve traffic when the brain or dev compose profiles are active. Their LE certs are still issued on startup; accessing them while the upstream is down returns 502.

---

## Checking Certificate Status

```bash
# View proxy startup logs
docker compose logs proxy | grep -iE "cert|nip\.io|selfsigned|letsencrypt"

# Inspect self-signed cert
docker compose exec proxy openssl x509 \
    -in /etc/nginx/certs/selfsigned.crt -text -noout \
    | grep -E "Subject:|DNS:|IP Address:|Not After"

# Inspect a nip.io Let's Encrypt cert
docker compose exec proxy openssl x509 \
    -in /etc/letsencrypt/live/app-<PUBLIC_IP>.nip.io/fullchain.pem \
    -text -noout | grep -E "Subject:|DNS:|Not After"
```

---

## Manual Certificate Renewal

```bash
# Force-renew all Let's Encrypt certificates
docker compose exec proxy certbot renew \
    --webroot --webroot-path /var/www/certbot --force-renewal
docker compose exec proxy nginx -s reload
```

---

## Bringing Your Own Certificates

1. Place your certificate files in `volumes/proxy/certs/`:
   - `selfsigned.crt` — full certificate chain
   - `selfsigned.key` — private key
2. Restart the proxy:
   ```bash
   docker compose restart proxy
   ```

The proxy picks up whichever files are already in `volumes/proxy/certs/` — it only generates new ones when they are missing or expiring.

---

## See Also

- [Proxy README](../../deploy/proxy/README.md)
- [Deployment Guide](deployment.md)
- [Ports Reference](../platform/ports-reference.md)
