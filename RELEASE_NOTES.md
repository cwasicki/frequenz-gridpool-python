# Frequenz Gridpool Library Release Notes

## Summary

<!-- Here goes a general summary of what this release is about -->

## Upgrading

- Requires `frequenz-microgrid-component-graph` 0.6, which stops clamping the consumer
  and producer formulas. `ComponentGraph.consumer_formula()` and
  `ComponentGraph.producer_formula()` can now return values previously pinned
  to zero: a negative consumer total, or a positive producer total.
- Validity period bounds, `MicrogridConfig.start_time`/`end_time` and query instants must have a fixed UTC offset; a time in a zone with daylight saving time, such as `ZoneInfo("Europe/Berlin")`, is rejected. The `find_*()` methods check the instant even when no relation is checked.
- `PVConfig`, `WindConfig` and `BatteryConfig` take keyword arguments only, and reject a `start_time` or `end_time` without a fixed UTC offset, an `end_time` at or before `start_time`, and a negative `rated_power`. `WindConfig` rejects a `number_of_turbines` below one.

## New Features

- `generate-config` now derives a `generation` component type, with its
  `AC_POWER_ACTIVE` formula taken from `ComponentGraph.producer_formula()`, so
  the aggregated producer power is emitted alongside `consumption`.
- `BatteryConfig` gains an optional `rated_power` in Watt: the rated power of the battery and its inverters, whichever is lower.
- `MicrogridConfig.assets(asset_type)` returns the PV, wind or battery entries filed under the microgrid itself.
- PV, wind and battery entries can be filed under the market location that meters them, as `assets.market_locations.<id>.pv.<label>`, instead of under the microgrid. The location may then be related to one microgrid at most; the assets of a standalone location count for no microgrid. An asset must be filed in one place only. `MicrogridConfig.pv`, `wind` and `battery` do not include these entries. `MarketLocationConfig.has_assets()` tells whether a location has any. `generate-config` writes only microgrid entries, and warns when it leaves out such assets. Older versions reject such files.
- `AssetsConfig.assets(asset_type, microgrid_id=...)` returns the PV, wind or battery entries of a microgrid, including those under its market locations.
- `AssetsConfig.rated_bounds(asset_types, at=..., microgrid_id=..., metric=...)` returns the summed rated active power bounds of a microgrid's PV, wind or battery assets installed at `at`, or `None` if the microgrid is unknown, an installed asset has no rating or a rating of zero, or a type has a `ctype` entry but no asset installed at `at`. `metric` supports only `AC_POWER_ACTIVE` so far. `AssetType` names the asset types.

## Bug Fixes

<!-- Here goes notable bug fixes that are worth a special mention or explanation -->
