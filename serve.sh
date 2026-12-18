#!/usr/bin/env bash
# Manual reproduction on an isolated host. No resident model management.
set -euo pipefail
export HF_HUB_OFFLINE=1 CUDA_VISIBLE_DEVICES=0,1,2 VLLM_USE_RUST_FRONTEND=0 VLLM_ENGINE_READY_TIMEOUT_S=1200
model=${SNAPSHOT:?Use a locally reviewed DeepSeek-V4.1-Flash-1017-NVFP4 snapshot}
test "$(basename "$model")" = 3ae9c0d3fbbea5370bd06e679d22044db15883f1
test -f "$model/config.json"
case "${1:-}" in
    N1|N2) args=(--no-enable-prefix-caching) ;;
    A1|A2) args=(--enable-prefix-caching) ;;
    dev) args=(--enable-prefix-caching --max-num-batched-tokens 8192
               --moe-backend flashinfer_trtllm --kv-cache-metrics --kv-cache-metrics-sample 1.0
               --kv-cache-memory-bytes 42949672960 --dp-sync-interval 1 --enable-per-request-metrics) ;;
    *) echo 'Select N1 A1 A2 N2 or dev' >&2; exit 2 ;;
esac
exec vllm serve "$model" --served-model-name deepseek-v4.1-flash \
 --host 127.0.0.1 --port 8010 --api-server-count 1 --tensor-parallel-size 1 \
 --data-parallel-size 3 --enable-expert-parallel --max-model-len 32768 \
 --gpu-memory-utilization 0.90 --enable-prompt-tokens-details --trust-remote-code \
 --enable-auto-tool-choice --tokenizer-mode deepseek_v41 --kv-cache-dtype fp8 --max-num-seqs 64 \
 --engram-config '{"cpu_offload":true}' \
 --attention-config '{"backend":"FLASHINFER_MLA_SPARSE_DSV41","indexer_kv_dtype":"mxfp4","indexer_sparse_logits":true}' \
 --tool-call-parser deepseek_v41 --reasoning-parser deepseek_v41 --async-scheduling "${args[@]}"
