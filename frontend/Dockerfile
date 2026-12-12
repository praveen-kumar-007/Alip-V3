# ALIP v3 web image: build the React app, serve it with nginx as a non-root user.
# Build context is the REPOSITORY ROOT (docker-compose.yml sets it), because the nginx files live in deploy/.
# NOT BUILT ON THE DEVELOPMENT MACHINE (no Docker runtime there): build it on the server first.
FROM node:22.12-alpine AS build
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY deploy/nginx.conf /etc/nginx/nginx.conf
COPY deploy/alip-locations.conf deploy/alip-proxy.conf deploy/alip-headers.conf /etc/nginx/
# local by default; docker-compose.prod.yml mounts deploy/server.prod.conf over this file
COPY deploy/server.local.conf /etc/nginx/alip-server.conf
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 8080 8443
