FROM nginx:1.29-alpine
# nginx.conf is a template so the upload limit can be set from the environment.
COPY nginx.conf /etc/nginx/templates/nginx.conf.template
COPY proxy_params.conf /etc/nginx/proxy_params.conf
ENV NGINX_ENVSUBST_OUTPUT_DIR=/etc/nginx \
    NGINX_MAX_BODY_SIZE=30m
RUN rm -f /etc/nginx/conf.d/default.conf
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD wget -qO- http://127.0.0.1/nginx-health || exit 1
