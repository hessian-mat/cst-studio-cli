from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints, model_validator

from ..core import install
from ..settings import CstSettings
from ..vba import VBABuilder, vba_escape
from .helper import add_history, query_line, to_scaler
from .registry import EntityRef, Name, ProjectInput, ToolContext, ToolInput, tool

_DATA_DIR = Path(__file__).resolve().parents[2] / "data"
_MATERIALS_DIR = _DATA_DIR / "materials"
_MATERIAL_DB: dict[str, list[dict[str, Any]]] | None = None

MaterialModel = Literal[
    "basic",
    "lossy_metal",
    "anisotropic",
    "debye",
    "lorentz",
    "drude",
    "ferrite",
    "temp_dependent",
]
MaterialCategory = Literal["metal", "dielectric", "substrate", "ferrite"]
MaterialName = Annotated[
    str,
    StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_ .()%=\-]{0,99}$"),
]

_BUNDLED_FILES = {
    "metals": "common_metals.json",
    "dielectrics": "common_dielectrics.json",
    "substrates": "substrates.json",
    "ferrites": "ferrites.json",
}
_CATEGORY_MAP = {
    "metal": "metals",
    "dielectric": "dielectrics",
    "substrate": "substrates",
    "ferrite": "ferrites",
}
_REQUIRED_BY_MODEL: dict[str, tuple[str, ...]] = {
    "basic": (),
    "lossy_metal": ("conductivity",),
    "anisotropic": (
        "epsilon_x", "epsilon_y", "epsilon_z",
        "mu_x", "mu_y", "mu_z",
    ),
    "debye": ("epsilon_inf", "delta_epsilon", "relaxation_time_ps"),
    "lorentz": (
        "epsilon_inf", "delta_epsilon",
        "resonant_freq_ghz", "damping_freq_ghz",
    ),
    "drude": ("plasma_freq_ghz", "collision_freq_ghz"),
    "ferrite": ("saturation_magnetization_ka_m", "linewidth_oe"),
    "temp_dependent": (),
}


def _load_bundled_materials() -> dict[str, list[dict[str, Any]]]:
    global _MATERIAL_DB
    if _MATERIAL_DB is not None:
        return _MATERIAL_DB
    db: dict[str, list[dict[str, Any]]] = {}
    for category, filename in _BUNDLED_FILES.items():
        path = _MATERIALS_DIR / filename
        if not path.is_file():
            db[category] = []
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        db[category] = list(data.get(category, []))
    _MATERIAL_DB = db
    return db


def _library_dir() -> Path:
    settings = CstSettings()
    if settings.materials_library is not None:
        candidate = settings.materials_library.expanduser()
        if candidate.is_dir():
            return candidate
        raise FileNotFoundError(
            f"CST_MATERIALS_LIBRARY is not a directory: {candidate}"
        )
    root = settings.install_root
    if root is None:
        try:
            found, _source = install.discover_root()
        except Exception:  # noqa: BLE001
            found = None
        root = Path(found) if found is not None else None
    if root is not None:
        candidate = Path(root).expanduser() / "Library" / "Materials"
        if candidate.is_dir():
            return candidate
        if settings.install_root is not None:
            raise FileNotFoundError(
                f"CST materials library not found under CST_INSTALL_ROOT: {candidate}"
            )
    raise FileNotFoundError(
        "CST materials library not found; set CST_MATERIALS_LIBRARY or CST_INSTALL_ROOT"
    )


def _find_bundled_material(name: str) -> tuple[str, dict[str, Any]] | None:
    lowered = name.lower()
    for category, items in _load_bundled_materials().items():
        for material in items:
            if str(material.get("name", "")).lower() == lowered:
                return category, material
    return None


class MaterialListInput(ToolInput):
    source: Literal["library", "bundled", "project"] = Field(
        default="library",
        description="Material source: installed CST library, bundled database, or current project.",
    )
    type: MaterialCategory | None = Field(
        default=None, description="Optional type filter (bundled source only)."
    )
    project_path: str | None = Field(
        default=None,
        description="Path to the .cst project (required when source='project').",
    )
    detail: Literal["names", "summary", "full"] = Field(
        default="names",
        description="Project material detail: names, summary properties, or full properties.",
    )

    @model_validator(mode="after")
    def _check_project_source(self) -> "MaterialListInput":
        if self.source == "project":
            if not self.project_path:
                raise ValueError("project_path is required when source='project'")
            if self.type is not None:
                raise ValueError("type filter is only supported with source='bundled'")
        return self


