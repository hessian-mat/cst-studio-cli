from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..vba import vba_bool, vba_number, vba_string_literal
from ..vba.safety import dimension_expression


def _vba_string(value: Any, field: str = "value") -> str:
    return vba_string_literal(str(value), field)


COMPONENT_TYPES = {
    "block": "Block",
    "probe": "Probe",
    "externalport": "Externalport",
}


def canonical_component_type(value: Any) -> str:
    text = str(value).strip()
    try:
        return COMPONENT_TYPES[text.lower()]
    except KeyError:
        allowed = ", ".join(COMPONENT_TYPES.values())
        raise ValueError(
            f"component_type must be one of: {allowed} (got {value!r})"
        ) from None


@dataclass(frozen=True)
class SchematicEndpoint:
    component_type: str
    name: str
    port_index: int

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "component_type", canonical_component_type(self.component_type)
        )

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "SchematicEndpoint":
        return cls(
            component_type=str(value.get("component_type", "Block")),
            name=str(value["name"]),
            port_index=int(value.get("port_index", 0)),
        )


class CSTSchematicVBA:
    BASIC_BLOCK_TYPES = {
        "resistor": "CircuitBasic\\Resistor",
        "capacitor": "CircuitBasic\\Capacitor",
        "inductor": "CircuitBasic\\Inductor",
        "diode": "CircuitSemi\\Diode",
        "schottky_diode": "CircuitSemi\\Schottky Diode",
        "zener_diode": "CircuitSemi\\Zener Diode",
        "ground": "Ground",
        "touchstone": "Touchstone",
        "spice": "SPICE",
        "mws": "CSTMWS",
        "mws_file": "CSTMWSFile",
        "simulation_project_reference": "SimulationProjectReference",
    }

    @classmethod
    def block(
        cls,
        name: str,
        block_type: str,
        x: int = 50000,
        y: int = 50000,
        rotation: int | float = 0,
        double_properties: dict[str, Any] | None = None,
        integer_properties: dict[str, Any] | None = None,
        string_properties: dict[str, Any] | None = None,
        local_units: dict[str, str] | None = None,
        file_path: str | None = None,
        relative_path: bool = False,
        cache_files: bool | None = None,
        simulation_task: str | None = None,
    ) -> str:
        resolved_type = cls.BASIC_BLOCK_TYPES.get(
            block_type.strip().lower(), block_type.strip()
        )
        if not name.strip():
            raise ValueError("name must not be empty")
        if not resolved_type:
            raise ValueError("block_type must not be empty")

        lines = [
            "With Block",
            "    .Reset",
            f"    .Type({_vba_string(resolved_type, 'block_type')})",
            f"    .Name({_vba_string(name.strip(), 'name')})",
        ]
        if file_path:
            lines.append(f"    .SetRelativePath({vba_bool(relative_path)})")
            lines.append(f"    .SetFile({_vba_string(file_path, 'file_path')})")
        if simulation_task:
            lines.append(
                f"    .SetSimulationTask({_vba_string(simulation_task, 'simulation_task')})"
            )
        lines.append(f"    .Position({int(x)}, {int(y)})")
        if rotation:
            lines.append(f"    .Rotate({vba_number(rotation, 'rotation')})")
        lines.append("    .Create")
        for prop, unit in (local_units or {}).items():
            lines.append(
                "    .SetLocalUnitForProperty("
                f"{_vba_string(prop, 'property')}, {_vba_string(unit, 'unit')})"
            )
        for prop, value in (double_properties or {}).items():
            expression = dimension_expression(value, prop)
            lines.append(
                "    .SetDoubleProperty("
                f"{_vba_string(prop, 'property')}, {_vba_string(expression, 'value')})"
            )
        for prop, value in (integer_properties or {}).items():
            lines.append(
                "    .SetIntegerProperty("
                f"{_vba_string(prop, 'property')}, {_vba_string(str(value), 'value')})"
            )
        for prop, value in (string_properties or {}).items():
            lines.append(
                "    .SetStringProperty("
                f"{_vba_string(prop, 'property')}, {_vba_string(str(value), 'value')})"
            )
        if cache_files is not None:
            lines.append(f"    .SetCacheFiles({vba_bool(cache_files)})")
        lines.append("End With")
        lines.append(
            f"ReportInformationToWindow({_vba_string('created block ' + name.strip(), 'message')})"
        )
        return "\n".join(lines)

    @classmethod
    def resistor(
        cls,
        name: str,
        resistance: Any,
        unit: str = "Ohm",
        x: int = 50000,
        y: int = 50000,
    ) -> str:
        return cls.block(
            name=name,
            block_type="resistor",
            x=x,
            y=y,
            double_properties={"Resistance": resistance},
            local_units={"Resistance": unit},
        )

    @classmethod
    def capacitor(
        cls,
        name: str,
        capacitance: Any,
        unit: str = "pF",
        x: int = 50000,
        y: int = 50000,
    ) -> str:
        return cls.block(
            name=name,
            block_type="capacitor",
            x=x,
            y=y,
            rotation=90,
            double_properties={"Capacitance": capacitance},
            local_units={"Capacitance": unit},
        )

    @classmethod
    def inductor(
        cls,
        name: str,
        inductance: Any,
        unit: str = "nH",
        x: int = 50000,
        y: int = 50000,
    ) -> str:
        return cls.block(
            name=name,
            block_type="inductor",
            x=x,
            y=y,
            double_properties={"Inductance": inductance},
            local_units={"Inductance": unit},
        )

    @classmethod
    def diode(
        cls,
        name: str,
        x: int = 50000,
        y: int = 50000,
        model_type_index: int | None = None,
    ) -> str:
        integer_properties = {}
        if model_type_index is not None:
            integer_properties["Model Type"] = model_type_index
        return cls.block(
            name=name,
            block_type="diode",
            x=x,
            y=y,
            integer_properties=integer_properties,
        )

    @classmethod
    def ground(cls, name: str, x: int = 50000, y: int = 50000) -> str:
        return cls.block(name=name, block_type="ground", x=x, y=y)

    @classmethod
    def external_port(
        cls,
        name: str,
        x: int = 50000,
        y: int = 50000,
        label: str | None = None,
        rotation: int | float = 0,
        number_of_ports: int | None = None,
        differential: bool | None = None,
        common_reference: bool | None = None,
    ) -> str:
        if not name.strip():
            raise ValueError("name must not be empty")
        lines = [
            "With ExternalPort",
            "    .Reset",
            f"    .Name({_vba_string(name.strip(), 'name')})",
        ]
        if number_of_ports is not None:
            lines.append(f"    .SetNumberOfPorts({int(number_of_ports)})")
        if differential is not None:
            lines.append(f"    .SetDifferential({vba_bool(differential)})")
        if common_reference is not None:
            lines.append(f"    .SetCommonReference({vba_bool(common_reference)})")
        lines.append(f"    .Position({int(x)}, {int(y)})")
        if rotation:
            lines.append(f"    .Rotate({vba_number(rotation, 'rotation')})")
        lines.append("    .Create")
        if label is not None:
            lines.append(f"    .SetLabel({_vba_string(label, 'label')})")
        lines.append("End With")
        lines.append(
            "ReportInformationToWindow("
            f"{_vba_string('created external port ' + name.strip(), 'message')})"
        )
        return "\n".join(lines)

    @classmethod
    def connect(
        cls,
        endpoints: list[SchematicEndpoint],
        net_name: str = "",
        create_new_subnet: bool = False,
    ) -> str:
        if len(endpoints) < 2:
            raise ValueError("at least two endpoints are required")
        max_index = len(endpoints) - 1
        variable_suffix = re.sub(r"[^A-Za-z0-9_]", "_", net_name or "auto")
        if not variable_suffix or variable_suffix[0].isdigit():
            variable_suffix = "net_" + variable_suffix
        variable_name = f"ComponentPorts_{variable_suffix}"
        generated_name_var = f"GeneratedNetName_{variable_suffix}"
        lines = [f"Dim {variable_name}({max_index}, 2) As Variant"]
        for index, endpoint in enumerate(endpoints):
            lines.extend(
                [
                    f"{variable_name}({index}, 0) = {_vba_string(endpoint.component_type, 'component_type')}",
                    f"{variable_name}({index}, 1) = {_vba_string(endpoint.name, 'name')}",
                    f"{variable_name}({index}, 2) = {int(endpoint.port_index)}",
                ]
            )
        lines.extend(
            [
                f"Dim {generated_name_var} As String",
                "With Net",
                "    .Reset",
                (
                    f"    {generated_name_var} = .AddComponentPorts(\"\", {variable_name}, "
                    f"{vba_bool(create_new_subnet)})"
                ),
                f"    If {_vba_string(net_name, 'net')} <> \"\" Then .Rename {generated_name_var}, {_vba_string(net_name, 'net')}",
                "    .Apply",
                "End With",
                "ReportInformationToWindow("
                f"{_vba_string('connected ' + str(len(endpoints)) + ' schematic endpoints', 'message')})",
            ]
        )
        return "\n".join(lines)

    @classmethod
    def frequency_sweep(
        cls,
        task_name: str = "SPara1",
        fmin: Any = 0.0,
        fmax: Any = 10.0,
        samples: int = 101,
        unit: str = "GHz",
        circuit_simulator: str = "cst",
        broadband_sweep: bool = False,
        update_existing: bool = True,
    ) -> str:
        if not task_name.strip():
            raise ValueError("task_name must not be empty")
        fmin_text = vba_number(fmin, "f_min")
        fmax_text = vba_number(fmax, "f_max")
        lines = [
            "With SimulationTask",
            "    .Reset",
            f"    .Name({_vba_string(task_name.strip(), 'task')})",
        ]
        if update_existing:
            lines.extend(
                [
                    "    If Not .DoesExist Then",
                    '        .Type("S-Parameters")',
                    "        .Create",
                    "    End If",
                ]
            )
        else:
            lines.extend(
                [
                    '    .Type("S-Parameters")',
                    "    .Create",
                ]
            )
        lines.extend(
            [
                f"    .SetLocalUnit(\"Frequency\", {_vba_string(unit, 'unit')})",
                '    .SetProperty("maximum frequency range", "False")',
                f"    .SetProperty(\"fmin\", {vba_string_literal(fmin_text, 'f_min')})",
                f"    .SetProperty(\"fmax\", {vba_string_literal(fmax_text, 'f_max')})",
                f"    .SetSweepData({fmin_text}, {fmax_text}, {int(samples)})",
                f"    .SetProperty(\"circuit simulator\", {_vba_string(circuit_simulator, 'circuit_simulator')})",
                f"    .SetProperty(\"broadband sweep\", {_vba_string(vba_bool(broadband_sweep), 'broadband_sweep')})",
                "End With",
                "ReportInformationToWindow("
                f"{_vba_string('configured frequency sweep ' + task_name.strip(), 'message')})",
            ]
        )
        return "\n".join(lines)

    @classmethod
    def parameter_sweep(
        cls,
        sweep_task_name: str,
        sequence_name: str,
        parameter_name: str,
        points: list[Any],
        simulation_type: str = "",
        start: bool = False,
    ) -> str:
        if not points:
            raise ValueError("points must not be empty")
        point_string = " ; ".join(
            dimension_expression(point, "points") for point in points
        )
        lines = [
            f"StoreParameter {_vba_string(parameter_name, 'parameter')}, "
            f"{_vba_string(dimension_expression(points[0], 'points'), 'points')}",
            "With SimulationTask",
            "    .Reset",
            f"    .Name({_vba_string(sweep_task_name, 'task')})",
            "    If Not .DoesExist Then",
            '        .Type("parameter sweep")',
            "        .Create",
            "    End If",
            "End With",
            "With DSParameterSweep",
            f"    .SetSimulationType({_vba_string(simulation_type or sweep_task_name, 'simulation_type')})",
            f"    .AddSequence({_vba_string(sequence_name, 'sequence')})",
            "    .AddParameter_ArbitraryPoints("
            f"{_vba_string(sequence_name, 'sequence')}, "
            f"{_vba_string(parameter_name, 'parameter')}, "
            f"{_vba_string(point_string, 'points')})",
        ]
        if start:
            lines.append("    .Start")
        lines.extend(
            [
                "End With",
                "ReportInformationToWindow("
                f"{_vba_string('configured parameter sweep ' + sweep_task_name, 'message')})",
            ]
        )
        return "\n".join(lines)

    @classmethod
    def import_spice_model(
        cls,
        spice_netlist: str,
        subcircuit_name: str = "",
        dialect: str = "Combined",
    ) -> str:
        if not spice_netlist.strip():
            raise ValueError("spice_netlist must not be empty")
        escaped = (
            spice_netlist.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        )
        expression = " & vbCrLf & ".join(_vba_string(line, "spice_netlist") for line in escaped)
        return "\n".join(
            [
                f"ImportSPICEFromString({expression}, {_vba_string(subcircuit_name, 'subcircuit_name')}, {_vba_string(dialect, 'dialect')})",
                'ReportInformationToWindow("imported SPICE model")',
            ]
        )


__all__ = ["CSTSchematicVBA", "SchematicEndpoint"]
