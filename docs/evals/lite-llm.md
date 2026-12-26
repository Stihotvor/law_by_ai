# Small local language models

CPU: Intel(R) Xeon(R) Processor @ 2.10GHz. 10 questions in each language. Quality is the share of answers
marked correct, in the language of the question and backed by the sources.

| Model | Peak RAM, MB | Tokens/s | Seconds per answer | pl | en | uk |
| --- | --- | --- | --- | --- | --- | --- |
| Qwen3.5-0.8B-Q4_K_M | 809 | 17.3 | 3.8 | 0.20 | 0.30 | 0.00 |
| Qwen3.5-2B-Q4_K_M | 1577 | 11.3 | 12.1 | 0.30 | 0.30 | 0.10 |
| Bielik-1.5B-v3.0-Instruct-Q4_K_M | 1215 | 9.5 | 18.9 | 0.40 | 0.10 | 0.00 |
| LFM3-1.7B-Q4_K_M | 1324 | 15.3 | 12.0 | 0.40 | 0.30 | 0.10 |

Chosen: `LFM3-1.7B-Q4_K_M`. The limit is 3000 MB.
No model reaches 0.80 in every language.

## How this run was made

- llama.cpp `llama-server` from `llama-cpp-python` 0.3.38, `-c 4096 -t 4 -np 1 --cache-ram 0
  --no-repack`. With weight repacking, the 2B model peaked at 2.9 GB instead of 1.6 GB, at the
  same speed.
- Files: `unsloth/Qwen3.5-0.8B-GGUF` and `unsloth/Qwen3.5-2B-GGUF` (`Q4_K_M`), and
  `second-state/Bielik-1.5B-v3.0-Instruct-GGUF` (`Q4_K_M`). All three are Apache 2.0.
  `LiquidAI/LFM3-1.7B-GGUF` (`Q4_K_M`) was added later the same day. It has the LFM Open License 1.0,
  which allows commercial use only below 10 million US dollars of yearly revenue. It does not list
  Ukrainian among its languages.
- Each model reads the same two chunks of the act that answers the question. The questions and the
  chunks are not filtered for how well the chunks answer, so some have no good answer in them.
- Claude marked the answers, one strict pass. Nobody checked the marks. A correct "the sources do
  not say" counts as correct. Two of the Polish points of LFM3 are such answers.
- Memory for both models: `docs/budget.md` leaves at least 2.02 GB when every service is at its
  limit. The 8-bit embedding model peaked at 0.93 GB, so only Qwen3.5 0.8B fits beside it then.
  Qwen3.5 2B and LFM3 (1.32 GB) do not.
