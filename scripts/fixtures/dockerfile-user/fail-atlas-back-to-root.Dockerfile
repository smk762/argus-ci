# argus-atlas#127: the last USER wins, and a lowercase `user` is still USER.
FROM debian
user 1000:1000
RUN make
USER root
