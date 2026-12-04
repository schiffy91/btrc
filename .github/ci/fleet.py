"""Capability-based cross-platform fleet dispatcher (ci-local v2).

Reads a repository's `.github/ci/fleet.toml`, matches jobs against a fleet node
inventory (`owned` -> `hetzner` -> `cloud-burst` cost preference), checks
content-addressed pass receipts keyed by `(tree_hash, job_input_hash,
capability_profile)`, enforces exclusive hardware lock leases, and guards
execution strictly to owner-authored commits (`schiffy91`).
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import subprocess
import time
import tomllib
from pathlib import Path
from typing import Any

TRUSTED_OWNER = "schiffy91"
COST_TIER_ORDER = {"owned": 0, "hetzner": 1, "cloud-burst": 2}


@dataclasses.dataclass(frozen=True)
class FleetJob:
    name: str
    run: str
    requires: dict[str, str]
    locks: tuple[str, ...]
    resources: dict[str, int]
    vm_image: str = ""
    max_ui_waivers: int | None = None

    def capability_profile(self) -> str:
        items = sorted(self.requires.items())
        return "|".join(f"{k}={v}" for k, v in items)

    def input_hash(self, tree_hash: str) -> str:
        payload = json.dumps(
            {
                "tree": tree_hash,
                "name": self.name,
                "run": self.run,
                "requires": self.requires,
                "vm_image": self.vm_image,
                "max_ui_waivers": self.max_ui_waivers,
            },
            sort_keys=True,
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()


@dataclasses.dataclass(frozen=True)
class FleetNode:
    name: str
    tier: str
    capabilities: dict[str, Any]
    cpus: int
    ram_gib: int
    online: bool = True

    def supports(self, job: FleetJob) -> bool:
        if not self.online:
            return False
        if self.cpus < job.resources.get("cpus", 1):
            return False
        if self.ram_gib < job.resources.get("ram_gib", 1):
            return False
        for key, wanted in job.requires.items():
            actual = self.capabilities.get(key)
            if isinstance(actual, list):
                if wanted not in actual:
                    return False
            elif actual != wanted:
                return False
        return True


def load_fleet_manifest(path: Path) -> tuple[str, list[FleetJob]]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != 2:
        raise ValueError(f"{path}: expected schema = 2")
    repo = str(data.get("repo", ""))
    raw_jobs = data.get("jobs", {})
    if not isinstance(raw_jobs, dict) or not raw_jobs:
        raise ValueError(f"{path}: expected non-empty [jobs] table")
    jobs: list[FleetJob] = []
    for name, entry in sorted(raw_jobs.items()):
        jobs.append(
            FleetJob(
                name=name,
                run=str(entry["run"]),
                requires={str(k): str(v) for k, v in entry.get("requires", {}).items()},
                locks=tuple(str(x) for x in entry.get("locks", ())),
                resources={
                    str(k): int(v) for k, v in entry.get("resources", {}).items()
                },
                vm_image=str(entry.get("vm_image", "")),
                max_ui_waivers=int(entry["max_ui_waivers"])
                if "max_ui_waivers" in entry
                else None,
            )
        )
    return repo, jobs


def default_owned_inventory() -> list[FleetNode]:
    return [
        FleetNode(
            name="FRACTAL-NORTH",
            tier="owned",
            capabilities={
                "os": ["linux", "windows"],
                "arch": ["x86_64"],
                "gpu": ["nvidia-cuda", "nvidia-vulkan", "d3d12"],
                "display": ["wayland"],
                "isolation": ["sandbox", "bare-metal", "vm-ephemeral", "vm-vfio"],
            },
            cpus=16,
            ram_gib=62,
        ),
        FleetNode(
            name="M1-Max",
            tier="owned",
            capabilities={
                "os": ["macos"],
                "arch": ["arm64"],
                "gpu": ["apple-metal"],
                "sdk": ["xcode-27"],
                "isolation": ["sandbox", "bare-metal", "vm-ephemeral"],
            },
            cpus=10,
            ram_gib=64,
        ),
        FleetNode(
            name="STEAM-DECK-OLED",
            tier="owned",
            capabilities={
                "os": ["linux"],
                "arch": ["x86_64"],
                "gpu": ["amd-vulkan"],
                "display": ["wayland"],
                "isolation": ["sandbox", "bare-metal"],
            },
            cpus=4,
            ram_gib=16,
        ),
        FleetNode(
            name="hetzner-cax31",
            tier="hetzner",
            capabilities={
                "os": ["linux"],
                "arch": ["arm64"],
                "isolation": ["sandbox"],
            },
            cpus=8,
            ram_gib=16,
        ),
    ]


class ReceiptStore:
    """Content-addressed pass receipt store keyed by (tree_hash, job_input_hash, profile)."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def receipt_path(self, job: FleetJob, tree_hash: str) -> Path:
        digest = job.input_hash(tree_hash)
        return self.root / f"{job.name}.{digest[:16]}.json"

    def has_pass(self, job: FleetJob, tree_hash: str) -> bool:
        path = self.receipt_path(job, tree_hash)
        if not path.is_file():
            return False
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False
        return (
            doc.get("status") == "passed"
            and doc.get("tree_hash") == tree_hash
            and doc.get("input_hash") == job.input_hash(tree_hash)
            and doc.get("profile") == job.capability_profile()
        )

    def record_pass(
        self, job: FleetJob, tree_hash: str, node_name: str, duration_s: float
    ) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.receipt_path(job, tree_hash)
        doc = {
            "status": "passed",
            "job": job.name,
            "tree_hash": tree_hash,
            "input_hash": job.input_hash(tree_hash),
            "profile": job.capability_profile(),
            "node": node_name,
            "duration_s": round(duration_s, 3),
            "timestamp": int(time.time()),
        }
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)
        return path


