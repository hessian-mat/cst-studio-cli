from __future__ import annotations

from typing import Any

import pytest

from pydantic import ValidationError

from cst_studio_cli.engine.tools.registry import ToolContext, get_tool
from cst_studio_cli.engine.vba import validate_vba_input


class FakeModeler:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, float | None]] = []

    def add_to_history(self, name: str, code: str, timeout: float | None = None) -> None:
        self.calls.append((name, code, timeout))


class FakeProject:
    def __init__(self) -> None:
        self.modeler = FakeModeler()


def run_tool(
    name: str, payload: dict[str, Any]
) -> tuple[dict[str, Any], list[tuple[str, str, float | None]]]:
    tool_def = get_tool(name)
    args = tool_def.input_model.model_validate(payload)
    project = FakeProject()
    ctx = ToolContext(project=project)
    result = tool_def.handler(args, ctx)
    calls = project.modeler.calls
    for _, code, _ in calls:
        validate_vba_input(code)
    return result, calls


BASE = {"project_path": "demo.cst"}


def test_create_brick_execute() -> None:
    payload = {
        **BASE,
        "name": "patch",
        "component": "antenna",
        "material": "PEC",
        "x_min": 0,
        "x_max": "L/2",
        "y_min": 0,
        "y_max": 10,
        "z_min": 0,
        "z_max": "h",
    }
    expected = (
        "With Brick\n"
        "  .Reset\n"
        '  .Name "patch"\n'
        '  .Component "antenna"\n'
        '  .Material "PEC"\n'
        '  .Xrange "0", "L/2"\n'
        '  .Yrange "0", "10"\n'
        '  .Zrange "0", "h"\n'
        "  .Create\n"
        "End With"
    )
    result, calls = run_tool("geometry-create-brick", payload)
    assert result["steps"] == [
        {"history_name": "Define Brick:patch", "entrypoint": "modeler.add_to_history"}
    ]
    assert calls == [("Define Brick:patch", expected, 30.0)]


def test_cylinder_cone_sphere_torus_ecylinder() -> None:
    _, calls = run_tool(
        "geometry-create-cylinder",
        {
            **BASE,
            "name": "c1",
            "axis": "z",
            "outer_radius": "R",
            "range_min": 0,
            "range_max": "h",
        },
    )
    assert calls[0][0] == "Define Cylinder:c1"
    assert calls[0][1] == (
        "With Cylinder\n"
        "  .Reset\n"
        '  .Name "c1"\n'
        '  .Component "component1"\n'
        '  .Material "PEC"\n'
        '  .Axis "z"\n'
        '  .Outerradius "R"\n'
        '  .Innerradius "0"\n'
        '  .Xcenter "0"\n'
        '  .Ycenter "0"\n'
        '  .Zcenter "0"\n'
        '  .Zrange "0", "h"\n'
        '  .Segments "0"\n'
        "  .Create\n"
        "End With"
    )

    _, calls = run_tool(
        "geometry-create-cone",
        {
            **BASE,
            "name": "k1",
            "axis": "x",
            "bottom_radius": 2,
            "top_radius": 0,
            "range_min": 0,
            "range_max": 10,
        },
    )
    assert calls[0][0] == "Define Cone:k1"
    code = calls[0][1]
    assert '  .Axis "x"' in code
    assert '  .Bottomradius "2"' in code
    assert '  .Topradius "0"' in code
    assert '  .Xrange "0", "10"' in code

    _, calls = run_tool(
        "geometry-create-sphere",
        {**BASE, "name": "s1", "radius": "r"},
    )
    assert calls[0][0] == "Define Sphere:s1"
    assert calls[0][1] == (
        "With Sphere\n"
        "  .Reset\n"
        '  .Name "s1"\n'
        '  .Component "component1"\n'
        '  .Material "PEC"\n'
        '  .Axis "z"\n'
        '  .CenterRadius "r"\n'
        '  .TopRadius "0"\n'
        '  .BottomRadius "0"\n'
        '  .Center "0", "0", "0"\n'
        '  .Segments "0"\n'
        "  .Create\n"
        "End With"
    )

    _, calls = run_tool(
        "geometry-create-torus",
        {**BASE, "name": "t1", "axis": "z", "outer_radius": 10, "inner_radius": 2},
    )
    assert calls[0][0] == "Define Torus:t1"
    code = calls[0][1]
    assert '  .OuterRadius "10"' in code
    assert '  .InnerRadius "2"' in code
    assert "  .Create\nEnd With" in code

    _, calls = run_tool(
        "geometry-create-ecylinder",
        {
            **BASE,
            "name": "e1",
            "axis": "z",
            "x_radius": 3,
            "y_radius": 2,
            "range_min": 0,
            "range_max": 10,
        },
    )
    assert calls[0][0] == "Define ECylinder:e1"
    code = calls[0][1]
    assert code.startswith("With ECylinder\n  .Reset\n")
    assert '  .XRadius "3"' in code
    assert '  .YRadius "2"' in code
    assert '  .Zrange "0", "10"' in code


