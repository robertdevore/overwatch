# Contributing

Run `python3 tests/check.py` and `kujo check` on changed Kujo entry points. Build the macOS adapter with `scripts/build-native`. Synthetic fixtures must be repeatable and clearly labeled. Hardware work needs a compatibility entry with the platform, adapter, permission state, expected gaps and observed result. Keep private environmental data and credentials out of commits.

The extension boundaries are documented in [the architecture guide](docs/architecture.md).
