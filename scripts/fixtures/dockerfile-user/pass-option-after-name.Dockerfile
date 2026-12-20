# #132: useradd reads options on either side of the username, as getopt_long does.
FROM python:3.11-slim
RUN useradd --uid 1000 proof --shell /bin/sh
USER proof