def test_create_wire_steps() -> None:
    payload = {
        **BASE,
        "name": "w1",
        "radius": 0.5,
        "start_x": 0, "start_y": 0, "start_z": 0,
        "end_x": 10, "end_y": 0, "end_z": 0,
    }
    result, calls = run_tool("geometry-create-wire", payload)
    labels = [call[0] for call in calls]
    assert labels == ["Define Wire:w1", "Rotate:w1:y", "Translate:w1"]
    assert [step["history_name"] for step in result["steps"]] == labels
    cylinder = calls[0][1]
    assert cylinder.startswith("With Cylinder\n")
    assert '  .Zrange "0", "10"' in cylinder
    rotate = calls[1][1]
    assert '  .Name "component1:w1"' in rotate
    assert '  .Angle "0", "90", "0"' in rotate
    translate = calls[2][1]
    assert '  .Vector "0", "0", "0"' in translate
    assert '  .Transform "Shape", "Translate"' in translate

    # Vertical wire needs no rotations.
    vertical = dict(payload, end_x=0, end_z=10)
    _, calls = run_tool("geometry-create-wire", vertical)
    assert [call[0] for call in calls] == ["Define Wire:w1", "Translate:w1"]

    # Zero-length wire is rejected
    with pytest.raises(ValueError):
        run_tool("geometry-create-wire", {**payload, "end_x": 0, "end_y": 0, "end_z": 0})


def test_component_rectangle_polygon_curve_face() -> None:
    _, calls = run_tool("geometry-create-component", {**BASE, "name": "gnd"})
    assert calls[0] == ("create component: gnd", 'Component.New "gnd"', 30.0)

    _, calls = run_tool(
        "geometry-create-rectangle",
        {**BASE, "name": "r1", "x_min": 0, "x_max": "W", "y_min": 0, "y_max": "H"},
    )
    assert calls[0][0] == "Define Rectangle:r1"
    assert calls[0][1] == (
        "With Rectangle\n"
        "  .Reset\n"
        '  .Name "r1"\n'
        '  .Curve "Curves"\n'
        '  .Xrange "0", "W"\n'
        '  .Yrange "0", "H"\n'
        "  .Create\n"
        "End With"
    )

    _, calls = run_tool(
        "geometry-create-polygon",
        {
            **BASE,
            "name": "p1",
            "points": [[0, 0, 0], ["W", 0, 0]],
        },
    )
    assert calls[0][0] == "Define Polygon3D: p1"
    assert calls[0][1] == (
        "With Polygon3D\n"
        "  .Reset\n"
        "  .Version 10\n"
        '  .Name "p1"\n'
        '  .Curve "Curves"\n'
        '  .Point "0", "0", "0"\n'
        '  .Point "W", "0", "0"\n'
        "  .Create\n"
        "End With"
    )

    _, calls = run_tool(
        "geometry-create-curve",
        {
            **BASE,
            "name": "c1",
            "law_x": "cos(t)",
            "law_y": "sin(t)",
            "law_z": "0",
            "param_start": 0,
            "param_end": "2*pi",
        },
    )
    assert calls[0][0] == "Define AnalyticalCurve: c1"
    code = calls[0][1]
    assert '  .LawX "cos(t)"' in code
    assert '  .ParameterRange "0", "2*pi"' in code

    _, calls = run_tool(
        "geometry-create-face",
        {**BASE, "name": "f1", "curve": "Curves:c1"},
    )
    assert calls[0][0] == "Define Face:f1"
    assert calls[0][1] == (
        "With CoverCurve\n"
        "  .Reset\n"
        '  .Name "f1"\n'
        '  .Component "component1"\n'
        '  .Curve "Curves:c1"\n'
        "  .Create\n"
        "End With"
    )
    _, calls = run_tool(
        "geometry-create-face",
        {**BASE, "name": "f2", "curve": "rect1"},
    )
    assert '  .Curve "Curves:rect1"' in calls[0][1]
    with pytest.raises(ValidationError):
        run_tool(
            "geometry-create-face",
            {**BASE, "name": "f3", "curves": ["c1"]},
        )


