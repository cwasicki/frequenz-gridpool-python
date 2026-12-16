# License: MIT
# Copyright © 2025 Frequenz Energy-as-a-Service GmbH

"""Data model for microgrid configurations."""

import re
from collections.abc import Mapping
from dataclasses import KW_ONLY, field
from datetime import datetime
from typing import (
    Any,
    ClassVar,
    Literal,
    Self,
    Type,
    assert_never,
    cast,
    get_args,
)

from marshmallow import Schema
from marshmallow_dataclass import dataclass

from ._fields import _require_fixed_offset, toml_datetime_metadata

ComponentType = Literal[
    "grid", "pv", "battery", "consumption", "generation", "chp", "ev"
]
"""Valid component types."""

ComponentCategory = Literal["meter", "inverter", "component"]
"""Valid component categories."""

AssetType = Literal["pv", "wind", "battery"]
"""Asset types that carry a rated power."""


@dataclass
class ComponentTypeConfig:
    """Configuration of a microgrid component type."""

    meter: list[int] | None = None
    """List of meter IDs for this component."""

    inverter: list[int] | None = None
    """List of inverter IDs for this component."""

    component: list[int] | None = None
    """List of component IDs for this component."""

    formula: dict[str, str] | None = None
    """Formula to calculate the power of this component."""

    def __post_init__(self) -> None:
        """Set the default formula if none is provided."""
        self.formula = self.formula or {}

    def cids(self, metric: str = "") -> list[int]:
        """Get component IDs for this component.

        By default, the meter IDs are returned if available, otherwise the inverter IDs.
        For components without meters or inverters, the component IDs are returned.

        If a metric is provided, the component IDs are extracted from the formula.

        Args:
            metric: Metric name of the formula.

        Returns:
            List of component IDs for this component.

        Raises:
            ValueError: If the metric is not supported or improperly set.
        """
        if metric:
            if not isinstance(self.formula, dict):
                raise ValueError("Formula must be a dictionary.")
            formula = self.formula.get(metric)
            if not formula:
                raise ValueError(f"{metric} does not have a formula")
            # Extract component IDs from the formula which are given as e.g. #123
            pattern = r"#(\d+)"
            return [int(e) for e in re.findall(pattern, self.formula[metric])]

        return self._default_cids()

    def _default_cids(self) -> list[int]:
        """Get the default component IDs for this component.

        If available, the meter IDs are returned, otherwise the inverter IDs.
        For components without meters or inverters, the component IDs are returned.

        Returns:
            List of component IDs for this component.

        Raises:
            ValueError: If no IDs are available.
        """
        if self.meter:
            return self.meter
        if self.inverter:
            return self.inverter
        if self.component:
            return self.component

        raise ValueError("No IDs available")

    @classmethod
    def is_valid_type(cls, ctype: str) -> bool:
        """Check if `ctype` is a valid enum value."""
        return ctype in get_args(ComponentType)


@dataclass(frozen=True)
class _AssetBase:
    """Installation period and rating shared by all asset configurations."""

    _: KW_ONLY

    start_time: datetime | None = field(default=None, metadata=toml_datetime_metadata())
    """Start time of the installation."""

    end_time: datetime | None = field(default=None, metadata=toml_datetime_metadata())
    """End time of the installation, exclusive."""

    rated_power: float | None = None
    """Rated AC power in Watt.

    For PV, the rating of the inverters. For batteries, the lower of the battery's
    and its inverters' ratings. For wind, the rating of one turbine.
    """

    def __post_init__(self) -> None:
        """Reject negative ratings and invalid installation periods."""
        if self.rated_power is not None and self.rated_power < 0:
            raise ValueError(
                f"Rated power must not be negative, got {self.rated_power}"
            )
        if self.start_time is not None:
            _require_fixed_offset(self.start_time, "Installation start")
        if self.end_time is not None:
            _require_fixed_offset(self.end_time, "Installation end")
        if (
            self.start_time is not None
            and self.end_time is not None
            and self.end_time <= self.start_time
        ):
            raise ValueError(
                f"Installation ends {self.end_time} at or before it starts "
                f"{self.start_time}"
            )

    def is_installed(self, at: datetime) -> bool:
        """Check whether the asset is installed at `at`.

        Args:
            at: The instant to check.

        Returns:
            Whether `at` lies in the installation period.
        """
        _require_fixed_offset(at, "Instant")
        return (self.start_time is None or self.start_time <= at) and (
            self.end_time is None or at < self.end_time
        )


