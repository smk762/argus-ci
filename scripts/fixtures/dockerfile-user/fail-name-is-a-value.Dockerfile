# argus-proof#229: the name has to be the operand, not the value of an option.
FROM python:3.11-slim
RUN useradd --uid 1000 --comment proof
USER proof
