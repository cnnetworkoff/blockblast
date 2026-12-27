FROM python:3.13-slim
WORKDIR /srv
RUN pip install --no-cache-dir "waitress>=3.0.2,<4" \
    && mkdir /data && chown 10001:10001 /data
COPY server.py .
USER 10001:10001
ENV LEADERBOARD_DB=/data/leaderboard.sqlite3
VOLUME ["/data"]
EXPOSE 8080
CMD ["waitress-serve", "--call", "--listen=0.0.0.0:8080", "--max-request-body-size=1024", "server:app_factory"]