@dataclass(frozen=True)
class PVConfig(_AssetBase):
    """Configuration of a PV system in a microgrid."""

    _: KW_ONLY

    peak_power: float | None = None
    """Peak power of the PV system in Watt."""

    curtailable: bool | None = None
    """Flag to indicate if PV system can be curtailed."""


@dataclass(frozen=True)
class WindConfig(_AssetBase):
    # pylint: disable=too-many-instance-attributes
    """Configuration of a wind turbine in a microgrid."""

    _: KW_ONLY

    turbine_model: str | None = None
    """Model name of the wind turbine."""

    turbine_height: float | None = None
    """Height of the wind turbine in meters."""

    number_of_turbines: int = 1
    """Number of wind turbines, each rated at `rated_power`."""

    hellmann_exponent: float | None = None
    """Hellmann exponent for wind speed extrapolation. See: https://w.wiki/FMw9"""

    longitude: float | None = None
    """Geographic longitude of the wind turbine."""

    latitude: float | None = None
    """Geographic latitude of the wind turbine."""

    def __post_init__(self) -> None:
        """Reject a turbine count below one."""
        super().__post_init__()
        if self.number_of_turbines < 1:
            raise ValueError(
                f"Number of turbines must be at least 1, got {self.number_of_turbines}"
            )


@dataclass(frozen=True)
class BatteryConfig(_AssetBase):
    """Configuration of a battery in a microgrid."""

    _: KW_ONLY

    capacity: float | None = None
    """Capacity of the battery in Wh."""


def _assets_of_type(
    asset_type: AssetType,
    *,
    pv: Mapping[str, PVConfig] | None,
    wind: Mapping[str, WindConfig] | None,
    battery: Mapping[str, BatteryConfig] | None,
) -> Mapping[str, PVConfig | WindConfig | BatteryConfig]:
    """Select the entries of one asset type, empty if there are none."""
    match asset_type:
        case "pv":
            return pv or {}
        case "wind":
            return wind or {}
        case "battery":
            return battery or {}
        case _ as unreachable:
            assert_never(unreachable)


