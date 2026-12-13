# argus-forge: the final stage FROMs a stage that already created the user.
FROM python:3.11-slim AS runtime-base
RUN useradd --uid 1000 --shell /usr/sbin/nologin forge
USER forge
FROM runtime-base AS runtime
CMD ["forge"]
