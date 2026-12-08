#ifndef COTUTORIAL_KERNEL_H
#define COTUTORIAL_KERNEL_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define COTUTORIAL_ABI_VERSION 1u

#define COTUTORIAL_OK 0
#define COTUTORIAL_ERR_INVALID_ARG 1
#define COTUTORIAL_ERR_BUF_TOO_SMALL 2
#define COTUTORIAL_ERR_INVALID_DAG 3
#define COTUTORIAL_ERR_PANIC 4

uint32_t cotutorial_kernel_abi_version(void);

int32_t cotutorial_hash_canonical_v1(
    const uint8_t *input,
    size_t input_len,
    uint8_t *out_hex64
);

int32_t cotutorial_redact_secrets_v1(
    const uint8_t *input,
    size_t input_len,
    uint8_t *out_buf,
    size_t out_cap,
    size_t *out_len
);

int32_t cotutorial_validate_dag_v1(
    const uint8_t *edges_tsv,
    size_t edges_len,
    uint8_t *out_buf,
    size_t out_cap,
    size_t *out_len
);

int32_t cotutorial_match_intent_v1(
    const uint8_t *query,
    size_t query_len,
    const uint8_t *catalog_lines,
    size_t catalog_len,
    int32_t *out_best_idx,
    uint32_t *out_score_milli
);

#ifdef __cplusplus
}
#endif

#endif
