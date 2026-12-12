# MERIDIAN Usage and Cost Report

Run evaluated: 500 scored requests (final full-dataset run producing output.csv).

Model provider: ollama
Model: qwen2.5:3b

| Metric | Value |
|---|---|
| Model provider | ollama |
| Model name | qwen2.5:3b |
| Vision model | qwen2.5vl:3b |
| Model calls | 4 |
| Cache hits (no call) | 609 |
| Input tokens | 3065 |
| Output tokens | 600 |
| Total tokens | 3665 |
| Average tokens per request | 7.3 |
| Estimated total API cost (USD) | 0.000000 |
| Estimated cost per request (USD) | 0.000000 |

Measurement source: traces/_run_summary.json model_usage counters written by code/main.py during the producing run.
Distinct model generations retained in the shipped content-hash cache (traces/model_cache.json): 539. Cache hits in the producing run reused earlier generations without new calls; token counters above cover only calls made by the producing invocation.
