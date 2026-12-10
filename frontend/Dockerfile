FROM node:24-bookworm-slim

RUN mkdir /app && chown node:node /app
WORKDIR /app
USER node

COPY --chown=node:node package.json package-lock.json ./
RUN npm ci

COPY --chown=node:node eslint.config.js index.html tsconfig.json vite.config.ts ./
COPY --chown=node:node src/ ./src/

ENV API_PROXY_TARGET=http://api:8000
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0", "--port", "5173", "--strictPort"]
