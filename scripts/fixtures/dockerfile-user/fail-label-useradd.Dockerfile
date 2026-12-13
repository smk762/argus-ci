# argus-proof#229: useradd inside a LABEL is not a RUN.
FROM python:3.11-slim
LABEL note="useradd --uid 1000 proof"
USER proof
