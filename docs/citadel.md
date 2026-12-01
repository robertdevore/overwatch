# Citadel exchange specification

Overwatch exports `overwatch.citadel-exchange/v1` as a UTF-8 JSON file on explicit request. A recipient can authenticate and validate the file locally. Neither operation requires a Citadel installation or an active network connection.

## Local handoff

Use a different random key for each approved recipient. Create and transfer it using an authorized local channel. Keep the key and bundles in private files.

```sh
umask 077
openssl rand -hex 32 > citadel-share.key
./overwatch citadel-export findings synthetic 1780000000 1780000700 linked citadel-share.key > findings.json
./overwatch citadel-verify citadel-share.key findings.json
```

Both operations require an owner-only regular key file. Verification opens no Overwatch database and returns a verified payload for a receiver to use. The receiver is responsible for user approval, recipient permissions, and deduplication before any downstream ingestion. The legacy summary contract remains available for compatibility.

## Selection and redaction

The syntax is `citadel-export KIND SOURCE SINCE UNTIL PROFILE KEY_FILE [SELECTOR]`. A request covers one source and a half-open epoch-second interval, up to 31 days. The source is `local`, `synthetic`, `sensor` or `router`. Verification preserves the declared source. Report and evidence selections require retained data in scope.

| Kind | Selector | Records |
|---|---|---|
| `summary` | None | Good retained sample count, minimum, maximum and mean per allowed series |
| `findings` | None | Module, detector method, severity, confidence, disposition at cutoff and time |
| `reports` | Report type from `brief-types` | Allowed series from current, preceding and archived windows, with a count of findings in the rendered report |
| `evidence` | Finding ID | Digest-verified primary measurement and up to 32 retained baseline inputs in the same series. Baseline inputs may predate the selection interval. Missing inputs are counted as omitted. |
| `events` | None | Event time, class and module when known. Analyst content and operational details are omitted. |
| `assets` | One registered asset ID | Category and registration time of a single local asset present at cutoff |
| `health` | None | Total and good sample counts and the last observation per module. This historical coverage assessment carries no reachability conclusion. |

`coarse` rounds record timestamps down to their UTC minute and clears references. `linked` retains record timestamps and creates stable references under the selected share key. A shared key links records across multiple exports. Use separate keys when that linkage is undesirable. Exact request bounds and generation time remain present in both profiles.

References are computed from internal observation digests or the selected asset ID. Bundles contain no raw observation digests, labels, notes, scope names, sensor identities, platform UUIDs, endpoints, or credentials. Bundles can still reveal operating times, measurements and configuration context. Review the output before sharing.

## Envelope and receiver validation

The outer object has six keys. `schema` is `overwatch.citadel-exchange/v1`, `digest_algorithm` is `sha256`, and `mac_algorithm` is `hmac-sha256`. `payload_json` is the exact UTF-8 JSON string containing the payload. `digest` is lowercase SHA-256 hex of those bytes. `mac` is lowercase HMAC-SHA-256 hex of `overwatch-citadel/v1/envelope/` followed by the digest. Use the 64 lowercase ASCII characters of the randomly generated key as the HMAC key after trimming the file's surrounding newline. Feed those characters directly to HMAC.

The payload contains `producer` (`overwatch`), `version` (`0.1.0`), `key_id`, `generated_at`, `kind`, `source`, `profile`, `since`, `until`, `report_kind`, `report_findings`, `omitted`, `truncated` and `records`. The key ID is HMAC over `overwatch-citadel/v1/key-id`. Reference inputs use `overwatch-citadel/v1/reference/observation/` or `overwatch-citadel/v1/reference/asset/`, followed by the internal observation digest or asset ID. A record with no reference uses an empty string.

Use the checked-in exports or emit compact JSON with alphabetically sorted keys, no duplicate keys and unchanged payload bytes. The CLI enforces round-trip serialization, exact keys, enumerations and value bounds. It rejects unsupported schemas, unrecognized fields and inconsistent timestamps or series. It authenticates before interpreting payload records. Files are limited to 128 KiB and packets to 64 records. `truncated` indicates a bounded findings or events page. `omitted` counts excluded series or unavailable baseline evidence. The checked-in [contract implementation](../src/citadel.kujo) specifies the exact row fields and permitted measurement signatures.

Record keys are exact for each kind.

| Kind | Record keys |
|---|---|
| `summary` | `module`, `metric`, `unit`, `samples`, `low`, `high`, `mean` |
| `reports` | Summary keys plus `window`, one of `measurements`, `previous_measurements` and `archived_measurements` |
| `findings` | `module`, `at`, `severity`, `confidence`, `method`, `state`, `ref` |
| `evidence` | `module`, `metric`, `unit`, `value`, `at`, `quality`, `role`, `ref`. The first record is `primary` and subsequent records are `baseline`. |
| `events` | `module`, `at`, `event`, `ref`. An operational event can have an empty module. |
| `assets` | `category`, `at`, `ref` |
| `health` | `module`, `samples`, `good`, `last_observed`. A module with zero observations has a null timestamp. |

Measurement counts are integers from zero to 1,000,000. Aggregate rows require a positive count and an ordered minimum, mean and maximum. Measurement values are finite numbers between −200 and 1,000,000,000. The supported module/metric/unit signatures are listed in the implementation and include associated Wi-Fi signal, noise and link rate, aggregate Bluetooth callbacks, network interface counts and latency, router gateway latency and loss, and synthetic RF power.

A valid MAC shows that a holder of the shared key authenticated the payload. Attribution to a specific holder, physical accuracy and transport privacy require separate evidence and controls. Receivers should associate key IDs with approved senders out of band and track accepted digests if duplicate imports matter.

## Integration fixtures

[Signed synthetic summary](../fixtures/citadel-exchange-v1/synthetic-summary.json) and [tampered summary](../fixtures/citadel-exchange-v1/tampered-summary.json) use a public test key of `11` repeated 32 times. This key is for testing only. The [independent Python tests](../tests/citadel.py) check the digest and MAC on every exported kind and exercise wrong keys, tampering, redaction, strict shape validation and read-only verification.

## Separate consumer qualification

Run `python3 tests/citadel_consumer.py /path/to/built/citadel` from an Overwatch checkout with Kujo 1.10.0 on `PATH`. The test creates temporary producer state, recipient vaults and a dedicated share key. It passes the exact output of `overwatch citadel-export` to Citadel through protected stdin and exercises review, approval, import, original verification, compartment isolation and linked evidence. [Qualification receipt](../artifacts/citadel-consumer.json)
