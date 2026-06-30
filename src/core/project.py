"""Project loading.

A *project* couples declarative config (``config/projects/<id>.yaml``) with
project-specific Python logic (``src/projects/<id>/`` package). Core code never
imports a project directly — it goes through :func:`load_project`, so adding a
new project is purely additive and requires no changes to core.
"""
from __future__ import annotations

import importlib
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Optional

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
PROJECT_CONFIG_DIR = REPO_ROOT / "config" / "projects"


@dataclass
class Project:
    """Everything the pipeline needs to analyze threads for one project."""

    id: str
    config: dict[str, Any]
    intent_rules: ModuleType     # exposes classify(text) -> IntentMatch
    scoring_rules: ModuleType    # exposes WEIGHTS, THRESHOLDS, NOISE_KEYWORDS

    # --- convenience accessors over config ---
    @property
    def name(self) -> str:
        return self.config.get("name", self.id)

    @property
    def website(self) -> str:
        return self.config.get("website", "")

    def source_config(self, source: str) -> dict[str, Any]:
        return self.config.get("sources", {}).get(source, {})

    def community_rules(self, source: str, community: str) -> dict[str, Any]:
        """Optional per-community note from config (informational only)."""
        for c in self.source_config(source).get("communities", []):
            if c.get("name", "").lower() == community.lower():
                return c
        return {}


def load_project(project_id: str) -> Project:
    cfg_path = PROJECT_CONFIG_DIR / f"{project_id}.yaml"
    if not cfg_path.exists():
        raise FileNotFoundError(
            f"No project config at {cfg_path}. "
            f"Available: {[p.stem for p in PROJECT_CONFIG_DIR.glob('*.yaml')]}"
        )
    with cfg_path.open() as fh:
        config = yaml.safe_load(fh) or {}
    config.setdefault("id", project_id)

    base = f"src.projects.{project_id}"
    try:
        intent_rules = importlib.import_module(f"{base}.intent_rules")
        scoring_rules = importlib.import_module(f"{base}.scoring_rules")
    except ModuleNotFoundError as exc:  # pragma: no cover - config error path
        raise FileNotFoundError(
            f"Project '{project_id}' is missing a Python module: {exc}. "
            f"Expected package src/projects/{project_id}/ with "
            f"intent_rules.py and scoring_rules.py."
        ) from exc

    return Project(
        id=project_id,
        config=config,
        intent_rules=intent_rules,
        scoring_rules=scoring_rules,
    )


def list_projects() -> list[str]:
    return sorted(p.stem for p in PROJECT_CONFIG_DIR.glob("*.yaml"))
