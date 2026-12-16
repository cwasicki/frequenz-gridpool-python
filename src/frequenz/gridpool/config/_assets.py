# License: MIT
# Copyright © 2026 Frequenz Energy-as-a-Service GmbH

"""Data model for the `assets` config namespace."""

import logging
import tomllib
from collections.abc import Iterable
from dataclasses import field
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar, Self, Type

import marshmallow
from frequenz.client.assets import MarketParticipationType
from frequenz.client.assets.metrics import Bounds, Metric
from marshmallow import Schema
from marshmallow_dataclass import dataclass

from ._fields import _require_fixed_offset
from ._gridpool import GridpoolConfig
from ._microgrid import AssetType, BatteryConfig, MicrogridConfig, PVConfig, WindConfig
from ._migrations import _CURRENT_VERSION, migrate
from ._topology import (
    DeliveryAreaConfig,
    MarketLocationConfig,
    RelationConfig,
)

_logger = logging.getLogger(__name__)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Merge two raw config tables, with `override` winning.

    Nested tables are merged recursively; any other value in `override` replaces
    the one in `base`. Merging the raw tables, before they are loaded, keeps a
    field left unset in an override from resetting the base value to its default.

    A `None` override is skipped so the base value survives. TOML has no null, so
    this only matters for a dumped-object layer (e.g. the Assets API) where unset
    fields carry `None`; on real file tables it is a no-op.
    """
    result = dict(base)
    for key, value in override.items():
        if value is None:
            continue
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _merge_file_tables(
    config_files: str | Path | list[str | Path],
) -> dict[str, Any]:
    """Read and deep-merge the raw `assets` tables of one or more files.

    Later files win, entry by entry. Paths that are not files are skipped with a
    warning. Merging before loading lets an override leave a field unset without
    resetting the base value.

    Args:
        config_files: A path or list of paths to TOML config files.

    Returns:
        The merged raw `assets` table, unvalidated.

    Raises:
        ValueError: If no config files are given.
    """
    if isinstance(config_files, (str, Path)):
        paths = [Path(config_files)]
    else:
        paths = [Path(f) for f in config_files]
    if not paths:
        raise ValueError("No config files provided. Please provide at least one.")

    merged: dict[str, Any] = {}
    for config_path in paths:
        if not config_path.is_file():
            _logger.warning("Config path %s is not a file, skipping.", config_path)
            continue
        # pylint: disable-next=protected-access
        merged = _deep_merge(merged, AssetsConfig._read_assets_table(config_path))
    return merged


@dataclass
class AssetsConfig:
    """Entities described by a config document, keyed by their ID."""

    version: int = _CURRENT_VERSION
    """Format version of the `assets` namespace, stamped by the migration."""

    microgrids: dict[int, MicrogridConfig] = field(default_factory=dict)
    """Microgrids, keyed by microgrid ID."""

    gridpools: dict[int, GridpoolConfig] = field(default_factory=dict)
    """Gridpools, keyed by gridpool ID."""

    market_locations: dict[str, MarketLocationConfig] = field(default_factory=dict)
    """Market locations, keyed by their identifier."""

    relations: dict[str, RelationConfig] = field(default_factory=dict)
    """Market topology relations, keyed by the composite of the sides they connect."""

    class Meta:
        """Ignore entity tables this version does not know about.

        A reader must keep working against files that already carry entities
        added after it, so unknown tables are skipped rather than rejected.
        `_warn_unknown_entities` reports them, so a mistyped table is still
        visible instead of silently loading as empty.
        """

        unknown = marshmallow.EXCLUDE

    Schema: ClassVar[Type[Schema]] = Schema

    def __post_init__(self) -> None:
        """Check that every microgrid is filed under its own ID.

        Relations are not checked here: an override names only the fields it
        changes, so a single document may hold an incomplete record. `check`
        looks at the merged result.

        Raises:
            ValueError: If a key is not the ID of the entry it holds.
        """
        for mid, cfg in self.microgrids.items():
            if int(cfg.microgrid_id) != mid:
                raise ValueError(
                    f"Microgrid ID mismatch: key {mid} != {cfg.microgrid_id}"
                )
        for gpid, gridpool in self.gridpools.items():
            if int(gridpool.gridpool_id) != gpid:
                raise ValueError(
                    f"Gridpool ID mismatch: key {gpid} != {gridpool.gridpool_id}"
                )

    def assets(
        self, asset_type: AssetType, *, microgrid_id: int
    ) -> list[PVConfig | WindConfig | BatteryConfig]:
        """Get a microgrid's assets of one type.

        They are the entries filed under the microgrid and those filed under the
        market locations related to it. Relation periods are ignored: they say
        when a location is traded, not when its assets are installed.

        Args:
            asset_type: The asset type.
            microgrid_id: The microgrid whose assets to get.

        Returns:
            The entries, empty if there are none.
        """
        assets: list[PVConfig | WindConfig | BatteryConfig] = []
        microgrid = self.microgrids.get(microgrid_id)
        if microgrid is not None:
            assets.extend(microgrid.assets(asset_type).values())
        for mlid in self.find_market_locations(microgrid_id=microgrid_id):
            location = self.market_locations.get(mlid)
            if location is not None:
                assets.extend(location.assets(asset_type).values())
        return assets

    def rated_bounds(
        self,
        asset_types: AssetType | Iterable[AssetType],
        *,
        at: datetime,
        microgrid_id: int,
        metric: Metric = Metric.AC_POWER_ACTIVE,
    ) -> Bounds | None:
        """Get the summed rated bounds of a microgrid's assets of the given types.

        Assets under the microgrid's market locations count too.

        Bounds follow the passive sign convention: consumption is positive. PV
        and wind span `[-rated, 0]`, batteries `[-rated, rated]`. Wind
        ratings count once per turbine. Only assets installed at `at` count,
        and each type counts once. Wind has no component type, so a missing wind
        entry counts as zero.

        Args:
            asset_types: The asset type or types to sum over.
            at: The instant the assets must be installed at.
            microgrid_id: The microgrid whose assets to sum.
            metric: The rated metric; only `AC_POWER_ACTIVE` is supported.

        Returns:
            The summed bounds, zero if no such asset is installed, or `None`
                if the microgrid is unknown, an installed asset has no rating
                or a rating of zero, or a type has a `ctype` entry but no asset
                installed at `at`.

        Raises:
            ValueError: If `metric` is not supported.
        """
        if metric != Metric.AC_POWER_ACTIVE:
            raise ValueError(f"Unsupported metric: {metric.name}")
        _require_fixed_offset(at, "Instant")
        microgrid = self.microgrids.get(microgrid_id)
        if microgrid is None:
            return None
        types = {asset_types} if isinstance(asset_types, str) else set(asset_types)
        lower = upper = 0.0
        for asset_type in types:
            installed = [
                asset
                for asset in self.assets(asset_type, microgrid_id=microgrid_id)
                if asset.is_installed(at)
            ]
            if not installed and asset_type in microgrid.ctype:
                return None
            for asset in installed:
                if not asset.rated_power:
                    return None
                rated = asset.rated_power
                if isinstance(asset, WindConfig):
                    rated *= asset.number_of_turbines
                lower -= rated
                if asset_type == "battery":
                    upper += rated
        return Bounds(lower=lower, upper=upper)

    def check(self) -> None:
        """Check the document as a whole, once every layer has been merged.

        Raises:
            ValueError: If an entry's identifier disagrees with the key it is
                filed under, a relation names fewer than two sides, its key
                disagrees with its fields, a gridpool relation names no delivery
                area, one market location is placed in two of them, a market
                location with assets is related to several microgrids, a legacy
                microgrid gridpool ID disagrees with its relations, or a
                gridpool's declared and inferred enterprise disagree.
        """
        for key, location in self.market_locations.items():
            if location.id is None:
                raise ValueError(f"Market location {key}: must name its id")
            if location.id != key:
                raise ValueError(
                    f"Market location key mismatch: key {key} != {location.id}"
                )
        self._check_relations()
        self._check_market_location_assets()
        self._check_legacy_gridpool_ids()
        self._check_gridpool_enterprises()

    def _check_relations(self) -> None:
        """Check the relations are complete, well-keyed and area-consistent.

        Raises:
            ValueError: If a relation names fewer than two sides, its key
                disagrees with its fields, a gridpool relation names no delivery
                area, one market location is placed in two of them, or one
                delivery-area code appears with two code types.
        """
        for key, relation in self.relations.items():
            if not relation.is_complete:
                raise ValueError(
                    f"Relation {key}: must name at least two of gridpool, microgrid "
                    "and market location"
                )
            if key != relation.key:
                raise ValueError(
                    f"Relation key mismatch: key {key} != {relation.key}, derived "
                    "from the sides the record names"
                )
            if relation.gridpool_id is not None and relation.delivery_area is None:
                raise ValueError(
                    f"Relation {key}: a gridpool relation must name a delivery area"
                )

        zones: dict[str, DeliveryAreaConfig] = {}
        for relation in self.relations.values():
            mlid, zone = relation.market_location_id, relation.delivery_area
            if mlid is None or zone is None:
                continue
            if zones.setdefault(mlid, zone) != zone:
                raise ValueError(
                    f"Market location {mlid} is placed in two delivery areas: "
                    f"{zones[mlid].code} and {zone.code}"
                )

        seen: dict[str, DeliveryAreaConfig] = {}
        for relation in self.relations.values():
            area = relation.delivery_area
            if area is None or area.code is None:
                continue
            if seen.setdefault(area.code, area).code_type != area.code_type:
                raise ValueError(
                    f"Delivery area code {area.code} appears with two code types: "
                    f"{seen[area.code].code_type.name} and {area.code_type.name}"
                )

    def _check_market_location_assets(self) -> None:
        """Check the assets of each market location belong to one microgrid at most.

        Raises:
            ValueError: If a market location with assets is related to several
                microgrids.
        """
        for mlid, location in self.market_locations.items():
            if not location.has_assets():
                continue
            microgrid_ids = self.find_microgrids(market_location_id=mlid)
            if len(microgrid_ids) > 1:
                raise ValueError(
                    f"Market location {mlid}: has assets but is related to several "
                    f"microgrids: {sorted(microgrid_ids)}"
                )

    def _check_legacy_gridpool_ids(self) -> None:
        """Check legacy microgrid gridpool IDs against the relations."""
        gridpools_by_microgrid: dict[int, set[int]] = {}
        for relation in self.relations.values():
            if relation.microgrid_id is None or relation.gridpool_id is None:
                continue
            gridpools_by_microgrid.setdefault(relation.microgrid_id, set()).add(
                relation.gridpool_id
            )

        for microgrid in self.microgrids.values():
            legacy_gid = microgrid.gid
            if legacy_gid is None:
                continue
            relation_gids = gridpools_by_microgrid.get(microgrid.microgrid_id)
            if relation_gids and relation_gids != {legacy_gid}:
                raise ValueError(
                    f"Microgrid {microgrid.microgrid_id}: legacy gid "
                    f"{legacy_gid} disagrees with relation gridpools "
                    f"{sorted(relation_gids)}; remove gid when several apply"
                )

    def _derive_enterprise(self, gridpool_id: int) -> int | None:
        """Infer a gridpool's enterprise from the microgrids its relations name.

        Args:
            gridpool_id: The gridpool whose enterprise to infer.

        Returns:
            The inferred enterprise ID, or `None` if none can be inferred.

        Raises:
            ValueError: If the related microgrids disagree on the enterprise.
        """
        enterprises: set[int] = set()
        for mid in self.find_microgrids(gridpool_id=gridpool_id):
            microgrid = self.microgrids.get(mid)
            if microgrid is not None and microgrid.enterprise_id is not None:
                enterprises.add(microgrid.enterprise_id)
        if not enterprises:
            return None
        if len(enterprises) > 1:
            raise ValueError(
                f"Gridpool {gridpool_id}: its microgrids disagree on the owning "
                f"enterprise: {sorted(enterprises)}"
            )
        return enterprises.pop()

    def _check_gridpool_enterprises(self) -> None:
        """Check declared and inferable gridpool enterprises agree.

        A gridpool owns one enterprise, so its microgrids must not disagree on
        it, and a declared `gridpools` entry must match what they imply.

        Raises:
            ValueError: If a gridpool's microgrids disagree on the enterprise,
                or a declared enterprise differs from the inferred one.
        """
        gridpool_ids = set(self.gridpools) | {
            relation.gridpool_id
            for relation in self.relations.values()
            if relation.gridpool_id is not None
        }
        for gpid in gridpool_ids:
            inferred = self._derive_enterprise(gpid)
            declared = self.gridpools.get(gpid)
            if (
                declared is not None
                and inferred is not None
                and declared.enterprise_id != inferred
            ):
                raise ValueError(
                    f"Gridpool {gpid}: declared enterprise "
                    f"{declared.enterprise_id} disagrees with its microgrids' "
                    f"enterprise {inferred}"
                )

    def find_relations(
        self,
        *,
        gridpool_id: int | None = None,
        microgrid_id: int | None = None,
        market_location_id: str | None = None,
        delivery_area: str | DeliveryAreaConfig | None = None,
        participation: MarketParticipationType | None = None,
        at: datetime | None = None,
    ) -> list[RelationConfig]:
        """Find the relations naming all of the given sides.

        Args:
            gridpool_id: Gridpool to match, or `None` to ignore.
            microgrid_id: Microgrid to match, or `None` to ignore.
            market_location_id: Market location to match, or `None` to ignore.
            delivery_area: Delivery area to match, a `DeliveryAreaConfig` matched
                on code and code type or a bare code string; `None` to ignore.
            participation: Use case the relation must serve, or `None` to ignore.
            at: Instant the relations, or the given participation, must apply at,
                or `None` to ignore.

        Returns:
            The matching relations, in document order.
        """
        if at is not None:
            _require_fixed_offset(at, "Instant")
        return [
            relation
            for relation in self.relations.values()
            if relation.matches(
                gridpool_id=gridpool_id,
                microgrid_id=microgrid_id,
                market_location_id=market_location_id,
                delivery_area=delivery_area,
                participation=participation,
                at=at,
            )
        ]

    def find_delivery_areas(
        self,
        *,
        gridpool_id: int | None = None,
        microgrid_id: int | None = None,
        market_location_id: str | None = None,
        at: datetime | None = None,
    ) -> list[DeliveryAreaConfig]:
        """List the delivery areas of the matching relations.

        Args:
            gridpool_id: Gridpool to match, or `None` to ignore.
            microgrid_id: Microgrid to match, or `None` to ignore.
            market_location_id: Market location to match, or `None` to ignore.
            at: Instant the relations must apply at, or `None` to ignore.

        Returns:
            The delivery areas, each with its code and code type, deduplicated,
            in document order.
        """
        return list(
            dict.fromkeys(
                relation.delivery_area
                for relation in self.find_relations(
                    gridpool_id=gridpool_id,
                    microgrid_id=microgrid_id,
                    market_location_id=market_location_id,
                    at=at,
                )
                if relation.delivery_area is not None
            )
        )

    def find_market_locations(
        self,
        *,
        gridpool_id: int | None = None,
        microgrid_id: int | None = None,
        delivery_area: str | DeliveryAreaConfig | None = None,
        at: datetime | None = None,
    ) -> list[str]:
        """List the market locations of the matching relations.

        Args:
            gridpool_id: Gridpool to match, or `None` to ignore.
            microgrid_id: Microgrid to match, or `None` to ignore.
            delivery_area: Delivery area to match, a `DeliveryAreaConfig` matched
                on code and code type or a bare code string; `None` to ignore.
            at: Instant the relations must apply at, or `None` to ignore.

        Returns:
            The market locations, deduplicated, in document order.
        """
        return list(
            dict.fromkeys(
                relation.market_location_id
                for relation in self.find_relations(
                    gridpool_id=gridpool_id,
                    microgrid_id=microgrid_id,
                    delivery_area=delivery_area,
                    at=at,
                )
                if relation.market_location_id is not None
            )
        )

    def find_microgrids(
        self,
        *,
        gridpool_id: int | None = None,
        market_location_id: str | None = None,
        delivery_area: str | DeliveryAreaConfig | None = None,
        at: datetime | None = None,
    ) -> list[int]:
        """List the microgrids of the matching relations.

        Args:
            gridpool_id: Gridpool to match, or `None` to ignore.
            market_location_id: Market location to match, or `None` to ignore.
            delivery_area: Delivery area to match, a `DeliveryAreaConfig` matched
                on code and code type or a bare code string; `None` to ignore.
            at: Instant the relations must apply at, or `None` to ignore.

        Returns:
            The microgrids, deduplicated, in document order.
        """
        return list(
            dict.fromkeys(
                relation.microgrid_id
                for relation in self.find_relations(
                    gridpool_id=gridpool_id,
                    market_location_id=market_location_id,
                    delivery_area=delivery_area,
                    at=at,
                )
                if relation.microgrid_id is not None
            )
        )

    def find_enterprise(self, gridpool_id: int) -> int | None:
        """Find the configured enterprise owning `gridpool_id`.

        Args:
            gridpool_id: The gridpool to look up.

        Returns:
            The owning enterprise ID, or `None` when the gridpool is not configured.
        """
        gridpool = self.gridpools.get(gridpool_id)
        return gridpool.enterprise_id if gridpool is not None else None

    @classmethod
    def _warn_unknown_entities(cls, assets: dict[str, Any], source: Path) -> None:
        """Warn about entity tables that this version drops on load."""
        if unknown := sorted(set(assets) - set(cls.Schema().fields)):
            _logger.warning(
                "%s: ignoring unknown entity tables under `assets`: %s",
                source,
                ", ".join(unknown),
            )

    @classmethod
    def _read_assets_table(cls, config_path: Path) -> dict[str, Any]:
        """Read the raw `assets` table from a TOML file.

        The document is migrated to the current format before its `assets`
        table is returned for merging. A file with no `assets` table contributes
        nothing to the merge, so consumers can pass a mixed list of files and
        gridpool reads only the `assets`-bearing ones.

        Args:
            config_path: The path to the TOML configuration file.

        Returns:
            The raw `assets` table, unvalidated, for merging before it is loaded,
            or an empty table if the file has none.

        Raises:
            TypeError: If `assets` is present but not a table.
        """
        with config_path.open("rb") as f:
            data: dict[str, Any] = tomllib.load(f)

        data = migrate(data, config_path)

        assets = data.get("assets")
        if assets is None:
            return {}
        if not isinstance(assets, dict):
            raise TypeError(
                f"{config_path}: `assets` must be a table, got {type(assets)}"
            )

        cls._warn_unknown_entities(assets, config_path)
        return assets

    @classmethod
    def load_from_files(
        cls,
        config_files: str | Path | list[str | Path],
        check: bool = True,
    ) -> Self:
        """Load and validate a config document from one or more TOML files.

        Later files take precedence, entry by entry, so a file can override
        single fields of an entry another defines. The raw tables are merged
        before they are loaded, so a field left unset in an override keeps the
        base value rather than being reset to its default. Paths that are not
        files are skipped with a warning.

        Args:
            config_files: A path or list of paths to TOML config files.
            check: Whether to run the whole-document `check`. It skips only that
                cross-entity pass; the schema and each entry's own validation
                still run. Pass all layers of a stack together rather than
                loading one incomplete override with `check=False`.

        Returns:
            The merged document.
        """
        merged = _merge_file_tables(config_files)
        loaded = cls.Schema().load(merged)
        assert isinstance(loaded, cls)
        if check:
            loaded.check()
        return loaded