def test_create_curve_items() -> None:
    _, calls = run_tool(
        "geometry-create-line",
        {**BASE, "name": "l1", "x1": -5, "y1": 0, "x2": 5, "y2": 0},
    )
    assert calls[0][0] == "Define Line:l1"
    assert calls[0][1] == (
        "With Line\n"
        "  .Reset\n"
        '  .Name "l1"\n'
        '  .Curve "Curves"\n'
        '  .X1 "-5"\n'
        '  .Y1 "0"\n'
        '  .X2 "5"\n'
        '  .Y2 "0"\n'
        "  .Create\n"
        "End With"
    )

    _, calls = run_tool(
        "geometry-create-circle",
        {**BASE, "name": "c1", "radius": 2, "center_x": 1, "center_y": 2, "segments": 6},
    )
    assert calls[0][0] == "Define Circle:c1"
    assert calls[0][1] == (
        "With Circle\n"
        "  .Reset\n"
        '  .Name "c1"\n'
        '  .Curve "Curves"\n'
        '  .Radius "2"\n'
        '  .Xcenter "1"\n'
        '  .Ycenter "2"\n'
        '  .Segments "6"\n'
        "  .Create\n"
        "End With"
    )
    with pytest.raises(ValidationError):
        run_tool("geometry-create-circle", {**BASE, "name": "bad", "radius": 2, "segments": 2})

    _, calls = run_tool(
        "geometry-create-ellipse",
        {**BASE, "name": "e1", "x_radius": 3, "y_radius": 1.5, "center_y": 5},
    )
    assert calls[0][0] == "Define Ellipse:e1"
    assert calls[0][1] == (
        "With Ellipse\n"
        "  .Reset\n"
        '  .Name "e1"\n'
        '  .Curve "Curves"\n'
        '  .XRadius "3"\n'
        '  .YRadius "1.5"\n'
        '  .Xcenter "0"\n'
        '  .Ycenter "5"\n'
        '  .Segments "0"\n'
        "  .Create\n"
        "End With"
    )

    _, calls = run_tool(
        "geometry-create-arc",
        {
            **BASE,
            "name": "a1",
            "center_y": 12,
            "x1": 2,
            "y1": 12,
            "x2": 0,
            "y2": 14,
            "orientation": "clockwise",
        },
    )
    assert calls[0][0] == "Define Arc:a1"
    assert calls[0][1] == (
        "With Arc\n"
        "  .Reset\n"
        '  .Name "a1"\n'
        '  .Curve "Curves"\n'
        '  .Orientation "Clockwise"\n'
        '  .Xcenter "0"\n'
        '  .Ycenter "12"\n'
        '  .X1 "2"\n'
        '  .Y1 "12"\n'
        '  .X2 "0"\n'
        '  .Y2 "14"\n'
        "  .Create\n"
        "End With"
    )

    _, calls = run_tool(
        "geometry-create-spline",
        {**BASE, "name": "s1", "points": [[0, 10], ["a", 12], [4, 10]]},
    )
    assert calls[0][0] == "Define Spline:s1"
    assert calls[0][1] == (
        "With Spline\n"
        "  .Reset\n"
        '  .Name "s1"\n'
        '  .Curve "Curves"\n'
        '  .Point "0", "10"\n'
        '  .LineTo "a", "12"\n'
        '  .LineTo "4", "10"\n'
        "  .Create\n"
        "End With"
    )
    with pytest.raises(ValidationError):
        run_tool("geometry-create-spline", {**BASE, "name": "bad", "points": [[0, 0]]})


def test_edge_curve_projection_and_thicken_sheet() -> None:
    _, calls = run_tool(
        "geometry-create-edge-curve",
        {
            **BASE,
            "name": "ec1",
            "edges": ["component1:b1@-6,-4,-1.5", "component1:b1:140:90"],
        },
    )
    assert [call[0] for call in calls] == [
        "Pick:edge curve edges",
        "Define EdgeCurve:ec1",
        "Clear picks",
    ]
    assert calls[0][1] == (
        "Pick.ClearAllPicks\n"
        'Pick.PickEdgeFromPoint "component1:b1", -6, -4, -1.5\n'
        'Pick.PickEdgeFromId "component1:b1", "140", "90"'
    )
    assert calls[1][1] == (
        "With EdgeCurve\n"
        "  .Reset\n"
        '  .Name "ec1"\n'
        '  .Curve "Curves"\n'
        "  .Create\n"
        "End With"
    )
    assert calls[2][1] == "Pick.ClearAllPicks"
    for bad in (
        {"name": "ec", "edges": []},
        {"name": "ec", "edges": ["component1:b1:140"]},
        {"name": "ec", "edges": ["component1:b1@0,0"]},
        {"name": "ec", "edges": ["b1@0,0,0"]},
    ):
        with pytest.raises(ValidationError):
            run_tool("geometry-create-edge-curve", {**BASE, **bad})

    _, calls = run_tool(
        "geometry-project",
        {
            **BASE,
            "curves": ["Curves:l1", "line2"],
            "target_solid": "component1:b2",
        },
    )
    assert calls[0][0] == "Project curves:component1:b2"
    assert calls[0][1] == (
        "With Projection\n"
        "  .Reset\n"
        '  .Name "Curves:l1"\n'
        '  .AddName "Curves:line2"\n'
        '  .TargetSolid "component1:b2"\n'
        '  .EmbedInTarget "False"\n'
        '  .DeleteCurve "False"\n'
        "  .Project\n"
        "End With"
    )
    with pytest.raises(ValidationError):
        run_tool(
            "geometry-project",
            {
                **BASE,
                "curves": ["l1"],
                "target_solid": "component1:b2",
                "delete_curve": True,
            },
        )

    _, calls = run_tool(
        "geometry-thicken-sheet",
        {**BASE, "solid": "component1:sheet1", "thickness": "2*t"},
    )
    assert calls[0][0] == "Thicken sheet:component1:sheet1"
    assert calls[0][1] == (
        'Solid.ThickenSheetAdvanced "component1:sheet1", "Centered", "2*t", True'
    )
    _, calls = run_tool(
        "geometry-thicken-sheet",
        {
            **BASE,
            "solid": "component1:sheet1",
            "thickness": 1,
            "side": "outside",
            "clear_picks": False,
        },
    )
    assert calls[0][1] == (
        'Solid.ThickenSheetAdvanced "component1:sheet1", "Outside", "1", False'
    )
    with pytest.raises(ValidationError):
        run_tool(
            "geometry-thicken-sheet",
            {**BASE, "solid": "component1:sheet1", "thickness": 0},
        )


