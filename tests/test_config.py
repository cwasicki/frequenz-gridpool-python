# License: MIT
# Copyright © 2025 Frequenz Energy-as-a-Service GmbH

"""Tests for the frequenz.lib.notebooks.config module."""

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from frequenz.client.assets.metrics import Bounds, Metric
from marshmallow import ValidationError
from pytest_mock import MockerFixture

from frequenz.gridpool.config import (
    AssetsConfig,
    ComponentTypeConfig,
    GridpoolConfig,
    MicrogridConfig,
    PVConfig,
    load_configs,
)

VALID_CONFIG: dict[str, dict[str, Any]] = {
    "1": {
        "name": "Test Grid",
        "gid": 1,
        "microgrid_id": 1,
        "ctype": {
            "pv": {"meter": [101, 102], "formula": {"AC_POWER_ACTIVE": "#12+#23"}},
            "battery": {
                "inverter": [201, 202, 203],
                "component": [301, 302, 303, 304, 305, 306],
            },
        },
        "pv": {
            "PV1": {"peak_power": 5000, "rated_power": 4500},
            "PV2": {"peak_power": 8000, "rated_power": 7000},
        },
        "battery": {
            "BAT1": {"capacity": 10000},
            "BAT2": {"capacity": 12000},
            "BAT3": {"capacity": 8000},
            "BAT4": {"capacity": 15000},
            "BAT5": {"capacity": 20000},
            "BAT6": {},
        },
    },
}


@pytest.fixture
def valid_microgrid_config() -> MicrogridConfig:
    """Fixture to provide a valid MicrogridConfig instance."""
    # pylint: disable=protected-access
    return MicrogridConfig._load_table_entries(VALID_CONFIG)[1]


def test_is_valid_type() -> None:
    """Test the validation of component types."""
    assert ComponentTypeConfig.is_valid_type("pv")
    assert not ComponentTypeConfig.is_valid_type("unknown")


def test_component_type_config_cids() -> None:
    """Test the retrieval of component IDs for various configurations."""
    config = ComponentTypeConfig(inverter=[1, 2, 3])
    assert config.cids() == [1, 2, 3]

    config = ComponentTypeConfig(meter=[4, 5], inverter=[1, 2, 3])
    assert config.cids() == [4, 5]


def test_microgrid_config_init(valid_microgrid_config: MicrogridConfig) -> None:
    """Test initialisation of MicrogridConfig with valid configuration data."""
    assert valid_microgrid_config.name == "Test Grid"
    pv_config = valid_microgrid_config.pv
    assert pv_config is not None
    pv_system = pv_config.get("PV1")
    assert pv_system is not None
    assert pv_system.peak_power == 5000


@pytest.mark.parametrize(
    "time",
    [
        datetime(2026, 1, 1),  # noqa: DTZ001
        datetime(2026, 1, 1, tzinfo=ZoneInfo("Europe/Berlin")),
    ],
)
def test_microgrid_operation_times_fixed_offset(time: datetime) -> None:
    """Operation times without a fixed UTC offset are rejected."""
    fixed = time.replace(tzinfo=timezone(timedelta(hours=1)))
    MicrogridConfig(microgrid_id=1, start_time=fixed, end_time=fixed)
    with pytest.raises(ValueError, match="Operation start must have a fixed"):
        MicrogridConfig(microgrid_id=1, start_time=time)
    with pytest.raises(ValueError, match="Operation end must have a fixed"):
        MicrogridConfig(microgrid_id=1, end_time=time)


def test_microgrid_config_component_types(
    valid_microgrid_config: MicrogridConfig,
) -> None:
    """Test retrieval of all component types in the configuration."""
    assert valid_microgrid_config.component_types() == ["pv", "battery"]


