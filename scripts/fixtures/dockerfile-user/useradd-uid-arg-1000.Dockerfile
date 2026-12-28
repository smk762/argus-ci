# The uid comes from an ARG default, read as USER's value is (#148).
FROM python:3.12-slim
ARG APP_UID=1000
RUN useradd -u "$APP_UID" --shell /usr/sbin/nologin app
USER app
CMD ["python"]
