FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1

COPY requirements.txt .

RUN python -m pip install --no-cache-dir -r requirements.txt

RUN mkdir app
WORKDIR /app
COPY . /app

EXPOSE 8000

# No browser needed: the scraper calls the JSON endpoints Morningstar's own pages
# call, over plain HTTP. Set MORNINGSTAR_PROXY (docker-compose.yaml) for steady use.
CMD ["python", "run.py"]
