# argus-atlas#127: case-insensitive FROM/USER, and a numeric uid needs no useradd.
FROM a AS b
USER root
from debian
  user 1000:1000
