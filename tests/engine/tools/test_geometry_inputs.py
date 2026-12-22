from __future__ import annotations

import pytest
from pydantic import ValidationError

from cst_studio_cli.engine.tools.geometry.primitives import BrickInput, CylinderInput


def test_brick_input_validation_and_defaults() -> None:
    args = BrickInput.model_validate(
        {
            "project_path": "demo.cst",
            "name": "patch",
            "x_min": 0,
            "x_max": "L/2",
            "y_min": "0",
            "y_max": 10,
            "z_min": 0,
            "z_max": "h",
        }
    )
    assert args.component == "component1"
    assert args.material == "PEC"
    assert args.x_max == "L/2"
    assert args.y_max == 10

    with pytest.raises(ValidationError):
        BrickInput.model_validate({"project_path": "demo.cst", "name": "patch"})

    with pytest.raises(ValidationError):
        BrickInput.model_validate(
            {
                "project_path": "demo.cst",
                "name": "patch",
                "x_min": 0, "x_max": 1, "y_min": 0, "y_max": 1, "z_min": 0, "z_max": 1,
                "bogus": True,
            }
        )

    with pytest.raises(ValidationError):
        BrickInput.model_validate(
            {
                "project_path": "demo.cst",
                "name": "patch",
                "x_min": True, "x_max": 1, "y_min": 0, "y_max": 1, "z_min": 0, "z_max": 1,
            }
        )
    with pytest.raises(ValidationError):
        BrickInput.model_validate(
            {
                "project_path": "demo.cst",
                "name": "patch",
                "x_min": "L/2\nW", "x_max": 1, "y_min": 0, "y_max": 1, "z_min": 0, "z_max": 1,
            }
        )


def test_positive_dimension_validator() -> None:
    payload = {
        "project_path": "demo.cst",
        "name": "c1",
        "axis": "z",
        "outer_radius": "R",
        "range_min": 0,
        "range_max": 10,
    }
    args = CylinderInput.model_validate(payload)
    assert args.outer_radius == "R"
    assert args.inner_radius == 0

    with pytest.raises(ValidationError):
        CylinderInput.model_validate(dict(payload, outer_radius=-1))
    with pytest.raises(ValidationError):
        CylinderInput.model_validate(dict(payload, outer_radius=0))
    with pytest.raises(ValidationError):
        CylinderInput.model_validate(dict(payload, inner_radius=-0.5))
