# #108: the ARG default is what USER expands to.
FROM debian:bookworm-slim
ARG APP_UID=0
USER ${APP_UID}