class MaterialInfoInput(ToolInput):
    name: str = Field(min_length=1, description="Material name to look up.")
    source: Literal["bundled", "project"] | None = Field(
        default=None,
        description="Lookup source; defaults to project when project_path is given, else bundled.",
    )
    project_path: str | None = Field(
        default=None,
        description="Path to the .cst project (required when source='project').",
    )

    @model_validator(mode="after")
    def _check_source(self) -> "MaterialInfoInput":
        if self.source == "project" and not self.project_path:
            raise ValueError("project_path is required when source='project'")
        return self


class MaterialLoadInput(ProjectInput):
    library_name: MaterialName = Field(description="Material name in the CST library.")
    target_name: MaterialName | None = Field(
        default=None, description="Target material name in the project (default: library_name)."
    )


class MaterialCreateInput(ProjectInput):
    name: Name = Field(description="New material name.")
    model: MaterialModel = Field(
        default="basic", description="Material model to create."
    )
    epsilon: float = Field(default=1.0, gt=0, description="Relative permittivity (basic).")
    mu: float = Field(default=1.0, gt=0, description="Relative permeability.")
    tan_d_e: float = Field(default=0.0, ge=0, description="Electric loss tangent.")
    tan_d_m: float = Field(default=0.0, ge=0, description="Magnetic loss tangent.")
    conductivity: float = Field(default=0.0, ge=0, description="Conductivity in S/m.")
    color_r: float = Field(default=0.6, ge=0, le=1, description="Display color red.")
    color_g: float = Field(default=0.6, ge=0, le=1, description="Display color green.")
    color_b: float = Field(default=0.6, ge=0, le=1, description="Display color blue.")
    transparency: float = Field(default=0.0, ge=0, le=1, description="Display transparency.")
    epsilon_x: float | None = Field(default=None, gt=0, description="Anisotropic epsilon X.")
    epsilon_y: float | None = Field(default=None, gt=0, description="Anisotropic epsilon Y.")
    epsilon_z: float | None = Field(default=None, gt=0, description="Anisotropic epsilon Z.")
    mu_x: float | None = Field(default=None, gt=0, description="Anisotropic mu X.")
    mu_y: float | None = Field(default=None, gt=0, description="Anisotropic mu Y.")
    mu_z: float | None = Field(default=None, gt=0, description="Anisotropic mu Z.")
    tan_d_x: float = Field(default=0.0, ge=0, description="Anisotropic loss tangent X.")
    tan_d_y: float = Field(default=0.0, ge=0, description="Anisotropic loss tangent Y.")
    tan_d_z: float = Field(default=0.0, ge=0, description="Anisotropic loss tangent Z.")
    epsilon_inf: float | None = Field(default=None, gt=0, description="High-frequency permittivity.")
    delta_epsilon: float | None = Field(default=None, gt=0, description="Permittivity step.")
    relaxation_time_ps: float | None = Field(default=None, gt=0, description="Relaxation time in ps.")
    order: int = Field(default=1, ge=1, le=2, description="Debye order (1 or 2).")
    debye_tan_d: float | None = Field(default=None, ge=0, description="Optional Debye loss tangent.")
    resonant_freq_ghz: float | None = Field(default=None, gt=0, description="Lorentz resonant frequency.")
    damping_freq_ghz: float | None = Field(default=None, gt=0, description="Lorentz damping frequency.")
    plasma_freq_ghz: float | None = Field(default=None, gt=0, description="Drude plasma frequency.")
    collision_freq_ghz: float | None = Field(default=None, gt=0, description="Drude collision frequency.")
    saturation_magnetization_ka_m: float | None = Field(
        default=None, gt=0, description="Ferrite saturation magnetization in kA/m."
    )
    linewidth_oe: float | None = Field(default=None, gt=0, description="Ferrite linewidth in Oe.")
    applied_field_ka_m: float = Field(default=0.0, ge=0, description="Ferrite applied field in kA/m.")
    applied_field_axis: Literal["x", "y", "z"] = Field(
        default="z",
        description="Axis of the ferrite applied bias field (Gyrotropic Gauss model).",
    )
    temp_coeff_epsilon_ppm_k: float = Field(default=0.0, description="Temperature coefficient of epsilon.")
    temp_coeff_conductivity: float = Field(default=0.0, description="Temperature coefficient of conductivity.")
    reference_temp_c: float = Field(default=25.0, description="Reference temperature in Celsius.")

    @model_validator(mode="after")
    def _check_model_fields(self) -> "MaterialCreateInput":
        missing = [
            name for name in _REQUIRED_BY_MODEL[self.model]
            if getattr(self, name) is None
        ]
        if missing:
            raise ValueError(
                f"model '{self.model}' requires: {', '.join(missing)}"
            )
        if self.model == "lossy_metal" and self.conductivity <= 0:
            raise ValueError("model 'lossy_metal' requires conductivity > 0")
        return self


