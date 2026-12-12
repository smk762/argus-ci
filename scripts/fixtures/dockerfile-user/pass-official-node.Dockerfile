# argus-assay#87 / argus-cull#157: USER node on the official node image needs no useradd.
FROM node:22-alpine
USER node