# pylint: disable=too-many-instance-attributes
@dataclass
class MicrogridConfig:
    """Configuration of a microgrid."""

    microgrid_id: int
    """ID of the microgrid."""

    name: str | None = None
    """Name of the microgrid."""

    enterprise_id: int | None = None
    """Enterprise ID of the microgrid."""

    gid: int | None = None
    """Legacy ID; if set, all gridpool relations must name it."""

    latitude: float | None = None
    """Geographic latitude of the microgrid."""

    longitude: float | None = None
    """Geographic longitude of the microgrid."""

    altitude: float | None = None
    """Geographic altitude of the microgrid."""

    start_time: datetime | None = field(default=None, metadata=toml_datetime_metadata())
    """Start time of the microgrid operation."""

    end_time: datetime | None = field(default=None, metadata=toml_datetime_metadata())
    """End time of the microgrid operation."""

    pv: dict[str, PVConfig] | None = None
    """Configuration of the PV system."""

    wind: dict[str, WindConfig] | None = None
    """Configuration of the wind turbines."""

    battery: dict[str, BatteryConfig] | None = None
    """Configuration of the batteries."""

    ctype: dict[str, ComponentTypeConfig] = field(default_factory=dict)
    """Mapping of component category types to ac power component config."""

    def __post_init__(self) -> None:
        """Reject operation times without a fixed UTC offset."""
        if self.start_time is not None:
            _require_fixed_offset(self.start_time, "Operation start")
        if self.end_time is not None:
            _require_fixed_offset(self.end_time, "Operation end")

    def assets(
        self, asset_type: AssetType
    ) -> Mapping[str, PVConfig | WindConfig | BatteryConfig]:
        """Get the asset entries of one type filed under the microgrid itself.

        Args:
            asset_type: The asset type.

        Returns:
            The entries by label, empty if there are none.
        """
        return _assets_of_type(
            asset_type, pv=self.pv, wind=self.wind, battery=self.battery
        )

    def component_types(self) -> list[str]:
        """Get a list of all component types in the configuration."""
        return list(self.ctype.keys())

    def component_type_ids(
        self,
        component_type: str,
        component_category: str | None = None,
        metric: str = "",
    ) -> list[int]:
        """Get a list of all component IDs for a component type.

        Args:
            component_type: Component type to be aggregated.
            component_category: Specific category of component IDs to retrieve
                (e.g., "meter", "inverter", or "component"). If not provided,
                the default logic is used.
            metric: Metric name of the formula if CIDs should be extracted from the formula.

        Returns:
            List of component IDs for this component type.

        Raises:
            ValueError: If the component type is unknown.
            KeyError: If `component_category` is invalid.
        """
        cfg = self.ctype.get(component_type)
        if not cfg:
            raise ValueError(f"{component_type} not found in config.")

        if component_category:
            valid_categories = get_args(ComponentCategory)
            if component_category not in valid_categories:
                raise KeyError(
                    f"Invalid component category: {component_category}. "
                    f"Valid categories are {valid_categories}"
                )
            category_ids = cast(list[int], getattr(cfg, component_category, []))
            return category_ids

        return cfg.cids(metric)

    def formula(self, component_type: str, metric: str) -> str:
        """Get the formula for a component type.

        Args:
            component_type: Component type to be aggregated.
            metric: Metric to be aggregated.

        Returns:
            Formula to be used for this aggregated component as string.

        Raises:
            ValueError: If the component type is unknown or formula is missing.
        """
        cfg = self.ctype.get(component_type)
        if not cfg:
            raise ValueError(f"{component_type} not found in config.")
        if cfg.formula is None:
            raise ValueError(f"No formula set for {component_type}")
        formula = cfg.formula.get(metric)
        if not formula:
            raise ValueError(f"{component_type} is missing formula for {metric}")

        return formula

    Schema: ClassVar[Type[Schema]] = Schema

    @classmethod
    def _load_table_entries(cls, data: dict[str, Any]) -> dict[int, Self]:
        """Load microgrid configurations from table entries.

        Args:
            data: The table mapping microgrid IDs to their entries.

        Returns:
            A dict mapping microgrid IDs to MicrogridConfig instances.

        Raises:
            ValueError: If the keys are not numeric microgrid IDs
                or if there is a microgrid ID mismatch.
            TypeError: If microgrid data is not a dict.
        """
        if not all(str(k).isdigit() for k in data.keys()):
            raise ValueError("All microgrid keys must be numeric microgrid IDs.")

        mgrids = {}
        for mid, entry in data.items():
            if not mid.isdigit():
                raise ValueError(
                    f"Table reader: Microgrid ID key must be numeric, got {mid}"
                )
            if not isinstance(entry, dict):
                raise TypeError("Table reader: Each microgrid entry must be a dict")

            mgrid = cls.Schema().load(entry)
            if int(mgrid.microgrid_id) != int(mid):
                raise ValueError(
                    f"Table reader: Microgrid ID mismatch: key {mid} != {mgrid.microgrid_id}"
                )

            mgrids[int(mid)] = mgrid

        return mgrids
