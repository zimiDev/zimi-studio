# Trend intelligence (evidence store, not a trend feed)

`studio/trends.py` records dated evidence about short-form editing patterns and computes how much that evidence
supports them. It does not scrape, has no live Instagram feed, and **never predicts or guarantees reach or virality**.

## Data
One JSON report per research question in `library/trends/<slug>-YYYYMMDD-hex4.json`:
`id, created, niche, country, language, audience, status, evidence[], patterns[], music_policy, limitations[], disclaimer`.

Evidence: `id, url, source_type, title, observed_on, retrieved_at, pattern, metric?, scope, confidence, added_by, stale`.
Patterns: `name, description, supporting_evidence[], confidence, first_seen, last_seen, adaptation`.

`source_type`: `official-guidance`, `operator-observation`, `operator-analytics`, `graph-api`, `web-research`.

## Rules enforced in code
- Every item needs a URL and an `observed_on` date (not in the future). `http(s)` only, no credentials in URLs.
  URLs are stored and **never fetched**; open them yourself to confirm them.
- `operator://note` (own observation) and `operator://analytics/...` (own export) are allowed, are capped at `low`,
  and do not count towards pattern confidence. A Claude agent cannot use them.
- Pattern confidence is computed from distinct URLs: `high` needs 3 or more observed within 30 days from 2 or more
  domains; `medium` needs 2 or more within 60 days; otherwise `low`. It cannot be asserted.
- `verified`: at least one pattern is medium or high **and** all evidence is 60 days old or newer.
  `partial`: some non-stale web evidence. Otherwise `unverified`.
- Evidence older than 90 days is flagged `stale`. Ages are re-evaluated whenever a report is read.
- Links to audio files and "download this sound" patterns are rejected.
- Duplicates (same URL, pattern and date) are merged.

"Verified" means the evidence rules passed. It does not mean ZIMI checked the sources or that a pattern will work.

## Providers
| Provider | Input | Authorization | State |
|---|---|---|---|
| `ManualProvider` | operator observations | none | unit tested |
| `CsvAnalyticsProvider` | your Instagram insights export in `input/` | your own file | unit tested with synthetic CSV; real export column names not verified |
| `GraphApiProvider` | hashtag top media, or business discovery | your token + `consent=True` per call | **unverified**: only tested against a mock |
| `ClaudeResearchProvider` | JSON returned by a consented Claude trend agent | consent handled by the caller | contract validation unit tested; no web access in this module |

### CSV
Needs a date column and at least one of reach/plays/likes/saves/shares; format and hashtags are optional. Only
descriptive statistics (counts, medians) of your own posts are produced, with no causal claims. Slash dates that
could be read either way require `date_format`.

### Instagram Graph API (optional)
Set `IG_GRAPH_TOKEN` and `IG_USER_ID` for your own professional account with the permissions Meta requires, and
optionally `IG_GRAPH_VERSION` (default `v21.0`; check which version is current). Meta rate-limits these calls and
limits how many hashtags an account may query per week; check the current limits in Meta's documentation. Each
request is logged without the token to `library/trends/network.log`. The token is never written to a report. The
editor container has no Internet egress, so this provider works only in the native install.

## Music
No copyrighted music is fetched. Use operator-licensed or original audio only.

## Using a report
`create_report` then `add_evidence` / `collect_into`, then `add_pattern`; agents read `summary_for_prompt(id)`
(includes status and limitations, and marks source text as data, not instructions); `export_markdown(id)` for people.
When nothing is verified, use evergreen guidance (result-first hook, concise story, readable captions, useful
payoff, native vertical framing) and label it as such. Judge variants with your own analytics after publishing,
with a sufficient sample.
