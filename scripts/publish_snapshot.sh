#!/usr/bin/env bash
set -euo pipefail
shopt -s nullglob

# Compila o snapshot mensal (ANVISA + CMED + RENAME + CNES + ANS + opcionais
# PFPB / Rol ANS / SIGTAP Grupo 07 OPM / CONITEC PCDTs), publica ou atualiza a
# GitHub Release (--latest=false) e poda snapshots antigos.
# Uso: ./scripts/publish_snapshot.sh

SNAPSHOT_TAG="${SNAPSHOT_TAG:-data-saude-$(date -u +%Y-%m)}"
KEEP_SNAPSHOTS="${KEEP_SNAPSHOTS:-3}"
ANVISA_URL="${ANVISA_URL:-}"
CMED_URL="${CMED_URL:-}"
CMED_XLS_URL="${CMED_XLS_URL:-}"
PFPB_URL="${PFPB_URL:-}"
CNES_HABILITACOES_FILE="${CNES_HABILITACOES_FILE:-}"
CNES_HABILITACOES_URL="${CNES_HABILITACOES_URL:-}"
AUTO_DISCOVER_CNES_HABILITACOES="${AUTO_DISCOVER_CNES_HABILITACOES:-true}"
MIN_CACON_UNACON="${MIN_CACON_UNACON:-200}"
MIN_CER="${MIN_CER:-200}"
ROL_ANS_FILE="${ROL_ANS_FILE:-}"
ROL_ANS_TUSS_FILE="${ROL_ANS_TUSS_FILE:-}"
INCLUDE_OPERADORAS_ANS="${INCLUDE_OPERADORAS_ANS:-true}"
SIGTAP_OPM_FILE="${SIGTAP_OPM_FILE:-}"
SIGTAP_OPM_URL="${SIGTAP_OPM_URL:-}"
AUTO_DISCOVER_SIGTAP="${AUTO_DISCOVER_SIGTAP:-true}"
CONITEC_PCDTS_FILE="${CONITEC_PCDTS_FILE:-}"
CONITEC_PCDTS_URL="${CONITEC_PCDTS_URL:-}"
AUTO_DISCOVER_CONITEC="${AUTO_DISCOVER_CONITEC:-true}"
MIN_ANVISA_ROWS="${MIN_ANVISA_ROWS:-50000}"
MIN_CMED_ROWS="${MIN_CMED_ROWS:-15000}"
MIN_CNES_ROWS="${MIN_CNES_ROWS:-65000}"
GITHUB_REPO="${GITHUB_REPO:-}"

OUT_DIR="$(mktemp -d -t saude-br-etl-XXXXXX)"
PREV_DIR=""
trap 'rm -rf -- "${OUT_DIR}" ${PREV_DIR:+"${PREV_DIR}"}' EXIT

BUILD_ARGS=(
  --output-dir "${OUT_DIR}"
  --snapshot-tag "${SNAPSHOT_TAG}"
  --min-anvisa-rows "${MIN_ANVISA_ROWS}"
  --min-cmed-rows "${MIN_CMED_ROWS}"
  --min-cnes-rows "${MIN_CNES_ROWS}"
)
if [ -n "${ANVISA_URL}" ]; then
  BUILD_ARGS+=(--anvisa-url "${ANVISA_URL}")
fi
if [ -n "${CMED_URL}" ]; then
  BUILD_ARGS+=(--cmed-url "${CMED_URL}")
fi
if [ -n "${CMED_XLS_URL}" ]; then
  BUILD_ARGS+=(--cmed-xls-url "${CMED_XLS_URL}")
fi
if [ -n "${PFPB_URL}" ]; then
  BUILD_ARGS+=(--pfpb-url "${PFPB_URL}")
fi
if [ -n "${CNES_HABILITACOES_FILE}" ]; then
  BUILD_ARGS+=(--cnes-habilitacoes "${CNES_HABILITACOES_FILE}")
elif [ -n "${CNES_HABILITACOES_URL}" ]; then
  BUILD_ARGS+=(--cnes-habilitacoes-url "${CNES_HABILITACOES_URL}")
elif [ "${AUTO_DISCOVER_CNES_HABILITACOES}" != "false" ]; then
  BUILD_ARGS+=(
    --auto-discover-cnes-habilitacoes
    --min-cnes-cacon-unacon "${MIN_CACON_UNACON}"
    --min-cnes-cer "${MIN_CER}"
  )
fi
if [ -n "${ROL_ANS_FILE}" ]; then
  BUILD_ARGS+=(--rol-ans "${ROL_ANS_FILE}")
fi
if [ -n "${ROL_ANS_TUSS_FILE}" ]; then
  BUILD_ARGS+=(--rol-ans-tuss "${ROL_ANS_TUSS_FILE}")
fi
if [ "${INCLUDE_OPERADORAS_ANS}" != "false" ]; then
  BUILD_ARGS+=(--include-operadoras-ans)
fi
if [ -n "${SIGTAP_OPM_FILE}" ]; then
  BUILD_ARGS+=(--sigtap-opm-file "${SIGTAP_OPM_FILE}")