def test_create_extrude_and_holes() -> None:
    square = [[0, 0], [1, 0], [1, 1], [0, 1]]
    _, calls = run_tool(
        "geometry-create-extrude",
        {**BASE, "name": "plate", "points": square, "height": "h"},
    )
    assert calls[0][0] == "Define Extrude:plate"
    assert calls[0][1] == (
        "With Extrude\n"
        "  .Reset\n"
        '  .Name "plate"\n'
        '  .Component "component1"\n'
        '  .Material "PEC"\n'
        '  .Mode "pointlist"\n'
        '  .Height "h"\n'
        '  .Origin "0", "0", "0"\n'
        '  .Uvector "1", "0", "0"\n'
        '  .Vvector "0", "1", "0"\n'
        '  .Point "0", "0"\n'
        '  .LineTo "1", "0"\n'
        '  .LineTo "1", "1"\n'
        '  .LineTo "0", "1"\n'
        '  .LineTo "0", "0"\n'
        "  .Create\n"
        "End With"
    )

    # Clockwise input is reordered counter-clockwise.
    cw = [[0, 0], [0, 1], [1, 1], [1, 0]]
    _, calls = run_tool(
        "geometry-create-extrude",
        {**BASE, "name": "plate", "points": cw, "height": 2},
    )
    assert '  .Point "1", "0"\n' in calls[0][1]

    # Holes add extrude + subtract steps.
    hole = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]]
    _, calls = run_tool(
        "geometry-create-extrude",
        {**BASE, "name": "plate", "points": square, "height": 2, "holes": [hole]},
    )
    assert [call[0] for call in calls] == [
        "Define Extrude:plate",
        "Define Extrude:plate_hole1",
        "boolean subtract: plate - plate_hole1",
    ]
    assert calls[2][1] == 'Solid.Subtract "component1:plate", "component1:plate_hole1"'

    # Inactive-axis offset rejected
    with pytest.raises(ValidationError):
        run_tool(
            "geometry-create-extrude",
            {
                **BASE,
                "name": "plate",
                "points": square,
                "height": 2,
                "x_offset": 5,
            },
        )


def test_create_extrude_faces_mode() -> None:
    _, calls = run_tool(
        "geometry-create-extrude",
        {
            **BASE,
            "name": "post",
            "faces": ["component1:base:1"],
            "height": 2,
            "twist": 15,
            "taper": 5,
            "delete_base_face": True,
        },
    )
    assert [call[0] for call in calls] == ["Pick:extrude faces", "Define Extrude:post"]
    assert calls[0][1] == (
        "Pick.ClearAllPicks\n"
        'Pick.PickFaceFromId "component1:base", "1"'
    )
    assert calls[1][1] == (
        "With Extrude\n"
        "  .Reset\n"
        '  .Name "post"\n'
        '  .Component "component1"\n'
        '  .Material "PEC"\n'
        '  .Mode "Picks"\n'
        '  .Height "2"\n'
        '  .Twist "15"\n'
        '  .Taper "5"\n'
        '  .UsePicksForHeight "False"\n'
        '  .DeleteBaseFaceSolid "True"\n'
        '  .ClearPickedFace "True"\n'
        "  .Create\n"
        "End With"
    )

    # Multiple picked faces switch to multiplepicks; extra solids are <name>_1...
    _, calls = run_tool(
        "geometry-create-extrude",
        {
            **BASE,
            "name": "posts",
            "height": "h",
            "faces": ["component1:a:1", "component1:b:2"],
        },
    )
    assert calls[0][1] == (
        "Pick.ClearAllPicks\n"
        'Pick.PickFaceFromId "component1:a", "1"\n'
        'Pick.PickFaceFromId "component1:b", "2"'
    )
    code = calls[1][1]
    assert '  .Mode "multiplepicks"\n' in code
    assert '  .NumberOfPickedFaces "2"\n' in code
    assert '  .Height "h"\n' in code
    assert '  .DeleteBaseFaceSolid "False"\n' in code

    # Profile mode emits twist/taper only when non-zero.
    _, calls = run_tool(
        "geometry-create-extrude",
        {
            **BASE,
            "name": "plate",
            "points": [[0, 0], [1, 0], [1, 1], [0, 1]],
            "height": 2,
            "twist": 10,
        },
    )
    assert '  .Twist "10"\n' in calls[0][1]
    assert "  .Taper " not in calls[0][1]

    for bad in (
        {
            "name": "x",
            "points": [[0, 0], [1, 0], [1, 1]],
            "faces": ["component1:b:1"],
            "height": 1,
        },
        {"name": "x"},
        {"name": "x", "faces": ["component1:b:1"]},
        {
            "name": "x",
            "faces": ["component1:b:1"],
            "height": 1,
            "holes": [[[0, 0], [0.1, 0], [0.1, 0.1]]],
        },
        {"name": "x", "faces": ["component1:b:1"], "height": 1, "x_offset": 1},
        {
            "name": "x",
            "points": [[0, 0], [1, 0], [1, 1]],
            "height": 1,
            "delete_base_face": True,
        },
    ):
        with pytest.raises(ValidationError):
            run_tool("geometry-create-extrude", {**BASE, **bad})