class MaterialAssignInput(ProjectInput):
    solid: EntityRef = Field(description="Solid reference 'component:solid'.")
    material: Name = Field(description="Material name.")


class MaterialDeleteInput(ProjectInput):
    name: Name = Field(description="Material name to delete.")


def material_create_vba(args: MaterialCreateInput) -> str:
    model = args.model
    if model == "lossy_metal":
        return (
            VBABuilder("Material")
            .call("Reset")
            .set("Name", args.name)
            .set("Type", "Lossy metal")
            .set_value("Sigma", args.conductivity)
            .set_value("Mu", args.mu)
            .call("Create")
            .build()
        )
    if model == "anisotropic":
        return (
            VBABuilder("Material")
            .call("Reset")
            .set("Name", args.name)
            .set("Type", "Anisotropic")
            .set_value("EpsilonX", args.epsilon_x)
            .set_value("EpsilonY", args.epsilon_y)
            .set_value("EpsilonZ", args.epsilon_z)
            .set_value("MuX", args.mu_x)
            .set_value("MuY", args.mu_y)
            .set_value("MuZ", args.mu_z)
            .set_value("TanDX", args.tan_d_x)
            .set_value("TanDY", args.tan_d_y)
            .set_value("TanDZ", args.tan_d_z)
            .call("Create")
            .build()
        )
    if model == "debye":
        builder = (
            VBABuilder("Material")
            .call("Reset")
            .set("Name", args.name)
            .set("Type", "Normal")
            .set("DispModelEps", "Debye1st" if args.order == 1 else "Debye2nd")
            .set_value("EpsInfinity", args.epsilon_inf)
            .set_value("Sigma", args.conductivity)
        )
        tau = f"{args.relaxation_time_ps * 1e-12:.12g}"
        if args.order == 1:
            # CST Debye 1st: Coeff1 = static permittivity, Coeff2 = relaxation
            # time in seconds.
            builder.set_value("DispCoeff1Eps", args.epsilon_inf + args.delta_epsilon)
            builder.set_value("DispCoeff2Eps", tau)
        else:
            # Debye 2nd needs two static values and two relaxation times; the
            # single-pole input is duplicated for the second pole.
            builder.set_value("DispCoeff1Eps", args.epsilon_inf + args.delta_epsilon)
            builder.set_value("DispCoeff2Eps", args.epsilon_inf)
            builder.set_value("DispCoeff3Eps", tau)
            builder.set_value("DispCoeff4Eps", tau)
        if args.debye_tan_d is not None:
            builder.set_value("TanDe", args.debye_tan_d)
        return builder.call("Create").build()
    if model == "lorentz":
        return (
            VBABuilder("Material")
            .call("Reset")
            .set("Name", args.name)
            .set("Type", "Normal")
            .set("DispModelEps", "Lorentz")
            .set_value("Sigma", args.conductivity)
            .set_value("EpsInfinity", args.epsilon_inf)
            .set_value("DispCoeff1Eps", args.epsilon_inf + args.delta_epsilon)
            .set_value("DispCoeff2Eps", f"{args.resonant_freq_ghz * 1e9:.12g}")
            .set_value("DispCoeff3Eps", f"{args.damping_freq_ghz * 1e9:.12g}")
            .call("Create")
            .build()
        )
    if model == "drude":
        return (
            VBABuilder("Material")
            .call("Reset")
            .set("Name", args.name)
            .set("Type", "Normal")
            .set("DispModelEps", "Drude")
            .set_value("Sigma", args.conductivity)
            .set_value("EpsInfinity", args.epsilon)
            .set_value("DispCoeff1Eps", f"{args.plasma_freq_ghz * 1e9:.12g}")
            .set_value("DispCoeff2Eps", f"{args.collision_freq_ghz * 1e9:.12g}")
            .call("Create")
            .build()
        )
    if model == "ferrite":
        four_pi_ms_g = args.saturation_magnetization_ka_m * 1000.0 * (4.0 * math.pi * 1e-7) * 1e4
        bias_oe = args.applied_field_ka_m * 4.0 * math.pi
        return (
            VBABuilder("Material")
            .call("Reset")
            .set("Name", args.name)
            .set("Type", "Normal")
            .set_value("Epsilon", args.epsilon)
            .set_value("Mu", args.mu)
            .set_value("TanD", args.tan_d_e)
            .set("TanDGiven", "True" if args.tan_d_e > 0 else "False")
            .set("TanDModel", "ConstTanD")
            .set("DispModelMu", "Gyrotropic")
            .set("UseSISystem", "False")
            .set_value("GyroMuFreq", 10)
            .set_value("DispCoeff1Mu", 2.0)
            .set_value("DispCoeff2Mu", f"{four_pi_ms_g:.6g}")
            .set_value("DispCoeff3Mu", args.linewidth_oe)
            # DispCoeff4Mu is the H0 vector of the gyrotropic model: the scalar
            # setter biases every axis, so zero it and set the requested axis only.
            .set_value("DispCoeff4Mu", 0)
            .set_value("DispCoeff4MuX", f"{bias_oe if args.applied_field_axis == 'x' else 0:.6g}")
            .set_value("DispCoeff4MuY", f"{bias_oe if args.applied_field_axis == 'y' else 0:.6g}")
            .set_value("DispCoeff4MuZ", f"{bias_oe if args.applied_field_axis == 'z' else 0:.6g}")
            .call("Create")
            .build()
        )
    if model == "temp_dependent":
        t0 = args.reference_temp_c
        eps0 = args.epsilon
        eps1 = eps0 * (1.0 + args.temp_coeff_epsilon_ppm_k * 1e-6)
        sig0 = args.conductivity
        sig1 = sig0 * (1.0 + args.temp_coeff_conductivity)
        builder = (
            VBABuilder("Material")
            .call("Reset")
            .set("Name", args.name)
            .set("Type", "Normal")
            .set_value("Epsilon", eps0)
            .set_value("Sigma", sig0)
        )
        if args.temp_coeff_epsilon_ppm_k:
            builder.set_raw("AddTemperatureDepEps", f'"{t0:.12g}", "{eps0:.12g}"')
            builder.set_raw("AddTemperatureDepEps", f'"{t0 + 1:.12g}", "{eps1:.12g}"')
        if args.temp_coeff_conductivity:
            builder.set_raw("AddTemperatureDepSigma", f'"{t0:.12g}", "{sig0:.12g}"')
            builder.set_raw("AddTemperatureDepSigma", f'"{t0 + 1:.12g}", "{sig1:.12g}"')
        return builder.call("Create").build()
    return (
        VBABuilder("Material")
        .call("Reset")
        .set("Name", args.name)
        .set("Type", "Normal")
        .set_triple("Colour", args.color_r, args.color_g, args.color_b)
        .set_value("Transparency", args.transparency)
        .set_value("Epsilon", args.epsilon)
        .set_value("Mu", args.mu)
        .set_value("Sigma", args.conductivity)
        .set_value("TanD", args.tan_d_e)
        .set_value("TanDFreq", 0.0)
        .set("TanDGiven", "True" if args.tan_d_e > 0 else "False")
        .set("TanDModel", "ConstTanD")
        .set_value("TanDM", args.tan_d_m)
        .set_value("TanDMFreq", 0.0)
        .set("TanDMGiven", "True" if args.tan_d_m > 0 else "False")
        .call("Create")
        .build()
    )


