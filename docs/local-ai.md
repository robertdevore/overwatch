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

The only destination is the selected port on `127.0.0.1`. It defaults to 11434. Discovery filters the daemon's installed tags to locally stored GGUF models. Inference also checks the model details for completion support and rejects remote aliases. The operator must trust the local daemon. External provider execution remains unavailable. See [Ollama model discovery](https://docs.ollama.com/api/tags) and [chat request fields](https://docs.ollama.com/api/chat).

The optional trailing CLI arguments are `PORT SECONDS MAX_RECORDS`. The chat timeout defaults to 30 seconds and accepts 3–120 seconds. The record limit defaults to 12 per window and accepts 1–16. The request bounds the model context to 4,096 tokens and the output to 512 generated tokens, with no keep-alive request. Discovery and model checks have separate three-second deadlines. The transport uses fixed paths, skips environment proxies and declines redirects. Ctrl+C cancels the local HTTP request. The provider controls when its underlying computation stops.

## Reading the result

A successful response includes the model and installed digest, elapsed time, provider token counts when available, and the cited evidence records. An output may contain up to five statements. Each statement must reference at least one allowed observation or finding. The application checks the shape, bounds and references and rejects tool calls. The result can also report insufficient evidence. References identify the retained records used in the request. Assess the statement against its cited records before treating it as fact. The provider receives no application mutation or tool capability. See [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs).