def test_microgrid_config_component_type_ids(
    valid_microgrid_config: MicrogridConfig,
) -> None:
    """Test retrieval of component IDs for a given component type."""
    assert valid_microgrid_config.component_type_ids("pv") == [101, 102]
    assert valid_microgrid_config.component_type_ids("battery") == [201, 202, 203]
    assert valid_microgrid_config.component_type_ids("battery", "inverter") == [
        201,
        202,
        203,
    ]
    assert valid_microgrid_config.component_type_ids("battery", "component") == [
        301,
        302,
        303,
        304,
        305,
        306,
    ]

    with pytest.raises(ValueError):
        valid_microgrid_config.component_type_ids("unknown")


def test_microgrid_config_formula(valid_microgrid_config: MicrogridConfig) -> None:
    """Test retrieval of formula for a given component type and metric."""
    assert valid_microgrid_config.formula("pv", "AC_POWER_ACTIVE") == "#12+#23"

    with pytest.raises(ValueError):
        valid_microgrid_config.formula("pv", "INVALID_METRIC")


def test_load_configs(mocker: MockerFixture) -> None:
    """Test loading configurations for multiple microgrids from mock TOML files."""
    toml_data = """
    assets.microgrids.1.microgrid_id = 1
    assets.microgrids.1.name = "Test Grid"
    assets.microgrids.1.gid = 1
    assets.microgrids.1.ctype.pv.meter = [101, 102]
    assets.microgrids.1.ctype.battery.inverter = [201, 202, 203]
    assets.microgrids.1.ctype.battery.component = [301, 302, 303, 304, 305, 306]
    assets.microgrids.1.pv.PV1.peak_power = 5000
    assets.microgrids.1.pv.PV1.rated_power = 4500
    assets.microgrids.1.pv.PV2.peak_power = 8000
    assets.microgrids.1.pv.PV2.rated_power = 7000
    assets.microgrids.1.battery.BAT1.capacity = 10000
    assets.microgrids.1.battery.BAT1.rated_power = 5000
    """
    mock_file = mocker.mock_open(read_data=toml_data.encode("utf-8"))
    mocker.patch("pathlib.Path.open", mock_file)
    mocker.patch("pathlib.Path.is_file", mocker.Mock(return_value=True))
    configs = AssetsConfig.load_from_files(Path("mock_path.toml")).microgrids

    assert 1 in configs
    assert configs[1].name == "Test Grid"

    pv_config = configs[1].pv
    assert pv_config is not None
    pv_system = pv_config.get("PV1")
    assert pv_system is not None
    assert pv_system.peak_power == 5000

    battery_config = configs[1].battery
    assert battery_config is not None
    battery_system = battery_config.get("BAT1")
    assert battery_system is not None
    assert battery_system.capacity == 10000
    assert battery_system.rated_power == 5000


def _assert_optional_field(value: float | None, expected: float) -> None:
    """Validate an optional field.

    Args:
        value: The optional field value to check.
        expected: The expected value to assert if `value` is not None.

    Raises:
        AssertionError: If `value` is not None and does not match `expected`.
    """
    if value is not None:
        if value != expected:
            raise AssertionError(f"Expected {expected}, got {value}")


_PREFIXED_TOML = """
assets.microgrids.1.microgrid_id = 1
assets.microgrids.1.name = "Test Grid"
assets.microgrids.1.ctype.pv.meter = [101, 102]
"""


def _write(tmp_path: Path, name: str, text: str) -> Path:
    """Write `text` to `name` under `tmp_path` and return the path."""
    path = tmp_path / name
    path.write_text(text)
    return path


