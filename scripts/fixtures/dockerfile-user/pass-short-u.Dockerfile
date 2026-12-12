# argus-proof#229: the short -u form creates the user.
FROM python:3.11-slim
RUN useradd -u 1000 proof
USER proof
