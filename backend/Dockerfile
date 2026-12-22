FROM python:3.14-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r /app/requirements.txt

COPY backend/app /app/app
COPY backend/alembic /app/alembic
COPY backend/alembic.ini /app/alembic.ini
COPY contracts/events/quality-event.v1.schema.json /app/contracts/events/quality-event.v1.schema.json
COPY backend/entrypoint.sh /app/entrypoint.sh
RUN tr -d '\r' < /app/entrypoint.sh > /app/entrypoint.sh.tmp && mv /app/entrypoint.sh.tmp /app/entrypoint.sh && chmod +x /app/entrypoint.sh

ENV PULSE_EVENT_SCHEMA_PATH=/app/contracts/events/quality-event.v1.schema.json

RUN groupadd --gid 1000 pulse \
	&& useradd --uid 1000 --gid 1000 --home-dir /home/pulse --create-home pulse \
	&& chown -R pulse:pulse /app /home/pulse

ARG PULSE_VERSION=dev
ENV PULSE_VERSION=$PULSE_VERSION

USER pulse

EXPOSE 8000

ENTRYPOINT ["/app/entrypoint.sh"]
