# #108: a global ARG declared again in the stage, with a non-root default.
ARG APP_UID=1000
FROM debian:bookworm-slim
ARG APP_UID
USER "${APP_UID}:${APP_UID}"
