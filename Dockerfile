FROM python:3.12-slim
WORKDIR /app
COPY server.py ./
COPY web ./web
COPY data/places.json data/kaynak.json ./data/
CMD ["python3", "server.py"]
