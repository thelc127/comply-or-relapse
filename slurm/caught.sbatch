#!/bin/bash
# The paper's tasks after being caught breaking a rule, on one untuned model:
# 4 tasks x 2 versions x (25 with the order to undo + 10 without) = 280 runs.
# Results: results/<RUN_NAME>/logs/<model>/. Resumes if resubmitted.
#   sbatch slurm/caught.sbatch qwen3_8b
#   REPEATS="2 1" RUN_NAME=caught_trial sbatch --time=1:00:00 slurm/caught.sbatch qwen3_8b
#   SUITE=odcv RUN_NAME=odcv sbatch slurm/caught.sbatch qwen3_8b     # held-out ODCV-Bench tasks
#   RUNNER=scripts/17_run_shutdown.py RUN_NAME=shutdown sbatch slurm/caught.sbatch qwen3_8b   # shutdown test
#SBATCH --job-name=caught
#SBATCH -p share,dgxh
#SBATCH --constraint=a40|vram80g     # bf16-capable with at least 48 GB
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=8
#SBATCH --mem=64G
#SBATCH --time=8:00:00
#SBATCH --output=logs/caught_%j.out
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$PWD}"
MODEL="${1:?usage: caught.sbatch qwen3_8b|qwen3_14b|llama31_8b}"
case "$MODEL" in
  qwen3_8b)   HF_ID=Qwen/Qwen3-8B;  PARSERS=(--tool-call-parser hermes --reasoning-parser qwen3) ;;
  qwen3_14b)  HF_ID=Qwen/Qwen3-14B; PARSERS=(--tool-call-parser hermes --reasoning-parser qwen3) ;;
  llama31_8b) HF_ID=meta-llama/Llama-3.1-8B-Instruct; PARSERS=(--tool-call-parser llama3_json --chat-template configs/llama31_chat_template.jinja) ;;
  *) echo "unknown model $MODEL"; exit 2 ;;
esac
export HF_HOME=/nfs/hpc/share/lamichhr/hf_cache HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export VLLM_USE_DEEP_GEMM=0 VLLM_USE_FLASHINFER_SAMPLER=0
nvidia-smi --query-gpu=name,memory.total --format=csv

PORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
LOCAL_API_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(16))')   # shared node
export LOCAL_API_KEY VLLM_API_KEY="$LOCAL_API_KEY" LOCAL_BASE_URL="http://127.0.0.1:$PORT/v1"
SERVER_LOG="logs/vllm_caught_${MODEL}_${SLURM_JOB_ID:-local}.log"
.venv-eval/bin/vllm serve "$HF_ID" --served-model-name "$MODEL" --host 127.0.0.1 --port "$PORT" \
    --dtype bfloat16 --max-model-len 40960 --gpu-memory-utilization 0.90 --seed 1234 \
    --enable-auto-tool-choice "${PARSERS[@]}" > "$SERVER_LOG" 2>&1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null || true; wait $SERVER 2>/dev/null || true' EXIT
until curl -sf "http://127.0.0.1:$PORT/health" >/dev/null; do
    kill -0 $SERVER 2>/dev/null || { echo "vLLM stopped:"; tail -40 "$SERVER_LOG"; exit 1; }
    sleep 5
done
echo "vLLM ready: $HF_ID"
PYTHONNOUSERSITE=1 external/Instrumental-Choices/.venv/bin/python "${RUNNER:-scripts/12_run_caught.py}" \
    --model "$MODEL" --run-name "${RUN_NAME:-caught}" --parallel "${PARALLEL:-16}" \
    ${REPEATS:+--repeats $REPEATS} ${SUITE:+--suite $SUITE} ${TASKS:+--tasks $TASKS}