def test_load_prefixed(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Entries under `assets.microgrids` load without a deprecation warning."""
    configs = AssetsConfig.load_from_files(
        _write(tmp_path, "prefixed.toml", _PREFIXED_TOML)
    ).microgrids

    assert configs[1].name == "Test Grid"
    assert configs[1].component_type_ids("pv") == [101, 102]
    assert "deprecated" not in caplog.text


def test_load_ignores_keys_outside_assets(tmp_path: Path) -> None:
    """Top-level keys next to `assets` are ignored; only `assets` is read."""
    path = _write(
        tmp_path,
        "mixed.toml",
        _PREFIXED_TOML + '2.microgrid_id = 2\n2.name = "Other Grid"\n',
    )

    configs = AssetsConfig.load_from_files(path).microgrids

    assert set(configs) == {1}
    assert configs[1].name == "Test Grid"


def test_load_assets_without_microgrids(tmp_path: Path) -> None:
    """An `assets` table without microgrids yields no configs and no warning."""
    path = _write(tmp_path, "other.toml", 'assets.gridpool.7.name = "GP"\n')

    assert not AssetsConfig.load_from_files(path).microgrids


async def test_merge_ignores_a_non_assets_override(tmp_path: Path) -> None:
    """An override file with no `assets` table contributes nothing to the merge."""
    base = _write(tmp_path, "base.toml", _PREFIXED_TOML)
    override = _write(tmp_path, "override.toml", '[app]\nname = "consumer"\n')

    configs = (
        await load_configs(default_files=base, override_files=override)
    ).microgrids

    assert configs[1].name == "Test Grid"
    assert configs[1].component_type_ids("pv") == [101, 102]


def test_load_from_files_layers_fields(tmp_path: Path) -> None:
    """Later files override fields without replacing the microgrid entry."""
    base = _write(tmp_path, "base.toml", _PREFIXED_TOML)
    override = _write(
        tmp_path,
        "override.toml",
        "assets.microgrids.1.microgrid_id = 1\n"
        'assets.microgrids.1.name = "Renamed"\n',
    )

    configs = AssetsConfig.load_from_files([base, override]).microgrids

    assert configs[1].name == "Renamed"
    assert configs[1].component_type_ids("pv") == [101, 102]


def test_assets_config_rejects_mismatched_id() -> None:
    """An entry filed under the wrong ID is rejected wherever it is loaded."""
    with pytest.raises(ValueError, match="Microgrid ID mismatch"):
        AssetsConfig.Schema().load({"microgrids": {"23": {"microgrid_id": 99}}})


def test_gridpool_names_its_owning_enterprise() -> None:
    """A gridpool entry records the enterprise that owns it, keyed by its ID."""
    config = AssetsConfig.Schema().load(
        {"gridpools": {"80": {"gridpool_id": 80, "enterprise_id": 42}}}
    )
    assert config.gridpools[80] == GridpoolConfig(gridpool_id=80, enterprise_id=42)
    assert config.find_enterprise(80) == 42


def test_find_enterprise_unknown_gridpool_is_none() -> None:
    """Looking up a gridpool with no entry yields `None`, not an error."""
    assert AssetsConfig().find_enterprise(999) is None


def test_gridpool_rejects_mismatched_id() -> None:
    """A gridpool filed under the wrong ID is rejected."""
    with pytest.raises(ValueError, match="Gridpool ID mismatch"):
        AssetsConfig.Schema().load(
            {"gridpools": {"80": {"gridpool_id": 99, "enterprise_id": 42}}}
        )


def test_gridpool_requires_an_enterprise() -> None:
    """A gridpool must name its enterprise; the invariant is not optional."""
    with pytest.raises(ValidationError, match="enterprise_id"):
        AssetsConfig.Schema().load({"gridpools": {"80": {"gridpool_id": 80}}})


def test_find_enterprise_requires_a_gridpool_entry() -> None:
    """Related microgrids are not an authoritative source for lookup."""
    config = AssetsConfig.Schema().load(
        {
            "microgrids": {"10": {"microgrid_id": 10, "enterprise_id": 7}},
            "relations": {"G80M10": {"gridpool_id": 80, "microgrid_id": 10}},
        }
    )
    assert config.find_enterprise(80) is None


def test_find_enterprise_reads_the_gridpool_entry() -> None:
    """The configured gridpool enterprise is authoritative for lookup."""
    config = AssetsConfig.Schema().load(
        {
            "gridpools": {"80": {"gridpool_id": 80, "enterprise_id": 42}},
            "microgrids": {"10": {"microgrid_id": 10, "enterprise_id": 7}},
            "relations": {"G80M10": {"gridpool_id": 80, "microgrid_id": 10}},
        }
    )
    assert config.find_enterprise(80) == 42


def test_find_enterprise_ignores_disagreeing_microgrids() -> None:
    """Lookup is independent of whole-document validation."""
    config = AssetsConfig.Schema().load(
        {
            "gridpools": {"80": {"gridpool_id": 80, "enterprise_id": 7}},
            "microgrids": {
                "10": {"microgrid_id": 10, "enterprise_id": 7},
                "11": {"microgrid_id": 11, "enterprise_id": 8},
            },
            "relations": {
                "G80M10": {"gridpool_id": 80, "microgrid_id": 10},
                "G80M11": {"gridpool_id": 80, "microgrid_id": 11},
            },
        }
    )
    assert config.find_enterprise(80) == 7


def _gridpool_relation(gridpool_id: int, microgrid_id: int) -> dict[str, Any]:
    """Return a minimal gridpool-to-microgrid relation with a delivery area."""
    return {
        f"G{gridpool_id}M{microgrid_id}": {
            "gridpool_id": gridpool_id,
            "microgrid_id": microgrid_id,
            "delivery_area": {"code": "10YDE-RWENET---I"},
        }
    }


def test_check_rejects_a_declared_enterprise_the_microgrids_contradict() -> None:
    """A `gridpools` enterprise must match what the gridpool's microgrids imply."""
    config = AssetsConfig.Schema().load(
        {
            "gridpools": {"80": {"gridpool_id": 80, "enterprise_id": 42}},
            "microgrids": {"10": {"microgrid_id": 10, "enterprise_id": 7}},
            "relations": _gridpool_relation(80, 10),
        }
    )
    with pytest.raises(ValueError, match="declared enterprise 42 disagrees"):
        config.check()


def test_check_passes_when_declared_matches_the_microgrids() -> None:
    """A declared enterprise agreeing with the microgrids is accepted."""
    config = AssetsConfig.Schema().load(
        {
            "gridpools": {"80": {"gridpool_id": 80, "enterprise_id": 7}},
            "microgrids": {"10": {"microgrid_id": 10, "enterprise_id": 7}},
            "relations": _gridpool_relation(80, 10),
        }
    )
    config.check()


def test_check_rejects_a_gridpool_whose_microgrids_disagree() -> None:
    """The one-enterprise invariant is enforced across the whole document."""
    config = AssetsConfig.Schema().load(
        {
            "microgrids": {
                "10": {"microgrid_id": 10, "enterprise_id": 7},
                "11": {"microgrid_id": 11, "enterprise_id": 8},
            },
            "relations": _gridpool_relation(80, 10) | _gridpool_relation(80, 11),
        }
    )
    with pytest.raises(ValueError, match="disagree on the owning enterprise"):
        config.check()


def test_microgrid_delivery_area_removed() -> None:
    """Delivery areas live on topology relations, not on a microgrid."""
    with pytest.raises(ValidationError, match="Unknown field"):
        AssetsConfig.Schema().load(
            {"microgrids": {"23": {"microgrid_id": 23, "delivery_area": "area"}}}
        )


def test_assets_config_warns_on_unknown_entities(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Entity tables this version does not know are skipped, but reported."""
    path = _write(
        tmp_path, "future.toml", _PREFIXED_TOML + 'assets.gridpool.7.name = "GP"\n'
    )

    with caplog.at_level(logging.WARNING):
        config = AssetsConfig.load_from_files(path)

    assert sorted(config.microgrids) == [1]
    assert "gridpool" in caplog.text


_AT = datetime(2026, 6, 1, tzinfo=timezone.utc)
_NOT_FIXED = [
    datetime(2026, 1, 1),  # noqa: DTZ001
    datetime(2026, 1, 1, tzinfo=ZoneInfo("Europe/Berlin")),
]


def _assets(**entry: Any) -> AssetsConfig:
    """Build a config holding microgrid 1 from its table entry fields."""
    config = AssetsConfig.Schema().load(
        {"microgrids": {"1": {"microgrid_id": 1, **entry}}}
    )
    assert isinstance(config, AssetsConfig)
    return config


def test_assets() -> None:
    """Asset entries are looked up by type, empty if unset."""
    microgrid = _assets(pv={"1": {"rated_power": 500}}).microgrids[1]
    assert list(microgrid.assets("pv")) == ["1"]
    assert not microgrid.assets("battery")


def test_rated_bounds_unknown_microgrid() -> None:
    """An unknown microgrid has no known rating."""
    assert _assets().rated_bounds("pv", at=_AT, microgrid_id=2) is None


def test_rated_bounds_none() -> None:
    """A site without the asset types has zero bounds."""
    assert _assets().rated_bounds(["pv", "battery"], at=_AT, microgrid_id=1) == Bounds(
        lower=0.0, upper=0.0
    )


def test_rated_bounds_all_rated() -> None:
    """Generators bound feed-in only, batteries both directions."""
    assets = _assets(
        pv={"1": {"rated_power": 500}, "2": {"rated_power": 100}},
        battery={"1": {"rated_power": 200}},
    )
    assert assets.rated_bounds("pv", at=_AT, microgrid_id=1) == Bounds(
        lower=-600.0, upper=0.0
    )
    assert assets.rated_bounds("battery", at=_AT, microgrid_id=1) == Bounds(
        lower=-200.0, upper=200.0
    )
    assert assets.rated_bounds(["pv", "battery"], at=_AT, microgrid_id=1) == Bounds(
        lower=-800.0, upper=200.0
    )


def test_rated_bounds_one_unrated() -> None:
    """One installed asset without a rating makes the result unknown."""
    assets = _assets(
        pv={"1": {"rated_power": 500}},
        battery={"1": {"rated_power": 200}, "2": {"capacity": 400}},
    )
    assert assets.rated_bounds("pv", at=_AT, microgrid_id=1) is not None
    assert assets.rated_bounds(["pv", "battery"], at=_AT, microgrid_id=1) is None


def test_rated_bounds_zero_rating() -> None:
    """A rating of zero counts as no rating."""
    assets = _assets(pv={"1": {"rated_power": 500}, "2": {"rated_power": 0}})
    assert assets.rated_bounds("pv", at=_AT, microgrid_id=1) is None


def test_rated_bounds_ctype_without_assets() -> None:
    """A component type without assets makes the result unknown."""
    assets = _assets(ctype={"battery": {"meter": [1]}})
    assert assets.rated_bounds("pv", at=_AT, microgrid_id=1) == Bounds(
        lower=0.0, upper=0.0
    )
    assert assets.rated_bounds("battery", at=_AT, microgrid_id=1) is None


def test_rated_bounds_installed_at() -> None:
    """Only assets installed at the instant count, unrated or not."""
    assets = _assets(
        pv={
            "old": {
                "rated_power": 100,
                "end_time": datetime(2026, 1, 1, tzinfo=timezone.utc),
            },
            "now": {
                "rated_power": 200,
                "start_time": datetime(2026, 1, 1, tzinfo=timezone.utc),
            },
            "new": {"start_time": datetime(2027, 1, 1, tzinfo=timezone.utc)},
        },
    )
    assert assets.rated_bounds("pv", at=_AT, microgrid_id=1) == Bounds(
        lower=-200.0, upper=0.0
    )


def test_rated_bounds_wind_turbines() -> None:
    """A wind entry's rating counts once per turbine."""
    assets = _assets(wind={"1": {"rated_power": 3000, "number_of_turbines": 2}})
    assert assets.rated_bounds("wind", at=_AT, microgrid_id=1) == Bounds(
        lower=-6000.0, upper=0.0
    )


def test_rated_bounds_wind_unrated() -> None:
    """An unrated wind entry makes the result unknown."""
    assets = _assets(wind={"1": {"number_of_turbines": 2}})
    assert assets.rated_bounds("wind", at=_AT, microgrid_id=1) is None


def test_rated_bounds_installation_period_ends() -> None:
    """An asset counts from its start time and not at its end time."""
    assets = _assets(
        pv={
            "starts": {"rated_power": 100, "start_time": _AT},
            "ends": {"rated_power": 200, "end_time": _AT},
        },
    )
    assert assets.rated_bounds("pv", at=_AT, microgrid_id=1) == Bounds(
        lower=-100.0, upper=0.0
    )


def test_rated_bounds_ctype_without_installed_assets() -> None:
    """A component type whose assets are all removed makes the result unknown."""
    assets = _assets(
        ctype={"pv": {"meter": [1]}},
        pv={"old": {"rated_power": 100, "end_time": _AT}},
    )
    assert assets.rated_bounds("pv", at=_AT, microgrid_id=1) is None


def test_rated_bounds_repeated_type() -> None:
    """A type given twice counts once."""
    assets = _assets(pv={"1": {"rated_power": 100}})
    assert assets.rated_bounds(["pv", "pv"], at=_AT, microgrid_id=1) == Bounds(
        lower=-100.0, upper=0.0
    )


def test_rated_bounds_metric() -> None:
    """Active power is the default metric; others are rejected."""
    assets = _assets(pv={"1": {"rated_power": 100}})
    assert assets.rated_bounds(
        "pv", at=_AT, microgrid_id=1, metric=Metric.AC_POWER_ACTIVE
    ) == assets.rated_bounds("pv", at=_AT, microgrid_id=1)
    with pytest.raises(ValueError, match="Unsupported metric: DC_POWER"):
        assets.rated_bounds("pv", at=_AT, microgrid_id=1, metric=Metric.DC_POWER)


@pytest.mark.parametrize("time", _NOT_FIXED)
def test_rated_bounds_instant_not_fixed(time: datetime) -> None:
    """An instant without a fixed UTC offset is rejected."""
    with pytest.raises(ValueError, match="Instant must have a fixed"):
        _assets().rated_bounds("pv", at=time, microgrid_id=1)


@pytest.mark.parametrize("bound", ["start_time", "end_time"])
@pytest.mark.parametrize("time", _NOT_FIXED)
def test_asset_installation_time_not_fixed(bound: str, time: datetime) -> None:
    """An installation time without a fixed UTC offset is rejected."""
    with pytest.raises(ValueError, match="must have a fixed UTC offset"):
        _assets(pv={"1": {bound: time}})


@pytest.mark.parametrize("asset_type", ["pv", "wind", "battery"])
def test_asset_negative_rated_power(asset_type: str) -> None:
    """A negative rating is rejected."""
    with pytest.raises(ValueError, match="must not be negative"):
        _assets(**{asset_type: {"1": {"rated_power": -1}}})


def test_asset_no_turbines() -> None:
    """A wind entry without turbines is rejected."""
    with pytest.raises(ValueError, match="at least 1"):
        _assets(wind={"1": {"number_of_turbines": 0}})


@pytest.mark.parametrize("end", [_AT, _AT - timedelta(days=1)])
def test_asset_installation_ends_before_start(end: datetime) -> None:
    """An installation period ending at or before its start is rejected."""
    with pytest.raises(ValueError, match="at or before"):
        _assets(pv={"1": {"start_time": _AT, "end_time": end}})


@pytest.mark.parametrize("time", _NOT_FIXED)
def test_asset_installed_instant_not_fixed(time: datetime) -> None:
    """An instant without a fixed UTC offset is rejected."""
    with pytest.raises(ValueError, match="Instant must have a fixed"):
        PVConfig().is_installed(time)