_PROJECT_MATERIAL_QUERY_TEMPLATE = """\
Dim matCount As Long
Dim matIdx As Long
Dim matName As String
Dim matType As String
Dim matEx As Double, matEy As Double, matEz As Double
Dim matMx As Double, matMy As Double, matMz As Double
Dim matSx As Double, matSy As Double, matSz As Double
Dim matSmx As Double, matSmy As Double, matSmz As Double
Dim matCr As Double, matCg As Double, matCb As Double
On Error Resume Next
Err.Clear
matCount = Material.GetNumberOfMaterials
If Err.Number <> 0 Then
  Debug.Print "E" & vbTab & Err.Description
Else
  For matIdx = 0 To matCount - 1
    Err.Clear
    matName = Material.GetNameOfMaterialFromIndex(matIdx)
    If Err.Number = 0 Then
      Err.Clear
      matType = Material.GetTypeOfMaterial(matName)
      If Err.Number <> 0 Then matType = ""
      Debug.Print "M" & vbTab & CStr(matIdx) & vbTab & matName & vbTab & matType
{properties}
    End If
  Next matIdx
End If
"""

_PROJECT_PROPERTIES_BLOCK = """\
      Err.Clear
      Material.GetEpsilon(matName, matEx, matEy, matEz)
      If Err.Number = 0 Then
        Debug.Print "P" & vbTab & matName & vbTab & "epsilon_x" & vbTab & CStr(matEx)
        Debug.Print "P" & vbTab & matName & vbTab & "epsilon_y" & vbTab & CStr(matEy)
        Debug.Print "P" & vbTab & matName & vbTab & "epsilon_z" & vbTab & CStr(matEz)
      End If
      Err.Clear
      Material.GetMu(matName, matMx, matMy, matMz)
      If Err.Number = 0 Then
        Debug.Print "P" & vbTab & matName & vbTab & "mu_x" & vbTab & CStr(matMx)
        Debug.Print "P" & vbTab & matName & vbTab & "mu_y" & vbTab & CStr(matMy)
        Debug.Print "P" & vbTab & matName & vbTab & "mu_z" & vbTab & CStr(matMz)
      End If
      Err.Clear
      Material.GetSigma(matName, matSx, matSy, matSz)
      If Err.Number = 0 Then
        Debug.Print "P" & vbTab & matName & vbTab & "sigma_x" & vbTab & CStr(matSx)
        Debug.Print "P" & vbTab & matName & vbTab & "sigma_y" & vbTab & CStr(matSy)
        Debug.Print "P" & vbTab & matName & vbTab & "sigma_z" & vbTab & CStr(matSz)
      End If
      Err.Clear
      Material.GetSigmaM(matName, matSmx, matSmy, matSmz)
      If Err.Number = 0 Then
        Debug.Print "P" & vbTab & matName & vbTab & "sigma_m_x" & vbTab & CStr(matSmx)
        Debug.Print "P" & vbTab & matName & vbTab & "sigma_m_y" & vbTab & CStr(matSmy)
        Debug.Print "P" & vbTab & matName & vbTab & "sigma_m_z" & vbTab & CStr(matSmz)
      End If
      Err.Clear
      Material.GetColour(matName, matCr, matCg, matCb)
      If Err.Number = 0 Then
        Debug.Print "P" & vbTab & matName & vbTab & "colour_r" & vbTab & CStr(matCr)
        Debug.Print "P" & vbTab & matName & vbTab & "colour_g" & vbTab & CStr(matCg)
        Debug.Print "P" & vbTab & matName & vbTab & "colour_b" & vbTab & CStr(matCb)
      End If"""

