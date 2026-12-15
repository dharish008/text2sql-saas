# Contract: Trace Headers

Applies to **every** HTTP request and response of the API, including error responses and
unknown paths (404).

## Incoming `traceparent` (optional)

The header is **accepted** only if **all** of these hold:

| Rule | Detail |
|---|---|
| Length | exactly 55 characters (longer means oversized, so it is rejected before any parsing) |
| Pattern | `^00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$` (version `00` only, lowercase hex) |
| trace-id | not `00000000000000000000000000000000` |
| parent-id | not `0000000000000000` |
| Count | exactly one `traceparent` header; duplicates are treated as invalid |

- **Accepted**: the request's trace continues the caller's trace-id, so the response
  `X-Trace-Id` equals the incoming trace-id.
- **Rejected or absent**: a new trace-id is generated. A rejected header does **not** cause an
  error response (the request is processed normally). It logs one `trace_header_rejected`
  warning with the reason (`oversized` / `malformed` / `zero_id` / `duplicate`), and **never**
  includes the raw header value.
- `tracestate` is ignored in this feature.

## Outgoing headers (always present)

| Header | Value |
|---|---|
| `X-Trace-Id` | the request's 32-character lowercase hex trace-id |
| `traceparent` | `00-<trace-id>-<server-span-id>-<flags>` for this request's server span |

## Logs

Every log entry emitted while handling the request carries `trace_id` (equal to `X-Trace-Id`) and
`span_id`. See `log-entry.schema.json`.

## Test cases this contract implies

1. No header: a valid new `X-Trace-Id` is returned.
2. Valid header: `X-Trace-Id` equals the incoming trace-id.
3. 56+ characters, uppercase hex, version `ff`, all-zero ids, or a duplicate header: a new
   trace-id is returned; the response is not 4xx because of the header; the warning is logged
   with no raw value.
4. A request that raises inside a handler: 500, with an `Error` body whose `trace_id` equals the
   `X-Trace-Id` header.
5. A 404 for an unknown path still carries `X-Trace-Id`.
