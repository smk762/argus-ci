# argus-proof#229: --uid=1000 is the same option as --uid 1000.
FROM python:3.11-slim
RUN useradd --uid=1000 proof
USER proof
