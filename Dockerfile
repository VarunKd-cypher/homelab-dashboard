FROM python:3.12-alpine
WORKDIR /app
COPY app.py .
COPY static ./static
COPY config.example.json .
EXPOSE 20211
HEALTHCHECK CMD wget -qO- http://127.0.0.1:20211/healthz || exit 1
CMD ["python3", "app.py"]
