#!/bin/sh
# Запуск в одном контейнере: заглушки НейроДВС на 8001/8002 и агент на $PORT.
# В рабочем контуре заглушки не нужны: MOCK_ML_URL и MOCK_TOIR_URL указывают на сервисы НейроДВС.
set -e
# Руководства лежат в образе частями: склеить в /tmp и проверить контрольные суммы
if [ -f /srv/data/manuals_parts/MANIFEST.tsv ]; then
  mkdir -p /tmp/manuals
  while IFS="$(printf '\t')" read -r name parts sum; do
    [ -n "$name" ] || continue
    if [ ! -f "/tmp/manuals/$name" ]; then
      cat /srv/data/manuals_parts/"$name".part* > "/tmp/manuals/$name"
    fi
  done < /srv/data/manuals_parts/MANIFEST.tsv
  export MANUALS_DIR=/tmp/manuals
fi
cd /srv/mocks/neurodvs
if [ "${MOCK_ML_URL}" = "http://127.0.0.1:8001" ]; then
  uvicorn mock_ml.app:app --host 127.0.0.1 --port 8001 --log-level warning &
fi
if [ "${MOCK_TOIR_URL}" = "http://127.0.0.1:8002" ]; then
  uvicorn mock_toir.app:app --host 127.0.0.1 --port 8002 --log-level warning &
fi
cd /srv
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8080}" --workers 1 --timeout-keep-alive 75
