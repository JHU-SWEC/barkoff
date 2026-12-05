# The API server (scoring, accounts, duels) as one long-running process.
# Duels and the queue live in memory, so run exactly one instance.
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 HOST=0.0.0.0 PORT=8000
WORKDIR /app

# FFmpeg decodes the players' webm/m4a recordings when an admin trains the likeness model.
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-likeness.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# Bake the YAMNet model, class map and dog reference set into the image so a cold start doesn't download them.
RUN python -c "import likeness; likeness.dog_class_indices(); likeness.reference_embeddings()"
# Bake the benchmark clips and their features too: training mixes them in (training.benchmark_data).
RUN python -m benchmark.download && python -c "import training; training.benchmark_data()"

EXPOSE 8000
CMD ["python", "server.py"]