elif [ -n "${SIGTAP_OPM_URL}" ]; then
  BUILD_ARGS+=(--sigtap-opm-url "${SIGTAP_OPM_URL}")
elif [ "${AUTO_DISCOVER_SIGTAP}" != "false" ]; then
  BUILD_ARGS+=(--auto-discover-sigtap)
fi
if [ -n "${CONITEC_PCDTS_FILE}" ]; then
  BUILD_ARGS+=(--conitec-pcdts-file "${CONITEC_PCDTS_FILE}")
elif [ -n "${CONITEC_PCDTS_URL}" ]; then
  BUILD_ARGS+=(--conitec-pcdts-url "${CONITEC_PCDTS_URL}")
elif [ "${AUTO_DISCOVER_CONITEC}" != "false" ]; then
  BUILD_ARGS+=(--auto-discover-conitec)
fi

echo "[publish_snapshot] Compilando snapshot ${SNAPSHOT_TAG} em ${OUT_DIR}..."
uv run --extra etl python -m etl.build_all "${BUILD_ARGS[@]}"

echo "[publish_snapshot] Verificando integridade do snapshot CNES..."
NEW_HAS_HAB="$(uv run python -c 'import json, sys
with open(sys.argv[1], encoding="utf-8") as fh:
    print("true" if json.load(fh).get("has_habilitacoes") is True else "false")' "${OUT_DIR}/cnes/cnes-manifest.json")"
VERIFY_ARGS=(
  --cnes-dir "${OUT_DIR}/cnes"
  --min-rows "${MIN_CNES_ROWS}"
)
if [ "${NEW_HAS_HAB}" = "true" ]; then
  VERIFY_ARGS+=(
    --require-habilitacoes
    --min-cacon-unacon "${MIN_CACON_UNACON}"
    --min-cer "${MIN_CER}"
  )
fi
uv run python scripts/verify_cnes_snapshot.py "${VERIFY_ARGS[@]}"

ASSETS=(
  "${OUT_DIR}/saude.sqlite.gz"
  "${OUT_DIR}/manifest.json"
  "${OUT_DIR}/meds/meds-manifest.json"
  "${OUT_DIR}"/meds/meds-*.json.gz
  "${OUT_DIR}/cnes/cnes-manifest.json"
  "${OUT_DIR}"/cnes/cnes-*.json.gz
)
if [ -f "${OUT_DIR}/pfpb/pfpb-manifest.json" ]; then
  ASSETS+=(
    "${OUT_DIR}/pfpb/pfpb-manifest.json"
    "${OUT_DIR}"/pfpb/pfpb-*.json.gz
  )
fi
if [ -f "${OUT_DIR}/ans/rol-ans-manifest.json" ] && [ -f "${OUT_DIR}/ans/rol-ans.json.gz" ]; then
  ASSETS+=(
    "${OUT_DIR}/ans/rol-ans-manifest.json"
    "${OUT_DIR}/ans/rol-ans.json.gz"
  )
fi
if [ -f "${OUT_DIR}/ans/operadoras-ans-manifest.json" ] && [ -f "${OUT_DIR}/ans/operadoras-ans.json.gz" ]; then
  ASSETS+=(
    "${OUT_DIR}/ans/operadoras-ans-manifest.json"
    "${OUT_DIR}/ans/operadoras-ans.json.gz"
  )
fi
if [ -f "${OUT_DIR}/sigtap/opm-sigtap-manifest.json" ] && [ -f "${OUT_DIR}/sigtap/opm-sigtap.json.gz" ]; then
  ASSETS+=(
    "${OUT_DIR}/sigtap/opm-sigtap-manifest.json"
    "${OUT_DIR}/sigtap/opm-sigtap.json.gz"
  )
fi
if [ -f "${OUT_DIR}/conitec/conitec-pcdts-manifest.json" ] && [ -f "${OUT_DIR}/conitec/conitec-pcdts.json.gz" ]; then
  ASSETS+=(
    "${OUT_DIR}/conitec/conitec-pcdts-manifest.json"
    "${OUT_DIR}/conitec/conitec-pcdts.json.gz"
  )
fi

GH_REPO_ARGS=()
if [ -n "${GITHUB_REPO}" ]; then
  export GH_REPO="${GITHUB_REPO}"
  GH_REPO_ARGS=(-R "${GITHUB_REPO}")
fi

run_with_retry() {
  local attempt=1
  local max_attempts=3
  local delay=5
  local rc=0
  while true; do
    if "$@"; then
      return 0
    else
      rc=$?
    fi
    if [ "${attempt}" -ge "${max_attempts}" ]; then
      echo "[publish_snapshot] ERRO: comando falhou (exit ${rc}) após ${max_attempts} tentativa(s): $1 ${2:-} ${3:-}" >&2
      return "${rc}"
    fi
    echo "[publish_snapshot] AVISO: tentativa ${attempt}/${max_attempts} falhou (exit ${rc}); aguardando ${delay}s..." >&2
    sleep "${delay}"
    attempt=$((attempt + 1))
    delay=$((delay * 2))
  done
}

