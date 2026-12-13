# Add-on-Image für proton-calendar-ha: Python + gnupg (PGP E2E) + Sync-Service.
FROM python:3.12-slim-bookworm

ARG APT_BUST="1"
RUN apt-get update \
 && apt-get upgrade -y \
 && apt-get install -y --no-install-recommends gnupg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY addon/proton-calendar/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY proton_calendar_sync /app/proton_calendar_sync
COPY addon/proton-calendar/server.py /app/server.py
COPY addon/proton-calendar/run.sh /run.sh
RUN chmod 0755 /run.sh

EXPOSE 8099
CMD ["/run.sh"]