_HISTORY_ASSIGN_RE = re.compile(r"^\s*\.([A-Za-z][A-Za-z0-9_]*)\s+(.+?)\s*$")
_HISTORY_QUOTED_RE = re.compile(r'"((?:[^"]|"")*)"')

_HISTORY_KEY_MAP: dict[str, str] = {
    "Type": "type",
    "Epsilon": "epsilon",
    "Mu": "mu",
    "Sigma": "conductivity",
    "SigmaM": "conductivity_m",
    "TanD": "tan_d_e",
    "TanDM": "tan_d_m",
    "TanDFreq": "tan_d_e_freq",
    "TanDMFreq": "tan_d_m_freq",
    "TanDModel": "tan_d_model",
    "TanDGiven": "tan_d_given",
    "TanDMGiven": "tan_d_m_given",
    "Rho": "rho",
    "Transparency": "transparency",
    "Wireframe": "wireframe",
    "DispModelEps": "dispersion_epsilon_model",
    "DispModelMu": "dispersion_mu_model",
    "EpsInfinity": "epsilon_inf",
    "MuInfinity": "mu_inf",
    "EpsilonX": "epsilon_x",
    "EpsilonY": "epsilon_y",
    "EpsilonZ": "epsilon_z",
    "MuX": "mu_x",
    "MuY": "mu_y",
    "MuZ": "mu_z",
    "TanDX": "tan_d_x",
    "TanDY": "tan_d_y",
    "TanDZ": "tan_d_z",
    "DispCoeff1Eps": "disp_coeff1_epsilon",
    "DispCoeff2Eps": "disp_coeff2_epsilon",
    "DispCoeff3Eps": "disp_coeff3_epsilon",
    "DispCoeff4Eps": "disp_coeff4_epsilon",
    # CST's Gauss gyrotropic ferrite model fields.
    "DispCoeff1Mu": "lande_g",
    "DispCoeff2Mu": "saturation_magnetization_4pi_ms_g",
    "DispCoeff3Mu": "linewidth_oe",
    "DispCoeff4Mu": "applied_field_oe",
    "DispCoeff4MuX": "applied_field_x_oe",
    "DispCoeff4MuY": "applied_field_y_oe",
    "DispCoeff4MuZ": "applied_field_z_oe",
    "GyroMuFreq": "reference_frequency_ghz",
    "UseSISystem": "use_si_system",
}

