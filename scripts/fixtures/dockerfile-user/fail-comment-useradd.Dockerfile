# argus-proof#229: a commented-out useradd is not a RUN.
FROM python:3.11-slim
# RUN useradd --uid 1000 proof
USER proof