def test_create_rotate_profile_and_face() -> None:
    _, calls = run_tool(
        "geometry-create-rotate",
        {
            **BASE,
            "name": "knob",
            "points": [[2, 0], [3, 0], [3, 1], [2, 1]],
            "angle": 90,
        },
    )
    assert [call[0] for call in calls] == ["Define Rotate:knob"]
    assert calls[0][1] == (
        "With Rotate\n"
        "  .Reset\n"
        '  .Name "knob"\n'
        '  .Component "component1"\n'
        '  .Material "PEC"\n'
        '  .Mode "pointlist"\n'
        '  .Angle "90"\n'
        '  .StartAngle "0"\n'
        '  .Height "0"\n'
        '  .RadiusRatio "1"\n'
        '  .Origin "0", "0", "0"\n'
        '  .Rvector "1", "0", "0"\n'
        '  .Zvector "0", "0", "1"\n'
        '  .NSteps "0"\n'
        '  .SegmentedProfile "False"\n'
        '  .SplitClosedEdges "True"\n'
        '  .SimplifySolid "True"\n'
        '  .UseAdvancedSegmentedRotation "True"\n'
        '  .DeleteBaseFaceSolid "False"\n'
        '  .ClearPickedFace "True"\n'
        '  .Point "2", "0"\n'
        '  .LineTo "3", "0"\n'
        '  .LineTo "3", "1"\n'
        '  .LineTo "2", "1"\n'
        '  .LineTo "2", "0"\n'
        "  .Create\n"
        "End With"
    )

    # Axis x uses Rvector=y and Zvector=x; offsets go to Origin.
    _, calls = run_tool(
        "geometry-create-rotate",
        {
            **BASE,
            "name": "ring",
            "points": [[2, 0], [3, 0], [3, 1], [2, 1]],
            "angle": 360,
            "axis": "x",
            "origin_x": 1,
            "origin_y": 2,
            "origin_z": 3,
            "start_angle": 10,
            "height": 5,
            "radius_ratio": 0.9,
            "steps": 24,
            "delete_base_face": True,
        },
    )
    code = calls[0][1]
    assert '  .Origin "1", "2", "3"\n' in code
    assert '  .Rvector "0", "1", "0"\n' in code
    assert '  .Zvector "1", "0", "0"\n' in code
    assert '  .StartAngle "10"\n' in code
    assert '  .Height "5"\n' in code
    assert '  .RadiusRatio "0.9"\n' in code
    assert '  .NSteps "24"\n' in code

    # Picked-face mode picks the face and defines the axis as a picked edge.
    _, calls = run_tool(
        "geometry-create-rotate",
        {**BASE, "name": "horn", "face": "component1:base:1", "angle": 180, "origin_x": 1},
    )
    assert [call[0] for call in calls] == ["Pick:rotate face and axis", "Define Rotate:horn"]
    assert calls[0][1] == (
        "Pick.ClearAllPicks\n"
        'Pick.PickFaceFromId "component1:base", "1"\n'
        "Pick.AddEdge 1, 0, 0, 1, 0, 1"
    )
    code = calls[1][1]
    assert '  .Mode "Picks"\n' in code
    assert '  .Angle "180"\n' in code
    assert "StartAngle" not in code
    assert "Rvector" not in code

    for bad in (
        {
            "name": "x",
            "points": [[2, 0], [3, 0], [3, 1]],
            "face": "component1:b:1",
            "angle": 90,
        },
        {"name": "x", "angle": 90},
        {"name": "x", "face": "component1:a:1", "angle": 90, "start_angle": 10},
        {"name": "x", "points": [[2, 0], [3, 0]], "angle": 90},
    ):
        with pytest.raises(ValidationError):
            run_tool("geometry-create-rotate", {**BASE, **bad})


def test_create_loft_and_hollow() -> None:
    base_payload = {
        **BASE,
        "name": "l1",
        "x_min_start": 0, "x_max_start": 10, "y_min_start": 0, "y_max_start": 10, "z_start": 0,
        "x_min_end": 0, "x_max_end": 5, "y_min_end": 0, "y_max_end": 5, "z_end": 10,
    }
    result, calls = run_tool("geometry-create-loft", base_payload)
    assert [call[0] for call in calls] == [
        "Define Profile:_p1_l1",
        "Define Profile:_p2_l1",
        "Pick:loft faces",
        "Loft:l1",
        "Delete:_p2_l1",
        "Delete:_p1_l1",
        "Clear picks",
    ]
    assert result["steps"][3]["history_name"] == "Loft:l1"
    assert calls[2][1] == (
        "Pick.ClearAllPicks\n"
        'Pick.PickFaceFromId "component1:_p2_l1", "1"\n'
        'Pick.PickFaceFromId "component1:_p1_l1", "1"'
    )
    assert calls[3][1] == (
        "With Loft\n"
        "  .Reset\n"
        '  .Name "l1"\n'
        '  .Component "component1"\n'
        '  .Material "PEC"\n'
        '  .Tangency "0"\n'
        '  .Minimizetwist "true"\n'
        "  .CreateNew\n"
        "End With"
    )
    assert calls[4][1] == 'Solid.Delete "component1:_p2_l1"'
    assert calls[6][1] == "Pick.ClearAllPicks"

    hollow_payload = dict(base_payload, mode="hollow", wall_thickness=1)
    _, calls = run_tool("geometry-create-loft", hollow_payload)
    labels = [call[0] for call in calls]
    assert labels == [
        "Define Profile:_op1_l1",
        "Define Profile:_op2_l1",
        "Define Profile:_ip1_l1",
        "Define Profile:_ip2_l1",
        "Pick:outer profile faces",
        "Loft:l1",
        "Pick:inner profile faces",
        "Loft:_il_l1",
        "boolean subtract: l1 - _il_l1",
        "Delete:_ip2_l1",
        "Delete:_ip1_l1",
        "Delete:_op2_l1",
        "Delete:_op1_l1",
        "Clear picks",
    ]
    assert '  .Xrange "1", "9"' in calls[2][1]
    assert '  .Xrange "1", "4"' in calls[3][1]
    assert calls[4][1] == (
        "Pick.ClearAllPicks\n"
        'Pick.PickFaceFromId "component1:_op2_l1", "1"\n'
        'Pick.PickFaceFromId "component1:_op1_l1", "1"'
    )
    assert calls[6][1] == (
        "Pick.ClearAllPicks\n"
        'Pick.PickFaceFromId "component1:_ip2_l1", "1"\n'
        'Pick.PickFaceFromId "component1:_ip1_l1", "1"'
    )
    assert calls[8][1] == 'Solid.Subtract "component1:l1", "component1:_il_l1"'
    assert calls[13][1] == "Pick.ClearAllPicks"

    with pytest.raises(ValidationError):
        run_tool(
            "geometry-create-loft",
            {**hollow_payload, "wall_thickness": 0},
        )


