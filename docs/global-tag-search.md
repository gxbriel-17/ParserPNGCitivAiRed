# Global image tag search

QML provides a numeric tag-ID input with AND and OR. AND sends a
comma-separated tag list to the Civitai image feed. OR traverses one feed per
ID, sharing a download context and quota. OR results are grouped by query
order, not globally merged by date. Files use the usual gallery organizer,
post-ID carousel verification, filters and recovery checkpoints under
`Tag_Search/<mode>-<hash>`.

The public `/api/v1/tags?query=anime` response returned names and model-search
links without numeric IDs. Exact name-to-ID resolution is therefore still
unavailable. Enter IDs manually. The model-search links are not used as
image-search results.

## Read-only API smoke

On 2027-01-01, requests to `/api/v1/images` with `sort=Newest`,
`browsingLevel=1`, `limit=3` and tags `1`, `2`, `1,2` returned HTTP 200.
Tag 2 returned images and a cursor. The other two returned empty results.
This does not prove AND semantics on live data. The published image-feed
documentation describes AND for cursor feeds and OR for legacy pagination.
The application disallows random sort for multi-tag AND. OR uses separate
requests, independent of server multi-tag behavior.

Reference: https://github.com/civitai/civitai-developer-docs/blob/main/site/reference/images.md

Automated tests cover query construction, shared quota and duplicate IDs using
simulated responses. Live media downloads and live carousel completion remain
unverified.
