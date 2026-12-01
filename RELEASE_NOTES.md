# Frequenz Gridpool Library Release Notes

## Summary

<!-- Here goes a general summary of what this release is about -->

## Upgrading

- Requires `frequenz-microgrid-component-graph` 0.6, which stops clamping the consumer
  and producer formulas. `ComponentGraph.consumer_formula()` and
  `ComponentGraph.producer_formula()` can now return values previously pinned
  to zero: a negative consumer total, or a positive producer total.
- `PVConfig`, `WindConfig` and `BatteryConfig` take keyword arguments only.

## New Features

- `generate-config` now derives a `generation` component type, with its
  `AC_POWER_ACTIVE` formula taken from `ComponentGraph.producer_formula()`, so
  the aggregated producer power is emitted alongside `consumption`.
- `BatteryConfig` gains an optional `rated_power`: the inverters' rated power in Watt.
- `MicrogridConfig.assets(asset_type)` returns the PV, wind or battery entries of a microgrid.
- `AssetsConfig.rated_power(asset_types, at=..., microgrid_id=...)` returns the summed rated power bounds of a microgrid's PV, wind or battery assets installed at `at`, or `None` if the microgrid is unknown or a rating is missing. `AssetType` names the asset types.

## Bug Fixes

<!-- Here goes notable bug fixes that are worth a special mention or explanation -->
