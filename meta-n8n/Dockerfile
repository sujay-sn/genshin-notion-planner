FROM docker.n8n.io/n8nio/n8n:1.80.3

USER root
RUN mkdir -p /data/workflows /data/schema /data/meta \
    && chown -R node:node /data
USER node

COPY --chown=node:node workflows/weekly-meta.json /data/workflows/weekly-meta.json
COPY --chown=node:node schema/meta.schema.json /data/schema/meta.schema.json
COPY --chown=node:node workflows/guides-match.json /data/workflows/guides-match.json
COPY --chown=node:node schema/guides.schema.json /data/schema/guides.schema.json

EXPOSE 5678