def test_create_horn() -> None:
    _, calls = run_tool(
        "geometry-create-horn",
        {
            **BASE,
            "name": "horn1",
            "bottom_radius": 5,
            "top_radius": 8,
            "range_min": 0,
            "range_max": 20,
            "wall_thickness": 2,
        },
    )
    assert [call[0] for call in calls] == [
        "Define Cone:horn1",
        "Define Cone:_inner_horn1",
        "boolean subtract: horn1 - _inner_horn1",
    ]
    outer = calls[0][1]
    assert '  .Bottomradius "7"' in outer
    assert '  .Topradius "10"' in outer
    assert '  .Zrange "0", "20"' in outer
    inner = calls[1][1]
    assert '  .Name "_inner_horn1"' in inner
    assert '  .Bottomradius "5"' in inner
    assert '  .Topradius "8"' in inner
    assert calls[2][1] == 'Solid.Subtract "component1:horn1", "component1:_inner_horn1"'


def test_loft_from_faces() -> None:
    _, calls = run_tool(
        "geometry-loft",
        {
            **BASE,
            "name": "joined",
            "faces": ["component1:boxA:1", "component1:boxB:2"],
        },
    )
    assert [call[0] for call in calls] == [
        "Pick:loft faces",
        "Loft:joined",
        "Clear picks",
    ]
    assert calls[0][1] == (
        "Pick.ClearAllPicks\n"
        'Pick.PickFaceFromId "component1:boxA", "1"\n'
        'Pick.PickFaceFromId "component1:boxB", "2"'
    )
    assert '  .Name "joined"' in calls[1][1]
    assert '  .CreateNew' in calls[1][1]
    assert calls[2][1] == "Pick.ClearAllPicks"

    with pytest.raises(ValidationError):
        run_tool("geometry-loft", {**BASE, "name": "joined", "faces": ["boxA:1"]})
    with pytest.raises(ValidationError):
        run_tool("geometry-loft", {**BASE, "name": "joined", "faces": []})
    with pytest.raises(ValidationError):
        run_tool(
            "geometry-loft",
            {**BASE, "name": "joined", "faces": ["component1:box@1,2"]},
        )