echo "[publish_snapshot] Publicando release ${SNAPSHOT_TAG} (${#ASSETS[@]} assets)..."
release_exists=false
view_attempt=1
while true; do
  view_rc=0
  view_err="$(gh release view "${GH_REPO_ARGS[@]}" -- "${SNAPSHOT_TAG}" 2>&1 >/dev/null)" || view_rc=$?
  if [ "${view_rc}" -eq 0 ]; then
    release_exists=true
    break
  fi
  if grep -Eiq 'release not found|HTTP 404.*releases/tags/' <<<"${view_err}"; then
    release_exists=false
    break
  fi
  if [ "${view_attempt}" -ge 3 ]; then
    echo "[publish_snapshot] ERRO: falha ao consultar release ${SNAPSHOT_TAG} (exit ${view_rc}) após 3 tentativas (fail-closed): ${view_err}" >&2
    exit "${view_rc}"
  fi
  echo "[publish_snapshot] AVISO: falha transitória ao consultar release ${SNAPSHOT_TAG} (exit ${view_rc}, tentativa ${view_attempt}/3): ${view_err}" >&2
  sleep $((5 * view_attempt))
  view_attempt=$((view_attempt + 1))
done

if [ "${release_exists}" = "true" ]; then
  if [ "${AUTO_DISCOVER_CNES_HABILITACOES}" != "false" ] && [ "${NEW_HAS_HAB}" != "true" ]; then
    ASSETS_LIST="$(run_with_retry gh release view "${GH_REPO_ARGS[@]}" --json assets --jq '.assets[].name' -- "${SNAPSHOT_TAG}")" || {
      echo "[publish_snapshot] ERRO: falha ao listar assets da release existente ${SNAPSHOT_TAG}; abortando upload por segurança (fail-closed)." >&2
      exit 1
    }
    if grep -Fxq "cnes-manifest.json" <<<"${ASSETS_LIST}"; then
      PREV_DIR="$(mktemp -d -t saude-br-prev-XXXXXX)"
      run_with_retry gh release download "${GH_REPO_ARGS[@]}" --pattern "cnes-manifest.json" --dir "${PREV_DIR}" -- "${SNAPSHOT_TAG}" || {
        echo "[publish_snapshot] ERRO: falha ao baixar cnes-manifest.json da release existente ${SNAPSHOT_TAG}; abortando upload por segurança (fail-closed)." >&2
        exit 1
      }
      OLD_HAS_HAB="$(uv run python -c 'import json, sys
with open(sys.argv[1], encoding="utf-8") as fh:
    print("true" if json.load(fh).get("has_habilitacoes") is True else "false")' "${PREV_DIR}/cnes-manifest.json")" || {
        echo "[publish_snapshot] ERRO: falha ao ler cnes-manifest.json da release existente ${SNAPSHOT_TAG}; abortando upload por segurança (fail-closed)." >&2
        exit 1
      }
      if [ "${OLD_HAS_HAB}" = "true" ]; then
        echo "[publish_snapshot] ERRO: abortando upload em ${SNAPSHOT_TAG}: release existente tem has_habilitacoes=true e o novo build gerou has_habilitacoes=${NEW_HAS_HAB}." >&2
        exit 1
      fi
    else
      echo "[publish_snapshot] AVISO: release existente ${SNAPSHOT_TAG} não contém cnes-manifest.json; prosseguindo com upload." >&2
    fi
  fi
  run_with_retry gh release upload "${GH_REPO_ARGS[@]}" --clobber -- "${SNAPSHOT_TAG}" "${ASSETS[@]}"
else
  run_with_retry gh release create "${GH_REPO_ARGS[@]}" \
    --title "${SNAPSHOT_TAG} (ANVISA + CMED + RENAME + CNES + ANS + SIGTAP/CONITEC Offline Snapshot)" \
    --notes "Snapshot mensal compilado de ANVISA (incl. tabela anvisa_controlados no SQLite e flags 15-bit em meds-manifest.json), CMED, RENAME 2024, CNES/SUS (incl. CEO tipo 40, códigos numéricos 128/001 HEMOCENTRO e 174/002 CRIE/CIIE e habilitações CACON/UNACON, CER, Hemocentro e CRIE quando fornecidas), Operadoras ANS (CADOP/IDSS/IGR/NIP) e camadas opcionais PFPB, Rol ANS/TUSS/DUT, SIGTAP Grupo 07 OPM e CONITEC PCDTs (com auto-descoberta resiliente quando disponíveis). Verifique manifest.json (source_status e hashes SHA-256)." \
    --latest=false \
    -- "${SNAPSHOT_TAG}" "${ASSETS[@]}"
fi

echo "[publish_snapshot] Podando releases antigas (mantendo ${KEEP_SNAPSHOTS})..."
uv run python scripts/prune_data_releases.py \
  --prefix data-saude- \
  --keep "${KEEP_SNAPSHOTS}" \
  --protect-tag "${SNAPSHOT_TAG}"

echo "[publish_snapshot] Concluído: ${SNAPSHOT_TAG}"
