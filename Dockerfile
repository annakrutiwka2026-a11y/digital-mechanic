# Сборка интерфейса
FROM node:22-alpine AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# Приложение: агент, заглушки НейроДВС, индекс руководств
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080 \
    MOCK_ML_URL=http://127.0.0.1:8001 MOCK_TOIR_URL=http://127.0.0.1:8002 \
    DB_PATH=/tmp/mechanic.sqlite3
RUN useradd -r -u 10001 app
WORKDIR /srv
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Руководства для показа страниц (поиск идёт по индексу). Части по 6 МБ — отдельные слои,
# склеиваются при запуске контейнера (deploy/start.sh).
COPY ["data/manuals_parts/yamz-536_re_2016.pdf.part00", "data/manuals_parts/"]
COPY ["data/manuals_parts/yamz-536_re_2016.pdf.part01", "data/manuals_parts/"]
COPY ["data/manuals_parts/yamz-536_rk_2013.pdf.part00", "data/manuals_parts/"]
COPY ["data/manuals_parts/yamz-536_rk_2013.pdf.part01", "data/manuals_parts/"]
COPY ["data/manuals_parts/yamz-536_rk_2013.pdf.part02", "data/manuals_parts/"]
COPY ["data/manuals_parts/yamz-536_rk_2013.pdf.part03", "data/manuals_parts/"]
COPY ["data/manuals_parts/yamz-536_rk_2013.pdf.part04", "data/manuals_parts/"]
COPY ["data/manuals_parts/yamz-536_rk_2013.pdf.part05", "data/manuals_parts/"]
COPY ["data/manuals_parts/zmz-40904-40905_rk_2025.pdf.part00", "data/manuals_parts/"]
COPY ["data/manuals_parts/zmz-40904-40905_rk_2025.pdf.part01", "data/manuals_parts/"]
COPY ["data/manuals_parts/zmz-5234_rk_2025.pdf.part00", "data/manuals_parts/"]
COPY ["data/manuals_parts/ЯМЗ_236_руководство по РЕМОНТУ.pdf.part00", "data/manuals_parts/"]
COPY ["data/manuals_parts/ЯМЗ_236_руководство по РЕМОНТУ.pdf.part01", "data/manuals_parts/"]
COPY ["data/manuals_parts/ЯМЗ_236_руководство по РЕМОНТУ.pdf.part02", "data/manuals_parts/"]
COPY ["data/manuals_parts/ЯМЗ_236_руководство по эксплуатации.pdf.part00", "data/manuals_parts/"]
COPY data/manuals_parts/MANIFEST.tsv data/manuals_parts/
COPY data/index/pages.jsonl.gz data/index/embeddings.npy data/index/embeddings_keys.json data/index/
COPY data/fleet/ data/fleet/
COPY mocks/ mocks/
COPY config/ config/
COPY deploy/start.sh deploy/start.sh
COPY app/ app/
COPY --from=ui /ui/dist frontend/dist
USER app
EXPOSE 8080
CMD ["sh", "deploy/start.sh"]