def test_fillet_and_chamfer() -> None:
    _, calls = run_tool(
        "geometry-fillet",
        {
            **BASE,
            "solid": "component1:b1",
            "radius": 1,
            "edges": ["component1:b1@0,0,2.5", "component1:b1:140:90"],
        },
    )
    assert [call[0] for call in calls] == [
        "Pick:fillet edges",
        "Fillet:component1:b1",
        "Clear picks",
    ]
    assert calls[0][1] == (
        "Pick.ClearAllPicks\n"
        'Pick.PickEdgeFromPoint "component1:b1", 0, 0, 2.5\n'
        'Pick.PickEdgeFromId "component1:b1", "140", "90"'
    )
    assert calls[1][1] == 'Solid.BlendEdge "1"'
    assert calls[2][1] == "Pick.ClearAllPicks"

    _, calls = run_tool(
        "geometry-fillet",
        {**BASE, "solid": "component1:b1", "radius": "r", "edges": ["component1:b1@0,0,2.5"]},
    )
    assert calls[1][1] == 'Solid.BlendEdge "r"'

    for bad in (
        {"solid": "component1:b1", "radius": 0, "edges": ["component1:b1@0,0,2.5"]},
        {"solid": "component1:b1", "radius": 1, "edges": []},
        {"solid": "component1:b1", "radius": 1, "edges": ["component1:b1@0,0"]},
        {"solid": "component1:b1", "radius": 1, "edges": ["b1@0,0,2.5"]},
    ):
        with pytest.raises(ValidationError):
            run_tool("geometry-fillet", {**BASE, **bad})

    _, calls = run_tool(
        "geometry-chamfer",
        {
            **BASE,
            "solid": "component1:b2",
            "depth": 1,
            "angle_deg": 30,
            "swap_sides": True,
            "face": "component1:b2:3",
            "edges": ["component1:b2@0,20,2.5"],
        },
    )
    assert [call[0] for call in calls] == [
        "Pick:chamfer edges",
        "Chamfer:component1:b2",
        "Clear picks",
    ]
    assert calls[0][1] == (
        "Pick.ClearAllPicks\n"
        'Pick.PickEdgeFromPoint "component1:b2", 0, 20, 2.5'
    )
    assert calls[1][1] == 'Solid.ChamferEdge "1", "30", True, 3'
    assert calls[2][1] == "Pick.ClearAllPicks"

    _, calls = run_tool(
        "geometry-chamfer",
        {
            **BASE,
            "solid": "component1:b2",
            "depth": 0.5,
            "face": "component1:b2:3",
            "edges": ["component1:b2@0,20,2.5"],
        },
    )
    assert calls[1][1] == 'Solid.ChamferEdge "0.5", "45", False, 3'

    for bad in (
        {"solid": "component1:b2", "depth": 0, "face": "component1:b2:3", "edges": ["component1:b2@0,20,2.5"]},
        {"solid": "component1:b2", "depth": 1, "edges": ["component1:b2@0,20,2.5"]},
        {"solid": "component1:b2", "depth": 1, "face": "component1:b2@1,2", "edges": ["component1:b2@0,20,2.5"]},
        {"solid": "component1:b2", "depth": 1, "face": "component1:b2:3", "edges": []},
    ):
        with pytest.raises(ValidationError):
            run_tool("geometry-chamfer", {**BASE, **bad})


def test_boolean_tools() -> None:
    cases = [
        (
            "geometry-union",
            {"target": "component1:a", "tool": "component1:b"},
            "boolean add: component1:a + component1:b",
            'Solid.Add "component1:a", "component1:b"',
        ),
        (
            "geometry-subtract",
            {"target": "component1:a", "tool": "component1:b"},
            "boolean subtract: component1:a - component1:b",
            'Solid.Subtract "component1:a", "component1:b"',
        ),
        (
            "geometry-intersect",
            {"target": "component1:a", "tool": "component1:b"},
            "boolean intersect: component1:a & component1:b",
            'Solid.Intersect "component1:a", "component1:b"',
        ),
        (
            "geometry-insert",
            {"target": "component1:a", "tool": "component1:b"},
            "boolean insert: component1:a <- component1:b",
            'Solid.Insert "component1:a", "component1:b"',
        ),
    ]
    for tool_name, payload, label, code in cases:
        _, calls = run_tool(tool_name, {**BASE, **payload})
        assert calls == [(label, code, 30.0)]


def test_transform_tools() -> None:
    _, calls = run_tool(
        "geometry-transform-translate",
        {
            **BASE,
            "solid": "component1:s1",
            "dx": 1, "dy": "d", "dz": 3,
            "copy": True,
        },
    )
    assert calls[0][0] == "transform translate: component1:s1"
    assert calls[0][1] == (
        "With Transform\n"
        "  .Reset\n"
        '  .Name "component1:s1"\n'
        '  .Vector "1", "d", "3"\n'
        '  .MultipleObjects "True"\n'
        '  .GroupObjects "False"\n'
        '  .Repetitions "1"\n'
        '  .Transform "Shape", "Translate"\n'
        "End With"
    )

    _, calls = run_tool(
        "geometry-transform-rotate",
        {
            **BASE,
            "solid": "component1:s1",
            "angle_deg": 90,
            "axis": "y",
            "center_x": 1, "center_y": 2, "center_z": 3,
        },
    )
    rotate = calls[0][1]
    assert '  .Origin "Free"' in rotate
    assert '  .Center "1", "2", "3"' in rotate
    assert '  .Angle "0", "90", "0"' in rotate
    assert '  .Transform "Shape", "Rotate"' in rotate

    _, calls = run_tool(
        "geometry-transform-mirror",
        {**BASE, "solid": "component1:s1", "plane": "xz"},
    )
    mirror = calls[0][1]
    assert '  .PlaneNormal "0", "1", "0"' in mirror
    assert '  .Transform "Shape", "Mirror"' in mirror

    _, calls = run_tool(
        "geometry-transform-scale",
        {
            **BASE,
            "solid": "component1:s1",
            "scale_x": 2, "scale_y": 1, "scale_z": "s",
        },
    )
    scale = calls[0][1]
    assert '  .ScaleFactor "2", "1", "s"' in scale
    assert '  .Transform "Shape", "Scale"' in scale

    _, calls = run_tool(
        "geometry-transform-mirror-curve",
        {**BASE, "curve": "c1"},
    )
    curve = calls[0][1]
    assert calls[0][0] == "transform curve: c1"
    assert '  .PlaneNormal "0", "1", "0"' in curve
    assert '  .MultipleSelection "False"' in curve
    assert '  .Destination ""' in curve
    assert '  .Transform "Curve", "Mirror"' in curve


