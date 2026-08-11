FROM nginx:1.27-alpine

RUN apk add --no-cache \
    certbot \
    openssl \
    curl \
    tini

RUN rm -f /etc/nginx/conf.d/default.conf

COPY nginx.conf /etc/nginx/nginx.conf
COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh

EXPOSE 80 443

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -sf http://localhost/nginx-health || exit 1

ENTRYPOINT ["tini", "--"]
CMD ["/docker-entrypoint.sh"]