_SUMMARY_PROPERTY_KEYS = frozenset(
    {
        "type",
        "epsilon",
        "epsilon_x",
        "epsilon_y",
        "epsilon_z",
        "mu",
        "mu_x",
        "mu_y",
        "mu_z",
        "conductivity",
        "conductivity_x",
        "conductivity_y",
        "conductivity_z",
        "conductivity_m",
        "conductivity_m_x",
        "conductivity_m_y",
        "conductivity_m_z",
        "tan_d_e",
        "tan_d_m",
    }
)

_BUILTIN_MATERIAL_NAMES = frozenset(
    {"vacuum", "air", "pec", "pml", "open", "perfect electric conductor"}
)


def _project_material_query(with_properties: bool) -> str:
    block = _PROJECT_PROPERTIES_BLOCK if with_properties else ""
    return _PROJECT_MATERIAL_QUERY_TEMPLATE.format(properties=block)


def _normalize_live_properties(raw: dict[str, Any]) -> dict[str, Any]:
    props: dict[str, Any] = {}

    def collapse(prefix: str, scalar_key: str) -> None:
        values = [raw.get(f"{prefix}_{axis}") for axis in ("x", "y", "z")]
        if any(value is None for value in values):
            return
        if all(isinstance(value, (int, float)) for value in values) and (
            abs(values[0] - values[1]) < 1e-12 and abs(values[0] - values[2]) < 1e-12
        ):
            props[scalar_key] = values[0]
        else:
            props[f"{scalar_key}_x"], props[f"{scalar_key}_y"], props[f"{scalar_key}_z"] = values

    collapse("epsilon", "epsilon")
    collapse("mu", "mu")
    collapse("sigma", "conductivity")
    collapse("sigma_m", "conductivity_m")
    colour = [raw.get(f"colour_{channel}") for channel in ("r", "g", "b")]
    if all(value is not None for value in colour):
        props["colour"] = colour
    return props


def _query_project_materials(
    ctx: ToolContext, project_path: str, *, with_properties: bool
) -> tuple[list[dict[str, Any]], list[str]]:
    rows = query_line(ctx, _project_material_query(with_properties))
    order: list[tuple[int, str]] = []
    entries: dict[str, dict[str, Any]] = {}
    raw_props: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for row in rows:
        parts = row.rstrip("\r").split("\t")
        tag = parts[0]
        if tag == "E" and len(parts) >= 2:
            errors.append(" ".join(parts[1:]))
        elif tag == "M" and len(parts) >= 4:
            try:
                index = int(parts[1])
            except ValueError:
                index = len(order)
            name = parts[2]
            if name not in entries:
                order.append((index, name))
                entries[name] = {"name": name, "type": parts[3]}
            else:
                entries[name]["type"] = parts[3]
        elif tag == "P" and len(parts) >= 4:
            name, field, value = parts[1], parts[2], "\t".join(parts[3:])
            raw_props.setdefault(name, {})[field] = to_scaler(value)
    if errors and not entries:
        raise RuntimeError(
            f"failed to query materials in project '{project_path}': {'; '.join(errors)}"
        )
    order.sort(key=lambda item: item[0])
    materials: list[dict[str, Any]] = []
    for _, name in order:
        entry = entries[name]
        entry["properties"] = _normalize_live_properties(raw_props.get(name, {}))
        materials.append(entry)
    return materials, errors


def _model_history_path(project_path: str) -> Path:
    return Path(project_path).expanduser().with_suffix("") / "Model" / "3D" / "ModelHistory.json"


def _coerce_history_value(value: Any) -> Any:
    if isinstance(value, list):
        return [_coerce_history_value(item) for item in value]
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
        return to_scaler(value)
    return value


