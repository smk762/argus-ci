# #108: a build arg with no default can be anything, root included.
FROM debian:bookworm-slim
ARG APP_UID
USER ${APP_UID}
