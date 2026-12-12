# argus-atlas#127: a builder stage's USER does not cross FROM. `from` is case-insensitive.
FROM python AS build
USER 1000
RUN make
from debian
COPY --from=build /app /app