def _load_project_material_history(project_path: str) -> dict[str, dict[str, Any]]:
    path = _model_history_path(project_path)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    items = data.get("history") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return {}
    result: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        caption = str(item.get("caption", ""))
        if not caption.lower().startswith("define material:"):
            continue
        name = caption.split(":", 1)[1].strip()
        if not name:
            continue
        params: dict[str, Any] = {}
        for line in item.get("code") or []:
            match = _HISTORY_ASSIGN_RE.match(str(line))
            if not match:
                continue
            key, rest = match.group(1), match.group(2).strip()
            tokens = _HISTORY_QUOTED_RE.findall(rest)
            if tokens:
                values = [token.replace('""', '"') for token in tokens]
                raw_value: Any = values[0] if len(values) == 1 else values
            else:
                raw_value = rest
            params[key] = _coerce_history_value(raw_value)
        normalized: dict[str, Any] = {}
        for raw_key, mapped_key in _HISTORY_KEY_MAP.items():
            if raw_key in params:
                normalized[mapped_key] = params[raw_key]
        # New Gyrotropic Gauss definitions give the bias as a vector (Hx, Hy, Hz):
        # report the magnitude as applied_field_oe and the axis when it is single-axis.
        components = {
            axis: normalized.pop(f"applied_field_{axis}_oe", None)
            for axis in ("x", "y", "z")
        }
        if any(value is not None for value in components.values()):
            numeric = {
                axis: float(value or 0.0)
                for axis, value in components.items()
                if isinstance(value, (int, float)) or value is None
            }
            nonzero = [axis for axis, value in numeric.items() if abs(value) > 0]
            if len(nonzero) == 1:
                axis = nonzero[0]
                normalized["applied_field_oe"] = numeric[axis]
                normalized["applied_field_axis"] = axis
        if normalized:
            result[name] = normalized
    return result


def _find_history_parameters(
    history: dict[str, dict[str, Any]], name: str
) -> dict[str, Any] | None:
    if name in history:
        return history[name]
    lowered = name.casefold()
    for key, value in history.items():
        if key.casefold() == lowered:
            return value
    return None


def _is_builtin_material(name: str, material_type: str) -> bool:
    normalized = name.strip().casefold()
    return (
        material_type.strip().lower() == "pec"
        or normalized in _BUILTIN_MATERIAL_NAMES
        or normalized.startswith("air_")
        or normalized.startswith("$")
    )


@tool(
    path=("material", "list"),
    description="List materials from the installed CST library, bundled database, or current project.",
)
def material_list(args: MaterialListInput, ctx: ToolContext) -> dict[str, Any]:
    if args.source == "project":
        project_path = args.project_path
        if project_path is None:
            raise ValueError("project_path is required when source='project'")
        with_properties = args.detail != "names"
        entries, warnings = _query_project_materials(
            ctx, project_path, with_properties=with_properties
        )
        history = _load_project_material_history(project_path) if with_properties else {}
        materials: list[dict[str, Any]] = []
        for entry in entries:
            item: dict[str, Any] = {
                "name": entry["name"],
                "type": entry["type"],
                "builtin": _is_builtin_material(entry["name"], entry["type"]),
            }
            if with_properties:
                properties: dict[str, Any] = {}
                history_params = _find_history_parameters(history, entry["name"])
                if history_params is not None:
                    properties.update(history_params)
                properties.update(entry["properties"])
                if entry["type"]:
                    properties["type"] = entry["type"]
                if args.detail == "summary":
                    properties = {
                        key: value
                        for key, value in properties.items()
                        if key in _SUMMARY_PROPERTY_KEYS
                    }
                item["properties"] = properties
            materials.append(item)
        data: dict[str, Any] = {
            "source": "project",
            "project_path": project_path,
            "detail": args.detail,
            "count": len(materials),
            "materials": materials,
        }
        if warnings:
            data["warnings"] = warnings
        return data

    if args.source == "bundled":
        db = _load_bundled_materials()
        if args.type is not None:
            category = _CATEGORY_MAP[args.type]
            materials = db.get(category, [])
            return {
                "source": "bundled",
                "category": args.type,
                "count": len(materials),
                "materials": materials,
            }
        materials = []
        for category, items in db.items():
            materials.extend({**material, "category": category} for material in items)
        return {
            "source": "bundled",
            "category": "all",
            "count": len(materials),
            "materials": materials,
        }

    if args.type is not None:
        raise ValueError("type filter is only supported with source='bundled'")
    directory = _library_dir()
    names = sorted(path.stem for path in directory.glob("*.mtd"))
    return {
        "source": "library",
        "library_dir": str(directory),
        "count": len(names),
        "materials": names,
    }


