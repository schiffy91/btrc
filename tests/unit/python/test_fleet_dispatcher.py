"""Contract tests for the declarative capability-based CI fleet dispatcher."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
FLEET_MOD_PATH = REPO / ".github/ci/fleet.py"


def _load_fleet_module():
    spec = importlib.util.spec_from_file_location("btrc_ci_fleet", FLEET_MOD_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_btrc_fleet_manifest_dispatches_all_jobs_for_owner(tmp_path: Path) -> None:
    fleet = _load_fleet_module()
    plan = fleet.plan_dispatch(
        REPO / ".github/ci/fleet.toml",
        tree_hash="deadbeef" * 5,
        nodes=fleet.default_owned_inventory(),
        receipts=fleet.ReceiptStore(tmp_path / "receipts"),
        actor=fleet.TRUSTED_OWNER,
    )
    assert plan["schema"] == 2
    assert plan["repo"] == "schiffy91/btrc"
    by_job = {entry["job"]: entry for entry in plan["plan"]}
    assert all(entry["action"] == "dispatch" for entry in plan["plan"])
    assert by_job["gpu-nvidia-cuda"]["node"] == "FRACTAL-NORTH"
    assert by_job["gpu-nvidia-cuda"]["locks"] == ["gpu:nvidia"]
    assert by_job["gpu-amd-wayland"]["node"] == "STEAM-DECK-OLED"
    assert by_job["macos-metal-ios"]["node"] == "M1-Max"
    assert by_job["linux-arm64"]["node"] == "hetzner-cax31"
    assert by_job["windows-x64-native"]["isolation"] == "vm-ephemeral"
    assert by_job["windows-x64-gpu"]["isolation"] == "vm-vfio"


def test_untrusted_actor_never_routes_to_owned_hardware(tmp_path: Path) -> None:
    fleet = _load_fleet_module()
    plan = fleet.plan_dispatch(
        REPO / ".github/ci/fleet.toml",
        tree_hash="cafebabe" * 5,
        nodes=fleet.default_owned_inventory(),
        receipts=fleet.ReceiptStore(tmp_path / "receipts"),
        actor="external-contributor",
    )
    for entry in plan["plan"]:
        assert entry.get("tier") != "owned"
        assert entry["node"] not in {"FRACTAL-NORTH", "M1-Max", "STEAM-DECK-OLED"}


def test_receipt_store_skips_identical_tree_and_invalidates_on_change(
    tmp_path: Path,
) -> None:
    fleet = _load_fleet_module()
    _, jobs = fleet.load_fleet_manifest(REPO / ".github/ci/fleet.toml")
    job = next(j for j in jobs if j.name == "unit-linux-x64")
    store = fleet.ReceiptStore(tmp_path / "receipts")
    tree_a = "11111111" * 5
    tree_b = "22222222" * 5

    assert not store.has_pass(job, tree_a)
    store.record_pass(job, tree_a, "FRACTAL-NORTH", 12.34)
    assert store.has_pass(job, tree_a)
    assert not store.has_pass(job, tree_b)

    plan_a = fleet.plan_dispatch(
        REPO / ".github/ci/fleet.toml",
        tree_hash=tree_a,
        nodes=fleet.default_owned_inventory(),
        receipts=store,
    )
    row_a = next(r for r in plan_a["plan"] if r["job"] == "unit-linux-x64")
    assert row_a["action"] == "skip-cached"

    plan_b = fleet.plan_dispatch(
        REPO / ".github/ci/fleet.toml",
        tree_hash=tree_b,
        nodes=fleet.default_owned_inventory(),
        receipts=store,
    )
    row_b = next(r for r in plan_b["plan"] if r["job"] == "unit-linux-x64")
    assert row_b["action"] == "dispatch"


def test_cost_tier_preference_owned_before_hetzner_before_cloud() -> None:
    fleet = _load_fleet_module()
    job = fleet.FleetJob(
        name="sandbox-x64",
        run="make test-fast",
        requires={"os": "linux", "arch": "x86_64", "isolation": "sandbox"},
        locks=(),
        resources={"cpus": 4, "ram_gib": 8},
    )
    nodes = [
        fleet.FleetNode(
            "aws-spot",
            "cloud-burst",
            {"os": ["linux"], "arch": ["x86_64"], "isolation": ["sandbox"]},
            16,
            32,
        ),
        fleet.FleetNode(
            "hetzner-x64",
            "hetzner",
            {"os": ["linux"], "arch": ["x86_64"], "isolation": ["sandbox"]},
            8,
            16,
        ),
        fleet.FleetNode(
            "FRACTAL-NORTH",
            "owned",
            {"os": ["linux"], "arch": ["x86_64"], "isolation": ["sandbox"]},
            16,
            62,
        ),
    ]
    chosen = fleet.select_node(job, nodes, actor=fleet.TRUSTED_OWNER)
    assert chosen is not None and chosen.name == "FRACTAL-NORTH"
    chosen_ext = fleet.select_node(job, nodes, actor="someone-else")
    assert chosen_ext is not None and chosen_ext.name == "hetzner-x64"


@pytest.mark.parametrize(
    "path",
    [
        REPO / ".github/ci/fleet.toml",
    ],
)
def test_manifest_schema_valid(path: Path) -> None:
    fleet = _load_fleet_module()
    repo, jobs = fleet.load_fleet_manifest(path)
    assert repo
    assert len(jobs) >= 1
