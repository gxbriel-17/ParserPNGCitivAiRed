"""Shared public image-feed query construction for model and version galleries."""


def gallery_query(args, *, model_id=None, version_id=None, browsing_level=None):
    if (model_id is None) == (version_id is None):
        raise ValueError("Exactly one gallery identifier is required")
    params = {"modelId" if model_id is not None else "modelVersionId": model_id if model_id is not None else version_id,
              "sort": args.gallery_sort, "period": args.gallery_period, "type": "image", "withMeta": "true"}
    if browsing_level is not None:
        params["browsingLevel"] = browsing_level
    elif args.gallery_nsfw != "Account":
        params["nsfw"] = args.gallery_nsfw
    if args.gallery_base_models:
        params["baseModels"] = args.gallery_base_models
    if args.gallery_username:
        params["username"] = args.gallery_username
    if args.gallery_tag_ids:
        ids = [tag.strip() for tag in args.gallery_tag_ids.split(",") if tag.strip()]
        if not all(tag.isdigit() for tag in ids):
            raise ValueError("Gallery tag filters must be numeric Civitai tag IDs.")
        if ids:
            params["tags"] = ",".join(ids)
    return params
