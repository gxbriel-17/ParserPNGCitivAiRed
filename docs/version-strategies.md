
## Version strategies

The gallery and batch dialog offer combined, balanced and newest-first
strategies. Newest-first uses model metadata `publishedAt` in UTC, ignoring
update timestamps. Undated versions follow dated versions in ID order.
The new-image quota is shared across versions. Carousel completion is counted
separately. Interrupted versions retain their recovery checkpoints.
The batch strategy is saved independently of the single-gallery choice.

A live read-only model API check confirmed `publishedAt` is present for
models 1 and 7240. The API version list is not necessarily publication-sorted.
The download ordering and quota were verified with simulated API responses.
