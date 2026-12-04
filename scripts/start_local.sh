#!/usr/bin/env bash
# Start the local SQL + document Agent without resetting existing demo data.
set -euo pipefail
cd "$(dirname "$0")/.."

rag_enabled=1
background=0
for argument in "$@"; do
case "$argument" in
  --sql-only) rag_enabled=0 ;;
  --background) background=1 ;;
  *) echo '用法：bash scripts/start_local.sh [--sql-only] [--background]' >&2; exit 2 ;;
esac
done
if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
fi
if ! .venv/bin/python -c 'import fastapi,uvicorn,psycopg2,sqlglot,portalocker' 2>/dev/null; then
  .venv/bin/python -m pip install -r requirements-sql.txt
fi
if [[ "$rag_enabled" == 1 ]] && ! .venv/bin/python -c 'import pymupdf,fastembed,qdrant_client,rapidocr; from importlib.metadata import version; assert version("qdrant-client").startswith("1.12."); assert version("rapidocr") == "3.9.2"' 2>/dev/null; then
  .venv/bin/python -m pip install -r requirements-ocr.txt
fi
# The upload pipeline routes .dxf/.docx/.pptx/.xlsx through their native adapters
# (ingestion/cad_adapter.py, ingestion/office.py). Without these packages an upload fails
# with CAD_DEPENDENCY_MISSING / PARSE_ADAPTER_UNSUPPORTED — which reads like a product
# defect rather than a missing optional dependency. Install them when absent, just like
# the OCR set above.
if ! .venv/bin/python -c 'import ezdxf' 2>/dev/null; then
  .venv/bin/python -m pip install -r requirements-cad.txt
fi
if ! .venv/bin/python -c 'import docx,openpyxl,pptx' 2>/dev/null; then
  .venv/bin/python -m pip install -r requirements-office.txt
fi

docker compose -f deploy/compose.yaml up -d postgres
for _ in {1..30}; do
  if docker exec datamind-postgres pg_isready -U postgres -d datamind_meta -q >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
docker exec datamind-postgres pg_isready -U postgres -d datamind_meta -q
docker exec datamind-postgres psql -U postgres -d datamind_meta -q -v ON_ERROR_STOP=1 -c 'CREATE SCHEMA IF NOT EXISTS demo_industrial AUTHORIZATION datamind_app; GRANT USAGE ON SCHEMA demo_industrial TO readonly_user;'
# 存量库升级：deploy/init/*.sql 只在容器**首次**初始化时执行，已存在的 pg_meta_data 卷不会重跑。
# `runs` 由 postgres 拥有，而 db/migrate.py 以 datamind_app 执行、给它建索引会报
# must be owner of table runs，所以这条 postgres 属主的 DDL 只能在这里补。语句与
# deploy/init/02_metadata.sql 中的 runs_recent_idx **逐字一致**且幂等（新库上是 no-op）。
docker exec datamind-postgres psql -U postgres -d datamind_meta -q -v ON_ERROR_STOP=1 -c 'CREATE INDEX IF NOT EXISTS runs_recent_idx ON runs(started_at DESC, run_id DESC);'
.venv/bin/python db/migrate.py

if [[ "$(docker exec datamind-postgres psql -U postgres -d postgres -tAc "SELECT count(*) FROM pg_database WHERE datname='chinook'")" == "0" ]]; then
  docker cp db/chinook/Chinook_PostgreSql.sql datamind-postgres:/tmp/chinook.sql
  docker exec datamind-postgres psql -U postgres -q -f /tmp/chinook.sql
  docker exec datamind-postgres psql -U postgres -d chinook -q -c 'GRANT CONNECT ON DATABASE chinook TO readonly_user, datamind_app; GRANT USAGE ON SCHEMA public TO readonly_user, datamind_app; GRANT SELECT ON ALL TABLES IN SCHEMA public TO readonly_user, datamind_app;'
fi

if [[ "$(docker exec datamind-postgres psql -U postgres -d demo_retail -tAc 'SELECT count(*) FROM orders')" == "0" ]]; then
  .venv/bin/python db/seed_demo_retail.py
fi
if [[ "$(docker exec datamind-postgres psql -U postgres -d datamind_meta -tAc 'SELECT count(*) FROM schema_snapshots')" == "0" ]]; then
  .venv/bin/python db/build_catalog.py
fi
if [[ "$(docker exec datamind-postgres psql -U postgres -d datamind_meta -tAc 'SELECT count(*) FROM evaluation_cases')" == "0" ]]; then
  .venv/bin/python db/seed_eval_cases.py
fi

if [[ "$rag_enabled" == 1 ]]; then
  if [[ ! -f "$(.venv/bin/python -m datamind.cache_paths ocr_models)"/ch_PP-OCRv5_rec_server.onnx ]]; then
    echo '表头模型尚未安装：运行 .venv/bin/python scripts/setup_ocr_models.py；缺失表头将保留为解析缺口。'
  fi
  formula_python="${DATAMIND_FORMULA_PYTHON:-.venv-formula/bin/python}"
  if [[ ! -x "$formula_python" || ! -f "$(.venv/bin/python -m datamind.cache_paths formula_models)"/pp_formulanet_plus_m.onnx ]]; then
    echo '公式识别尚未安装：运行 .venv/bin/python scripts/setup_formula.py --python /path/to/python3.12；未识别图片将保留解析缺口。'
  fi
  docker compose -f deploy/compose.yaml up -d qdrant
  for _ in {1..30}; do
    if curl -fsS --noproxy '*' --max-time 2 http://127.0.0.1:6333/readyz >/dev/null 2>&1; then
      break
    fi
    sleep 1
  done
  curl -fsS --noproxy '*' --max-time 2 http://127.0.0.1:6333/readyz >/dev/null
  # Idempotent: unchanged documents are skipped; a missing vector collection is rebuilt.
  .venv/bin/python ingestion/ingest.py
  .venv/bin/python db/seed_industrial.py
  .venv/bin/python db/build_industrial_catalog.py
fi

launcher=(scripts/start_api_background.py)
if [[ "$background" == 0 ]]; then launcher+=(--foreground); fi
if [[ "$rag_enabled" == 0 ]]; then launcher+=(--no-upload-worker); fi
exec .venv/bin/python "${launcher[@]}"
