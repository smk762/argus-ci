# argus-iris: the uid does not have to be 1000, and --gid may be a group name.
FROM python:3.12-slim
RUN useradd --uid 8120 --gid argus --no-create-home --shell /usr/sbin/nologin iris
USER iris
