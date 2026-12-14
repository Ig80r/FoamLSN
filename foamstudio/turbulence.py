"""Initial and boundary fields for two-equation RAS models."""

import math

from .mesh import dictionary_header


def ras_fields(flow, patches):
    k = 1.5 * (flow.intensity * flow.inlet_speed) ** 2
    omega = math.sqrt(k) / (0.09 ** 0.25 * flow.turbulent_length)
    epsilon = 0.09 * k * omega
    second = (("omega", omega, "[0 0 -1 0 0 0 0]", "omegaWallFunction") if flow.turbulence_dissipation == "omega" else
              ("epsilon", epsilon, "[0 2 -3 0 0 0 0]", "epsilonWallFunction"))
    files = {}
    for name, value, dimensions, wall in (
        ("k", k, "[0 2 -2 0 0 0 0]", "kqRWallFunction"),
        second,
        ("nut", k / omega, "[0 2 -1 0 0 0 0]", "nutkWallFunction"),
    ):
        outlet = "calculated; value uniform 0" if name == "nut" else (
            f"inletOutlet; inletValue uniform {value:.15g}; value uniform {value:.15g}"
            if flow.transient else "zeroGradient"
        )
        registrations = []
        for patch, role in patches:
            conditions = {
                "inlet": f"fixedValue; value uniform {value:.15g}" if name != "nut" else "calculated; value uniform 0",
                "outlet": outlet,
                "slip": "zeroGradient" if name != "nut" else "calculated; value uniform 0",
                "wall": f"{wall}; value uniform {(0 if name == 'nut' else value):.15g}",
                "cyclic": "cyclic", "empty": "empty",
            }
            registrations.append(f"    {patch} {{ type {conditions[role]}; }}")
        fields = "\n".join(registrations)
        files[f"0/{name}"] = dictionary_header(name, "volScalarField") + f"""dimensions {dimensions};
internalField uniform {value:.15g};
boundaryField
{{
{fields}
}}
"""
    return files
