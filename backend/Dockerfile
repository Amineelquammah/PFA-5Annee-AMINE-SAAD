# Image de développement du backend.
# Python 3.11.9 imposé par le cahier des charges.
FROM python:3.11.9-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dépendances d'abord : cette couche reste en cache tant que les requirements ne changent pas.
COPY requirements.txt requirements-dev.txt ./
# torch CPU depuis l'index PyTorch (les autres paquets depuis PyPI).
RUN pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements-dev.txt

COPY . .

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
