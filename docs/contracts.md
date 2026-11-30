# Local interfaces

## Observation v1

The normalized observation includes `version`, `sensor`, `module`, `subject`, `metric`, `unit`, `ts`, `value`, `quality` and `source`. The database assigns a monotonically growing sequence and records ingestion time and payload digest. Times are Unix seconds. Sources are `local` and `synthetic`. Quality is `good` or `limited`. The registered local collector accepts only `workstation` as subject. A measurement more than 120 seconds ahead of the host clock is invalid. Source and metric bounds are enforced in Kujo.

## Loopback HTTP v1

Requests must target `127.0.0.1:<port>`. Static UI files require the expected Host. Data routes also require `X-Overwatch-Key`. Requests with an Origin must have the exact loopback origin. POST requests use `application/json` and are preauthorized before spooling up to 1 KiB into private temporary storage.

| Method | Path | Details |
|---|---|---|
| GET | `/api/v1/modules` | Collection flags, interval and health |
| GET | `/api/v1/alerts` | Most recent 250 alert groups for the requested source |
| GET | `/api/v1/radio/replay` | Synthetic spectrum fixture for the waterfall |
| GET | `/api/v1/assets` | Up to 250 manually registered assets |
| GET | `/api/v1/observations` | `source`, optional `module`, `after` sequence, `until` timestamp and `latest=1` for the most recent page |
| GET | `/api/v1/findings` | `source`, `after` ID, `until` timestamp and `latest=1` |
| GET | `/api/v1/evidence` | `digest` and `source` |
| POST | `/api/v1/modules` | Body with `id`, integer `enabled` (0 or 1) and integer `interval_s` |
| POST | `/api/v1/alerts` | Body with integer `id` and `state` (acknowledged or resolved) |
| POST | `/api/v1/findings` | Body with integer `id` and `state` |

Cursor queries return at most 250 results in ascending sequence order. Advance the cursor to the last returned sequence or ID. The browser checks the latest bounded page every five seconds while visible. Cursor delivery is pull-based. Each browser request expires locally after eight seconds and the browser avoids concurrent refresh cycles.

## Citadel summary exchange v1

`overwatch exchange local` or `overwatch exchange synthetic` explicitly creates a local envelope. It declares `overwatch.environment-summary/v1`, producer version, digest algorithm, digest and the exact UTF-8 `payload_json` string. The digest is SHA-256 of those payload bytes. Receiver validation checks the envelope, type, digest, whitelisted measurement series and aggregate consistency. The recipient can run `overwatch exchange-verify PATH` without importing any data. The schema has no identifiers, precise timestamps, notes, credentials, raw source data or findings. Sample counts and extrema still disclose aggregate operating conditions, so review exports before sharing. The included fixture is synthetic. No integration endpoint, automatic delivery or Citadel installation is required.
