# argus-echo#157 / argus-proof#229: continuations join across CRLF, then USER is its own instruction.
FROM python:3.12-slim
RUN useradd \
  --uid 1000 echo
RUN a \
  && b
USER echo