def test_edit_tools() -> None:
    _, calls = run_tool(
        "geometry-delete",
        {**BASE, "solid": "component1:old"},
    )
    assert calls == [("delete entity: component1:old", 'Solid.Delete "component1:old"', 30.0)]

    _, calls = run_tool(
        "geometry-rename",
        {**BASE, "solid": "component1:a", "new_name": "component1:b"},
    )
    assert calls == [
        ("rename: component1:a -> component1:b", 'Solid.Rename "component1:a", "component1:b"', 30.0)
    ]

    _, calls = run_tool(
        "geometry-set-color",
        {**BASE, "solid": "component1:s1", "color_r": 1.0, "color_g": 0.0, "color_b": 0.0},
    )
    assert calls[0][0] == "set color: component1:s1"
    assert calls[0][1] == (
        'Solid.SetUseIndividualColor "component1:s1", 1\n'
        'Solid.ChangeIndividualColor "component1:s1", "255", "0", "0"'
    )

    with pytest.raises(ValidationError):
        run_tool(
            "geometry-set-color",
            {**BASE, "solid": "component1:s1", "color_r": 1.5},
        )


def test_transfer_tools() -> None:
    _, calls = run_tool(
        "geometry-import",
        {
            **BASE,
            "file_format": "stp",
            "file_path": "C:/models/antenna.stp",
        },
    )
    assert calls[0][0] == "Import STP: C:/models/antenna.stp"
    assert calls[0][1] == (
        "With STEP\n"
        "  .Reset\n"
        '  .FileName "C:/models/antenna.stp"\n'
        '  .Healing "True"\n'
        "  .Read\n"
        "End With"
    )
    for fmt in ("stp", "sat", "dxf"):
        with pytest.raises(ValidationError):
            run_tool(
                "geometry-import",
                {**BASE, "file_format": fmt, "file_path": "C:/models/a.bin", "component": "antenna"},
            )
        with pytest.raises(ValidationError):
            run_tool(
                "geometry-import",
                {**BASE, "file_format": fmt, "file_path": "C:/models/a.bin", "name": "antenna"},
            )
    for fmt in ("igs", "obj"):
        with pytest.raises(ValidationError):
            run_tool(
                "geometry-import",
                {**BASE, "file_format": fmt, "file_path": "C:/models/a.bin", "component": "antenna"},
            )

    _, calls = run_tool(
        "geometry-import",
        {**BASE, "file_format": "stl", "file_path": "C:/models/part.stl"},
    )
    assert calls[0][0] == "Import STL: C:/models/part.stl"
    assert '  .Name "Import"' in calls[0][1]
    assert '  .Component "Import"' in calls[0][1]
    assert '  .ScaleToUnit "True"' in calls[0][1]

    _, calls = run_tool(
        "geometry-import",
        {
            **BASE,
            "file_format": "stl",
            "file_path": "C:/models/part.stl",
            "name": "body",
            "component": "antenna",
        },
    )
    assert '  .Name "body"' in calls[0][1]
    assert '  .Component "antenna"' in calls[0][1]

    _, calls = run_tool(
        "geometry-import",
        {
            **BASE,
            "file_format": "igs",
            "file_path": "C:/models/part.igs",
            "name": "iges_part",
        },
    )
    assert calls[0][0] == "Import IGS: C:/models/part.igs"
    assert '  .Name "iges_part"' in calls[0][1]

    _, calls = run_tool(
        "geometry-import",
        {
            **BASE,
            "file_format": "obj",
            "file_path": "C:/models/part.obj",
            "name": "obj_part",
        },
    )
    assert '  .Name "obj_part"' in calls[0][1]

    _, calls = run_tool(
        "geometry-export",
        {
            **BASE,
            "file_format": "stl",
            "output": "C:/out/part.stl",
            "solid": "component1:antenna",
        },
    )
    assert calls[0][0] == "Export STL: C:/out/part.stl"
    assert calls[0][1] == (
        "With STL\n"
        "  .Reset\n"
        '  .FileName "C:/out/part.stl"\n'
        '  .Name "antenna"\n'
        '  .Component "component1"\n'
        "  .Write\n"
        "End With"
    )

    _, calls = run_tool(
        "geometry-export",
        {**BASE, "file_format": "stp", "output": "C:/out/model.step"},
    )
    assert calls[0][0] == "Export STP: C:/out/model.step"
    assert calls[0][1] == (
        "With STEP\n"
        "  .Reset\n"
        '  .FileName "C:/out/model.step"\n'
        "  .WriteAll\n"
        "End With"
    )

    _, calls = run_tool(
        "geometry-export",
        {**BASE, "file_format": "stp", "output": "C:/out/c.stp", "component": "component1"},
    )
    assert '  .Write "component1"' in calls[0][1]

    for bad in (
        {**BASE, "file_format": "dxf", "output": "x.dxf"},
        {**BASE, "file_format": "obj", "output": "x.obj"},
        {**BASE, "file_format": "stl", "output": "x.stl"},
        {**BASE, "file_format": "stl", "output": "x.stl", "component": "component1"},
        {**BASE, "file_format": "stl", "output": "x.stl", "solid": "antenna"},
        {**BASE, "file_format": "stp", "output": "x.stp", "solid": "component1:antenna"},
        {**BASE, "file_format": "stp", "output": "x.stp", "solid": "component1:antenna", "component": "component1"},
    ):
        with pytest.raises(ValidationError):
            run_tool("geometry-export", bad)
