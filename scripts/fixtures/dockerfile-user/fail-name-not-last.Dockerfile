# argus-proof#229: the username has to be useradd's last operand.
FROM python:3.11-slim
RUN useradd --uid 1000 proof --shell /bin/sh
USER proof
