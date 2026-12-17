"""Portable ParaView startup scene for coupled fluid and physical DEM glyphs."""
import json


def write_scene(case, config):
    output = case / "foamlsn-paraview"
    scene = output / "abrir_foamlsn.py"
    radius = config.get("diameter_m", .0001) / 2
    bounds = config.get("periodic_bounds_m")
    thickness = bounds[1][2] - bounds[0][2] if bounds else config.get("dimensions_m", (0, 0, radius * 2))[2]
    parameters = {"radius": radius, "thickness": thickness,
                  "cylinder": config.get("particle_geometry") == "cylinder2d",
                  "decomposed": config.get("paraview_decomposed", False)}
    scene.write_text('''# Open with ParaView --script, or Tools > Python Shell > Run Script.
from pathlib import Path
import json
# ParaView --script can execute in a console namespace without __file__.
_scene_file = globals().get("__file__")
folder = Path(_scene_file).resolve().parent if _scene_file else Path(SCENE_FOLDER)
from paraview.simple import *
settings = json.loads(PARAMETERS)
fluid = OpenFOAMReader(registrationName="Fluido CFD", FileName=str(folder.parent / "CFD/case.foam"))
if settings["decomposed"]:
    fluid.CaseType = "Decomposed Case"
fluid.SkipZeroTime = 0
fluid.MeshRegions = ["internalMesh"]
particles = PVDReader(registrationName="Centros DEM (IDs, raios e velocidades)", FileName=str(folder / "particulas.pvd"))
view = GetActiveViewOrCreate("RenderView")
scene = GetAnimationScene()
scene.UpdateAnimationUsingDataTimeSteps()
times = list(particles.TimestepValues)
if times:
    scene.PlayMode = "Snap To TimeSteps"
    scene.StartTime = times[0]
    scene.EndTime = times[-1]
    scene.AnimationTime = times[0]
    view.ViewTime = times[0]
particles.UpdatePipeline(view.ViewTime)
if settings["cylinder"]:
    source = Cylinder(registrationName="Cilindro unitário", Radius=1.0,
                      Height=settings["thickness"] / settings["radius"], Resolution=24)
    aligned = Transform(Input=source)
    aligned.Transform.Rotate = [90, 0, 0]
    glyph = GlyphWithCustomSource(registrationName="Partículas DEM", Input=particles, GlyphSource=aligned)
    Hide(source, view)
    Hide(aligned, view)
else:
    glyph = Glyph(registrationName="Partículas DEM", Input=particles, GlyphType="Sphere")
    glyph.GlyphType.Radius = 1.0
    glyph.GlyphType.ThetaResolution = 16
    glyph.GlyphType.PhiResolution = 12
glyph.OrientationArray = ["POINTS", "No orientation array"]
glyph.ScaleArray = ["POINTS", "Raio_m"]
glyph.ScaleFactor = 1.0
glyph.GlyphMode = "All Points"
Hide(particles, view)
fluid_display = Show(fluid, view)
fluid_display.ColorArrayName = ["POINTS", ""]
fluid_display.DiffuseColor = [0.22, 0.65, 0.38]
fluid_display.Opacity = 0.12
display = Show(glyph, view)
display.ColorArrayName = ["POINTS", ""]
display.DiffuseColor = [1.0, 0.38, 0.04]
SetActiveSource(glyph)
view.ResetCamera()
if settings["cylinder"]:
    view.CameraPosition = [view.CameraFocalPoint[0], view.CameraFocalPoint[1], view.CameraFocalPoint[2] + 1]
    view.CameraViewUp = [0, 1, 0]
    view.CameraParallelProjection = 1
    view.ResetCamera()
Render()
'''.replace("PARAMETERS", repr(json.dumps(parameters))).replace("SCENE_FOLDER", repr(str(output.resolve()))).encode("ascii", "backslashreplace").decode("ascii"), encoding="ascii")
    return scene
