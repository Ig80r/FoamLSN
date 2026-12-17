"""Write consistent gravity for standalone CFD and the coupled DEM/CFD models."""

import re

from .geometry import foam_vector
from .mesh import dictionary_header


def gravity_field(gravity):
    return (dictionary_header("g", "uniformDimensionedVectorField") +
            f"dimensions [0 1 -2 0 0 0 0];\nvalue {foam_vector(gravity.vector)};\n")


def gravity_source(gravity):
    """Uniform acceleration in constant-density CFD; p includes hydrostatics."""
    return dictionary_header("fvOptions") + f"""foamlsnGravity
{{
    type vectorSemiImplicitSource;
    active true;
    vectorSemiImplicitSourceCoeffs
    {{
        selectionMode all;
        volumeMode specific;
        injectionRateSuSp
        {{
            U ({foam_vector(gravity.vector)} 0);
        }}
    }}
}}
"""


def dem_gravity(script, gravity):
    pattern = r"(?m)^\s*fix\s+\S+\s+all\s+gravity[^\n]*$"
    if gravity.enabled:
        direction = tuple(-1 if v < 0 else 1 if v > 0 else 0 for v in gravity.vector)
        command = (f"fix gravi all gravity {gravity.acceleration:.15g} vector " +
                   " ".join(str(v) for v in direction))
    else:
        command = "# Gravity disabled: no DEM body-force fix."
    script, count = re.subn(pattern, lambda _: command, script)
    if count != 1:
        raise ValueError("O tutorial deve conter exatamente um comando de gravidade DEM.")
    return script
