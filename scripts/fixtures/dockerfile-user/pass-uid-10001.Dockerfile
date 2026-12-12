# argus-puppet / argus-herald / agent-composer: uid 10001 is still not root.
FROM python:3.11-slim
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin app
USER app
