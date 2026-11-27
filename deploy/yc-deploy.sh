#!/bin/sh
# Выкладка стенда в Yandex Serverless Containers.
#   FOLDER=... REGISTRY=... SA=... deploy/yc-deploy.sh <тег образа>
# Ключей в контейнере нет: модель вызывается от сервисного аккаунта (роль ai.languageModels.user),
# токен берётся из сервиса метаданных (app/agent/auth.py).
set -e
FOLDER=${FOLDER:?идентификатор каталога Yandex Cloud}
REGISTRY=${REGISTRY:?идентификатор реестра Container Registry}
SA=${SA:?идентификатор сервисного аккаунта стенда}
TAG=${1:?тег образа}
yc serverless container revision deploy \
  --container-name digital-mechanic \
  --image "cr.yandex/${REGISTRY}/digital-mechanic:${TAG}" \
  --cores 1 --core-fraction 100 --memory 2GB \
  --concurrency 16 --zone-instances-limit 1 --execution-timeout 120s \
  --service-account-id "${SA}" \
  --environment "LLM_AUTH=metadata,LLM_FOLDER_ID=${FOLDER},LLM_MODEL=gpt://${FOLDER}/aliceai-llm-flash/latest,LLM_PRICE_IN_PER_1K_RUB=0.1,LLM_PRICE_OUT_PER_1K_RUB=0.2,PUBLIC_DEMO=1,DAILY_TOKEN_LIMIT=1000000,STATE_BUCKET=${STATE_BUCKET:-digital-mechanic-state}"
yc serverless container allow-unauthenticated-invoke --name digital-mechanic
# Таймер раз в минуту держит экземпляр тёплым (вызовы в бесплатном объёме)
yc serverless trigger get --name mechanic-tick >/dev/null 2>&1 || \
yc serverless trigger create timer --name mechanic-tick --cron-expression "* * * * ? *" \
  --invoke-container-name digital-mechanic --invoke-container-path /api/health \
  --invoke-container-service-account-id "${SA}"
yc serverless container get --name digital-mechanic --format json | python3 -c "import json,sys; print(json.load(sys.stdin)['url'])"
