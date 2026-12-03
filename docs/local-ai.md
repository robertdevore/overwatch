# Opt-in local AI interpretation

Core monitoring, findings and reports use deterministic processing. To request interpretation, choose an installed Ollama model and a retained evidence window.

```sh
./overwatch ai-models
./overwatch ai-preview MODEL summarize synthetic 1780000000 1780000700 question.txt
./overwatch ai-run APPROVAL_SHA256 MODEL summarize synthetic 1780000000 1780000700 question.txt
```

Review `destination` and `payload_json` in the preview before supplying its `approval_sha256`. The digest binds the destination, chat timeout and exact JSON bytes. The run rebuilds the request and checks the digest before provider discovery or inference. Changes to the question or selected evidence require a new preview. The local audit stores the authorization digest. Raw prompts and generated answers stay out of the Overwatch database.

The task can be `explain`, `brief`, `summarize`, `draft`, `compare`, `question`, `diagnose` or `classify`. Choose one source and a half-open interval up to 31 days. The projection includes a bounded list of visible, integrity-checked measurements and finding references. A comparison includes a preceding window of equal duration. Subject, sensor and network identifiers, credentials, analyst notes, security metadata and raw evidence digests stay out of the generated context. The question file contributes its exact text up to 512 bytes. Remove sensitive information from the question before approval.

## Provider and resource controls

The local inference destination is the selected port on `127.0.0.1`. It defaults to 11434. Discovery filters the daemon's installed tags to locally stored GGUF models. Inference also checks the model details for completion support and rejects remote aliases. The operator must trust the local daemon. See [Ollama model discovery](https://docs.ollama.com/api/tags) and [chat request fields](https://docs.ollama.com/api/chat).

The optional trailing CLI arguments are `PORT SECONDS MAX_RECORDS CONTEXT_TOKENS OUTPUT_TOKENS`. The chat timeout defaults to 30 seconds and accepts 3–120 seconds. The record limit defaults to 12 per window and accepts 1–16. The context accepts 1,024–4,096 tokens and defaults to 4,096. The output accepts 64–512 tokens and defaults to 512. Both limits appear in the approved payload. A smaller context reserves room for output and the model's chat template. If the preview reports `local-ai-context-limit`, reduce `MAX_RECORDS` or shorten the question. [Ollama runtime parameters](https://docs.ollama.com/modelfile#valid-parameters-and-values)

Discovery and model checks have separate three-second deadlines. The transport uses fixed paths, skips environment proxies, declines redirects and requests immediate model unload after inference. Ctrl+C cancels the local HTTP request. The provider controls when its underlying computation stops.

## Reading the result

A successful response includes the model and installed digest, elapsed time, provider token counts when available, and the cited evidence records. An output may contain up to five statements. Each statement must reference at least one allowed observation or finding. The application checks the shape, bounds and references and rejects tool calls. A provider report of an exhausted or exceeded output budget returns `local-ai-output-budget-exhausted`. The result can also report insufficient evidence. References identify the retained records used in the request. Assess the statement against its cited records before treating it as fact. The provider receives no application mutation or tool capability. See [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs).

## External request review

Use the offline review to inspect the exact JSON prepared for the OpenAI Responses API and record approval for the reviewed payload.

```sh
./overwatch ai-external-preview synthetic-only gpt-4.1-mini summarize synthetic 1780000000 1780000700
./overwatch ai-external-approve APPROVAL_SHA256 synthetic-only gpt-4.1-mini summarize synthetic 1780000000 1780000700
```

The explicit `synthetic-only` policy accepts synthetic evidence. The `local-aggregates` policy accepts workstation measurements and requires at least three selected readings in each included group. Both policies use a named task and aggregates with request-scoped references. The original evidence references and exact time window are available in the local review. The destination, policy, selection, exact payload bytes and local references are bound to the approval digest. Approval recomputes that digest and records it in the workstation audit. Preview and approval both run locally with network and process execution permissions disabled. [OpenAI Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create)

External execution is disabled by default. On macOS or Linux, use a private regular file containing the OpenAI API key with mode 600 or 400. Pass the approved digest and the same selection used in the preview.

```sh
OVERWATCH_EXTERNAL_AI=1 ./overwatch ai-external-run APPROVAL_SHA256 /private/openai-key.txt synthetic-only gpt-4.1-mini summarize synthetic 1780000000 1780000700
```

Run recomputes the payload and consumes one pending approval before attempting the fixed HTTPS destination. A failed attempt also consumes that approval. Review and approve again to retry. The request uses a 30-second deadline, a 512-token output limit, and `store: false`. The key travels to the transport over standard input. The audit records approval and dispatch digests, and the CLI returns validated claims with their cited local evidence. [OpenAI API authentication](https://developers.openai.com/api/reference/overview/)
