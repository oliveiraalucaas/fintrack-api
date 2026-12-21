#!/bin/bash
# Ignored Build Step da Vercel: exit 0 PULA o build; exit 1 CONTINUA.
# Só a produção é construída (main via Git ou `vercel deploy --prod`); previews são pulados,
# pois cada PR já é validada no CI.
echo "VERCEL_ENV=${VERCEL_ENV:-<vazio>} VERCEL_GIT_COMMIT_REF=${VERCEL_GIT_COMMIT_REF:-<vazio>}"

if [ "$VERCEL_ENV" = "production" ] || [ "$VERCEL_GIT_COMMIT_REF" = "main" ]; then
  echo "Produção: build continua."
  exit 1
fi

echo "Preview: build pulado."
exit 0
