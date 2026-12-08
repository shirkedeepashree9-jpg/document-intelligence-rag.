FROM node:24.19.0-bookworm-slim@sha256:a9f5f7c91a432850b2a8a7797adf5eadb6c733ceed61167806cee7ea7fbc29df AS build

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/* \
    && install -d -o node -g node /app
WORKDIR /app
COPY --chown=node:node frontend/package.json frontend/package-lock.json ./
COPY --chown=node:node frontend/scripts ./scripts
USER node
RUN node scripts/setup.mjs
COPY --chown=node:node frontend/index.html frontend/tsconfig.json frontend/tailwind.config.cjs frontend/vite.config.mjs ./
COPY --chown=node:node frontend/src ./src
COPY --chown=node:node frontend/public ./public
RUN node scripts/build.mjs

FROM nginxinc/nginx-unprivileged:1.28.2-alpine@sha256:7377697a821c131a924a7105fafbe7414db4e9fcc77a6f08f776f33f141ec3f8
COPY --from=build /app/dist /usr/share/nginx/html
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
USER 101:101
EXPOSE 8080
STOPSIGNAL SIGQUIT
HEALTHCHECK --interval=15s --timeout=4s --retries=3 \
    CMD ["wget", "-q", "--spider", "http://127.0.0.1:8080/healthz"]
ENTRYPOINT ["nginx"]
CMD ["-g", "daemon off;"]