@tool(
    path=("material", "info"),
    description="Show a material's electromagnetic properties (epsilon, mu, conductivity, loss tangent).",
)
def material_info(args: MaterialInfoInput, ctx: ToolContext) -> dict[str, Any]:
    use_project = args.source == "project" or (
        args.source is None and bool(args.project_path)
    )
    if use_project:
        project_path = args.project_path
        if project_path is None:
            raise ValueError("project_path is required when source='project'")
        entries, warnings = _query_project_materials(
            ctx, project_path, with_properties=True
        )
        target = next(
            (entry for entry in entries if entry["name"].casefold() == args.name.casefold()),
            None,
        )
        if target is None:
            available = ", ".join(entry["name"] for entry in entries) or "(none)"
            raise ValueError(
                f"Material '{args.name}' not found in project; available: {available}"
            )
        history = _load_project_material_history(project_path)
        history_params = _find_history_parameters(history, target["name"])
        properties: dict[str, Any] = {}
        if history_params is not None:
            properties.update(history_params)
        properties.update(target["properties"])
        if target["type"]:
            properties["type"] = target["type"]
        data: dict[str, Any] = {
            "name": target["name"],
            "source": "project",
            "category": "project",
            "type": target["type"],
            "definition_source": "live+history" if history_params is not None else "live",
            "properties": properties,
        }
        if warnings:
            data["warnings"] = warnings
        return data

    found = _find_bundled_material(args.name)
    if found is None:
        raise ValueError(f"Material '{args.name}' not found in bundled database")
    category, material = found
    return {
        "name": material.get("name", args.name),
        "category": category,
        "properties": {
            key: value for key, value in material.items() if key != "name"
        },
    }


def _library_mtd_path(library_name: str) -> Path:
    directory = _library_dir()
    direct = directory / f"{library_name}.mtd"
    if direct.is_file():
        return direct
    lowered = library_name.lower()
    for candidate in directory.glob("*.mtd"):
        if candidate.stem.lower() == lowered:
            return candidate
    raise FileNotFoundError(
        f"material '{library_name}' not found in CST materials library: {directory}"
    )


def _mtd_definition_lines(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    if "[Definition]" not in text:
        raise ValueError(f"not a CST material library file (missing [Definition]): {path}")
    body = text.split("[Definition]", 1)[1]
    for marker in ("[Type]", "[Attributes]", "[Description]"):
        if marker in body:
            body = body.split(marker, 1)[0]
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    if not any(line.lower().startswith(".create") for line in lines):
        lines.append(".Create")
    return lines


@tool(
    path=("material", "load"),
    description="Load a material from the CST materials library by its library name.",
)
def material_load(args: MaterialLoadInput, ctx: ToolContext) -> dict[str, Any]:
    target = args.target_name or args.library_name
    definition = _mtd_definition_lines(_library_mtd_path(args.library_name))
    code = (
        "With Material\n"
        "  .Reset\n"
        f'  .Name "{vba_escape(target, "name")}"\n'
        + "\n".join(f"  {line}" for line in definition)
        + "\nEnd With"
    )
    return add_history(
        ctx, args.project_path, f"Define Material:{target}", code
    )


@tool(
    path=("material", "create"),
    description="Create a custom material: basic, lossy metal, anisotropic, or a dispersive model.",
)
def material_create(args: MaterialCreateInput, ctx: ToolContext) -> dict[str, Any]:
    code = material_create_vba(args)
    return add_history(
        ctx, args.project_path, f"Define Material:{args.name}", code
    )


@tool(
    path=("material", "assign"),
    description="Assign a material to a geometry entity.",
)
def material_assign(args: MaterialAssignInput, ctx: ToolContext) -> dict[str, Any]:
    code = (
        f'Solid.ChangeMaterial "{vba_escape(args.solid, "solid")}", '
        f'"{vba_escape(args.material, "material")}"'
    )
    return add_history(
        ctx, args.project_path, f"change material: {args.solid}", code
    )


@tool(
    path=("material", "delete"),
    description="Delete a material from the current project.",
)
def material_delete(args: MaterialDeleteInput, ctx: ToolContext) -> dict[str, Any]:
    code = VBABuilder("Material").call_with_args("Delete", args.name).build()
    return add_history(
        ctx, args.project_path, f"delete material: {args.name}", code
    )


__all__ = [
    "MaterialAssignInput",
    "MaterialCategory",
    "MaterialCreateInput",
    "MaterialDeleteInput",
    "MaterialInfoInput",
    "MaterialListInput",
    "MaterialLoadInput",
    "MaterialModel",
    "material_assign",
    "material_create",
    "material_create_vba",
    "material_delete",
    "material_info",
    "material_list",
    "material_load",
]
