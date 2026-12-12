# A named user created with uid 0 is root, whatever the name is.
FROM python:3.11-slim
RUN useradd --uid 0 proof
USER proof
