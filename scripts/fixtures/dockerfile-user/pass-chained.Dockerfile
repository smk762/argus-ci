# argus-proof#229: && and ; split a RUN, so the useradd's own last operand is the username.
FROM python:3.11-slim
RUN groupadd --gid 1000 proof && useradd --uid 1000 --gid 1000 proof; mkdir -p /home/proof
USER proof
