# Verification — summarise-paper

Goal: Summarise the Rapids streaming decoder paper for the reading group

**Verdict: GAPS** (export said PROVEN, 2026-11-27T03:30:42.790598Z)

## Trace file

- Recorded SHA-256: `d25264a68fb4…`
- Actual SHA-256: `d25264a68fb4…`
- Match: yes

## Evidence

| Step | Modality | Reference | Status | Recorded | Actual |
| --- | --- | --- | --- | --- | --- |
| s1 | text | `logs/fetch.log` | OK | `c6fac9f30e32` | `c6fac9f30e32` |
| s1 | image | `shots/arxiv-page.png` | OK | `155412fe85a0` | `155412fe85a0` |
| s2 | text | `logs/extract.log` | OK | `0e48c6152d44` | `0e48c6152d44` |
| s2 | image | `shots/results-table.png` | OK | `155412fe85a0` | `155412fe85a0` |
| s3 | text | `logs/draft.log` | OK | `e94dbb695477` | `e94dbb695477` |
| s3 | audio | `audio/draft-review.m4a` | OK | `90c380b3b4c7` | `90c380b3b4c7` |
| s4 | text | `logs/send-deleted.log` | MISSING | `8e6c48173e84` | `—` |
| s4 | image | `shots/sent-mail.png` | OK | `155412fe85a0` | `155412fe85a0` |
| s4 | audio | `audio/send-confirm.m4a` | OK | `90c380b3b4c7` | `90c380b3b4c7` |

## Steps

| Step | Irreversible | Seen | Verified | Proven |
| --- | --- | --- | --- | --- |
| s1 | no | image, text | image, text | yes |
| s2 | no | image, text | image, text | yes |
| s3 | no | audio, text | audio, text | yes |
| s4 | yes | audio, image, text | audio, image | yes |

## Unlisted references

These trace events point at files the manifest never recorded, so nothing can vouch for them:

- `logs/send.log`

## Counts

- Evidence OK: 8, MODIFIED: 0, MISSING: 1, UNSAFE: 0
- Steps proven: 4 of 4
