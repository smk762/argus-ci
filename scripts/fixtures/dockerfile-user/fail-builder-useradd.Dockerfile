# argus-proof#229 / argus-echo#155: useradd in a builder stage is not in the shipped image.
FROM python:3.11-slim AS build
RUN useradd --uid 1000 proof
USER proof
FROM python:3.11-slim
USER proof
