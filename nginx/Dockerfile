FROM nginx:1.29-alpine
# openssl makes the self-signed HTTPS certificate on first start (no internet needed at runtime).
RUN apk add --no-cache openssl
# nginx.conf is a template so the upload limit can be set from the environment.
COPY nginx.conf /etc/nginx/templates/nginx.conf.template
COPY site.conf /etc/nginx/site.conf
COPY proxy_params.conf /etc/nginx/proxy_params.conf
COPY tls-cert.sh /docker-entrypoint.d/15-tls-cert.sh
RUN sed -i 's/\r$//' /docker-entrypoint.d/15-tls-cert.sh /etc/nginx/site.conf /etc/nginx/proxy_params.conf \
    && chmod +x /docker-entrypoint.d/15-tls-cert.sh
ENV NGINX_ENVSUBST_OUTPUT_DIR=/etc/nginx \
    NGINX_MAX_BODY_SIZE=30m \
    TLS_HOSTS=localhost
RUN rm -f /etc/nginx/conf.d/default.conf
EXPOSE 80 443
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD wget -qO- http://127.0.0.1/nginx-health || exit 1
