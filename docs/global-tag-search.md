# Global image tag search

QML provides a local image-tag name lookup with selectable IDs, plus numeric input with AND and OR. See [the API investigation](tag-api-investigation.md) for limitations. AND sends a
comma-separated tag list to the Civitai image feed. OR traverses one feed per
ID, sharing a download context and quota. OR results are grouped by query
order, not globally merged by date. Files use the usual gallery organizer,
post-ID carousel verification, filters and recovery checkpoints under
`Tag_Search/<mode>-<hash>`.

The local name catalog is populated from public image metadata using
`withTags=true`. It is incomplete. Use the QML refresh button to add up to
three more public feed pages. The public model-tag search does not return IDs.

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
