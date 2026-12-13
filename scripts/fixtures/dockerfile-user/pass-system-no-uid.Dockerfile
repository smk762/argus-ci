# argus-retina: useradd --system with no uid flag still creates a non-root user.
FROM python:3.12-slim
RUN useradd --system --no-create-home retina
USER retina
