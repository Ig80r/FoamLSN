"""Initial fields and runtime dictionaries for incompressible turbulence."""

import math

from .mesh import dictionary_header


def turbulence_properties(flow):
    item=flow.model
    if not flow.turbulent:
        return 'simulationType laminar;\n'
    kind=item.simulation_type
    settings=''
    if kind=='LES':
        delta='IDDESDelta' if item.name.endswith('IDDES') else 'maxDeltaxyz' if item.family=='DES' else 'cubeRootVol'
        settings=f'    delta {delta};\n'
        if delta=='IDDESDelta':settings+='    IDDESDeltaCoeffs { delta maxDeltaxyz; }\n'
        if item.key in ('dynamic_keqn','dynamic_lagrangian'):
            settings+=f'    {item.name}Coeffs {{ filter simple; }}\n'
    if item.key=='sst_sas':
        settings+='    kOmegaSSTSASCoeffs { delta cubeRootVol; }\n'
    return (f'simulationType {kind};\n{kind}\n{{\n    {kind}Model {item.name};\n'
            f'    turbulence on;\n    printCoeffs on;\n{settings}}}\n')


def ras_fields(flow, patches):
    """Kept as a public compatibility name; supports RANS, SAS, DES and LES."""
    if not flow.turbulent:return {}
    item=flow.model
    k = 1.5 * (flow.intensity * flow.inlet_speed) ** 2
    omega = math.sqrt(k) / (0.09 ** 0.25 * flow.turbulent_length)
    epsilon = 0.09 * k * omega
    tu=100*flow.intensity
    re_theta=(1173.51-589.428*tu+.2196/tu**2) if tu<=1.3 else 331.5/(tu-.5658)**.671
    stress='('+ ' '.join(f'{v:.15g}' for v in (2*k/3,0,0,2*k/3,0,2*k/3))+')'
    definitions={
        'k':(k,'[0 2 -2 0 0 0 0]','kqRWallFunction'),
        'kt':(k,'[0 2 -2 0 0 0 0]','fixedValue'),
        'kl':(max(k*.01,1e-12),'[0 2 -2 0 0 0 0]','fixedValue'),
        'omega':(omega,'[0 0 -1 0 0 0 0]','omegaWallFunction'),
        'epsilon':(epsilon,'[0 2 -3 0 0 0 0]','epsilonWallFunction'),
        'nuTilda':(max(k/omega,3*flow.viscosity),'[0 2 -1 0 0 0 0]','fixedValue'),
        'nut':(k/omega,'[0 2 -1 0 0 0 0]','nutkWallFunction'),
        'q':(math.sqrt(k),'[0 1 -1 0 0 0 0]','fixedValue'),
        'zeta':(epsilon/(2*math.sqrt(k)),'[0 1 -2 0 0 0 0]','fixedValue'),
        'gammaInt':(1.,'[0 0 0 0 0 0 0]','zeroGradient'),
        'ReThetat':(re_theta,'[0 0 0 0 0 0 0]','zeroGradient'),
        'phit':(.66,'[0 0 0 0 0 0 0]','fixedValue'),
        'v2':(2*k/3,'[0 2 -2 0 0 0 0]','fixedValue'),
        'f':(1.,'[0 0 0 0 0 0 0]' if item.key=='ebrsm' else '[0 0 -1 0 0 0 0]','fixedValue'),
        'R':(stress,'[0 2 -2 0 0 0 0]','kqRWallFunction'),
        'B':(stress,'[0 2 -2 0 0 0 0]','fixedValue'),
        'flm':(1e-12,'[0 4 -4 0 0 0 0]','zeroGradient'),
        'fmm':(1e-10,'[0 4 -4 0 0 0 0]','zeroGradient'),
    }
    files = {}
    for name in (*item.initial_fields,'nut'):
        value,dimensions,wall=definitions[name]
        tensor=name in ('R','B')
        value=value if tensor else f'{value:.15g}'
        zero='(0 0 0 0 0 0)' if tensor else '0'
        if item.low_re:
            if name in ('k','R'):wall='fixedValue'
            if name=='epsilon':wall='zeroGradient' if item.key=='lam_bremhorst' else 'epsilonWallFunction' if item.key in ('phitf','ebrsm','v2f') else 'fixedValue'
        if name=='nut' and (item.simulation_type=='LES' or 'nuTilda' in item.fields):
            wall='nutUSpaldingWallFunction'
        if name=='nut' and item.low_re:wall='fixedValue'
        wall_value=zero if wall=='fixedValue' or name=='nut' else value
        if wall=='fixedValue' and item.low_re and name in ('k','kt','kl','epsilon','phit','v2'):
            wall_value='1e-12'
        if wall=='fixedValue' and name=='R' and item.low_re:
            wall_value='(1e-12 0 0 1e-12 0 1e-12)'
        outlet = "calculated; value uniform 0" if name == "nut" else (
            f"inletOutlet; inletValue uniform {value}; value uniform {value}"
            if flow.transient else "zeroGradient"
        )
        registrations = []
        for patch, role in patches:
            conditions = {
                "inlet": f"fixedValue; value uniform {value}" if name != "nut" else "calculated; value uniform 0",
                "outlet": outlet,
                "slip": "zeroGradient" if name != "nut" else "calculated; value uniform 0",
                "wall": f"{wall}; value uniform {wall_value}",
                "cyclic": "cyclic", "empty": "empty",
            }
            registrations.append(f"    {patch} {{ type {conditions[role]}; }}")
        fields = "\n".join(registrations)
        files[f"0/{name}"] = dictionary_header(name, "volSymmTensorField" if tensor else "volScalarField") + f"""dimensions {dimensions};
internalField uniform {value};
boundaryField
{{
{fields}
}}
"""
    return files
