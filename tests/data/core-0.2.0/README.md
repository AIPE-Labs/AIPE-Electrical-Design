# Contract fixtures from AIPE-Core v0.2.0

`component-stress.json` and `component-stress-half-load.json` are copies of
`examples/dab-10kw/` in [AIPE-Core](https://github.com/AIPE-Labs/AIPE-Core) at tag `v0.2.0`
(commit `4aaf4d2`, MIT licence, same project). Core generates them with its own small generator,
independently of this repository's model; `tests/test_dab_stress.py` checks that the analytical
Component Stress produced here equals them, and that the copies are unmodified (SHA-256
`2f8d95ee…` and `8d3bcafa…`, the values Core's `component-stress-set.json` records).