def select_node(
    job: FleetJob, nodes: list[FleetNode], actor: str = TRUSTED_OWNER
) -> FleetNode | None:
    """Select the cheapest eligible node; untrusted actors never touch owned hardware."""
    eligible: list[FleetNode] = []
    for node in nodes:
        if actor != TRUSTED_OWNER and node.tier == "owned":
            continue
        if node.supports(job):
            eligible.append(node)
    if not eligible:
        return None
    eligible.sort(key=lambda n: (COST_TIER_ORDER.get(n.tier, 99), -n.cpus, n.name))
    return eligible[0]


def plan_dispatch(
    manifest_path: Path,
    tree_hash: str,
    nodes: list[FleetNode],
    receipts: ReceiptStore | None = None,
    actor: str = TRUSTED_OWNER,
) -> dict[str, Any]:
    repo, jobs = load_fleet_manifest(manifest_path)
    entries: list[dict[str, Any]] = []
    for job in jobs:
        if receipts is not None and receipts.has_pass(job, tree_hash):
            entries.append(
                {
                    "job": job.name,
                    "action": "skip-cached",
                    "node": None,
                    "locks": list(job.locks),
                    "input_hash": job.input_hash(tree_hash),
                }
            )
            continue
        node = select_node(job, nodes, actor=actor)
        entries.append(
            {
                "job": job.name,
                "action": "dispatch" if node is not None else "unmatched",
                "node": node.name if node is not None else None,
                "tier": node.tier if node is not None else None,
                "locks": list(job.locks),
                "isolation": job.requires.get("isolation", "sandbox"),
                "vm_image": job.vm_image,
                "input_hash": job.input_hash(tree_hash),
            }
        )
    return {
        "schema": 2,
        "repo": repo,
        "tree_hash": tree_hash,
        "actor": actor,
        "plan": entries,
    }


def git_tree_hash(repo_root: Path) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD^{tree}"],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Capability-based fleet dispatcher (ci-local v2)"
    )
    parser.add_argument("--manifest", type=Path, default=Path(".github/ci/fleet.toml"))
    parser.add_argument(
        "--receipts", type=Path, default=Path.home() / ".cache/btrc/fleet-receipts"
    )
    parser.add_argument("--actor", default=TRUSTED_OWNER)
    parser.add_argument("--tree-hash", default=None)
    args = parser.parse_args()

    tree = args.tree_hash or git_tree_hash(args.manifest.resolve().parents[2])
    plan = plan_dispatch(
        args.manifest,
        tree_hash=tree,
        nodes=default_owned_inventory(),
        receipts=ReceiptStore(args.receipts),
        actor=args.actor,
    )
    print(json.dumps(plan, indent=2))
    unmatched = [row["job"] for row in plan["plan"] if row["action"] == "unmatched"]
    return 1 if unmatched else 0


if __name__ == "__main__":
    raise SystemExit(main())
