"""Build with FreeCAD 26.3's Python, or from its Python console:
import runpy
runpy.run_path('/absolute/path/generate_wheel.py', run_name='__main__')

Defaults to the script directory. Set WHEEL_OUTPUT to an empty directory to
generate a variant without overwriting existing CAD files. Units are mm.
Z=0 is the flat print face, +Z points towards the stator and encoder.
"""
import FreeCAD as App

import math
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import Part
import Mesh
import MeshPart
import Sketcher

V = App.Vector
C = Sketcher.Constraint
HERE = Path(__file__).resolve().parent


def dimensions(doc):
    spec = dict(re.findall(r"^(\w+)\s*=\s*([\d.]+) mm", (HERE / "wheel_spec.txt")
                           .read_text(encoding="utf8"), re.M))
    sheet = doc.addObject("Spreadsheet::Sheet", "Dimensions")
    sheet.set("A1", "Dimension")
    sheet.set("B1", "Value")
    sheet.set("C1", "Source / interpretation")
    row = 1

    def add(name, value, note):
        nonlocal row
        row += 1
        cell = f"B{row}"
        sheet.set(f"A{row}", name)
        sheet.set(cell, value)
        sheet.setAlias(cell, name)
        sheet.set(f"C{row}", note)

    derived = {
        "Rotor_Screw_Pitch": "=RotorPCD * sqrt(3) / 2",
        "Rim_Outer_Diameter": "=RimCenterDiameter + 2 * RimFlangeHeight",
        "Rim_Inner_Diameter": "=RimCenterDiameter - 2 * RimWallThickness",
        "Radial_Clearance": "=(RimInnerDiameter - MotorOuterDiameter) / 2",
    }
    for name, value in spec.items():
        if name not in derived:
            add(name.replace("_", ""), value + " mm", "wheel_spec.txt")
    for name, formula in derived.items():
        add(name.replace("_", ""), formula, f"Derived; specification {spec[name]} mm")
    for name, value, note in [
        ("WebThickness", 3, "Rotor mounting plate"),
        ("LipWidth", 1.2, "Axial flange crest"),
        ("BeadSeatWidth", 2.2, "Flat bead land at each end"),
        ("KeeperHeight", 0.8, "Triangular bead keeper, 45 degree sides"),
        ("RotorHoleDiameter", 2.3, "M2 clearance, three holes at 120 degrees"),
        ("BossDiamAllowance", 0.4, "Diametral clearance on through bore"),
    ]:
        add(name, f"{value} mm", "PROVISIONAL - " + note)
    for name, expr, note in [
        ("LipRoot", "=LipWidth + RimFlangeHeight", "45 degree flange relief"),
        ("KeeperStart", "=LipRoot + BeadSeatWidth", "From either end"),
        ("BossHole", "=RotorBossDiameter + BossDiamAllowance", "Through mounting plate"),
        ("CavityDepth", "=RimWidth - WebThickness", "Inside rim"),
        ("StatorProjection", "=MotorHeight - CavityDepth", "Body height assumed to exclude boss"),
    ]:
        add(name, expr, note)
    sheet.setColumnWidth("A", 200)
    sheet.setColumnWidth("B", 110)
    sheet.setColumnWidth("C", 385)
    doc.recompute()
    for name, value in spec.items():
        if abs(getattr(sheet, name.replace("_", "")).Value - float(value)) > 1e-6:
            raise ValueError(f"Inconsistent wheel_spec.txt dimension: {name}")
    return sheet


def bind(sketch, constraint, expression):
    i = sketch.addConstraint(constraint)
    sketch.setExpression(f"Constraints[{i}]", expression)


def circle(sketch, diameter, angle=None):
    center = V()
    if angle is not None:
        radius = sketch.Document.Dimensions.RotorPCD.Value / 2
        center = V(radius * math.cos(math.radians(angle)),
                   radius * math.sin(math.radians(angle)), 0)
    i = sketch.addGeometry(Part.Circle(center, V(0, 0, 1), 1), False)
    if angle is None:
        sketch.addConstraint(C("Coincident", i, 3, -1, 1))
    else:
        bind(sketch, C("DistanceX", i, 3, center.x),
             f"Dimensions.RotorPCD / 2 * cos({angle} deg)")
        if angle == 0:
            sketch.addConstraint(C("PointOnObject", i, 3, -1))
        else:
            bind(sketch, C("DistanceY", i, 3, center.y),
                 f"Dimensions.RotorPCD / 2 * sin({angle} deg)")
    bind(sketch, C("Diameter", i, 2.0), "Dimensions." + diameter)


def rim_profile(sketch, sheet):
    # Each vertex is located by two sheet coordinates. Coincidences close
    # the wire; the zero-height vertices lie on the horizontal sketch axis.
    bore, land, lip = ("RimInnerDiameter / 2", "RimCenterDiameter / 2",
                       "RimOuterDiameter / 2")
    ridge = land + " + KeeperHeight"
    lower = [(lip, "LipWidth"), (land, "LipRoot"), (land, "KeeperStart"),
             (ridge, "KeeperStart + KeeperHeight"),
             (land, "KeeperStart + 2 * KeeperHeight")]
    top = [(r, "RimWidth - (" + z + ")") for r, z in reversed(lower)]
    coords = [(bore, None), (lip, None), *lower, *top,
              (lip, "RimWidth"), (bore, "RimWidth")]
    def evaluate(expr):
        if expr is None:
            return 0.0
        return sheet.evalExpression(expr).Value

    points = [V(evaluate(r), evaluate(z), 0) for r, z in coords]
    for i, point in enumerate(points):
        sketch.addGeometry(Part.LineSegment(point, points[(i+1) % len(points)]), False)
    for i, (r, z) in enumerate(coords):
        sketch.addConstraint(C("Coincident", (i-1) % len(points), 2, i, 1))
        for axis, expr in [("DistanceX", r), ("DistanceY", z)]:
            if expr is None:
                sketch.addConstraint(C("PointOnObject", i, 1, -1))
            else:
                qualified = re.sub(r"[A-Za-z]+", lambda m: "Dimensions." + m[0], expr)
                bind(sketch, C(axis, i, 1, evaluate(expr)), qualified)


def build_rim(doc):
    sheet = dimensions(doc)
    body = doc.addObject("PartDesign::Body", "InWheelRim")
    web = body.newObject("Sketcher::SketchObject", "RotorPlateOutline")
    circle(web, "RimCenterDiameter")
    pad = body.newObject("PartDesign::Pad", "RotorMountingPlate")
    pad.Profile = web
    pad.setExpression("Length", "Dimensions.WebThickness")
    doc.recompute()

    profile = body.newObject("Sketcher::SketchObject", "BeadedRimSection")
    profile.Placement = App.Placement(V(), App.Rotation(V(1, 0, 0), 90))
    rim_profile(profile, sheet)
    rim = body.newObject("PartDesign::Revolution", "BarrelAndBeadSeats")
    rim.Profile = profile
    rim.ReferenceAxis = (profile, ["V_Axis"])
    rim.Angle = 360
    doc.recompute()

    holes = body.newObject("Sketcher::SketchObject", "RotorFastenersAndBoss")
    circle(holes, "BossHole")
    for angle in (0, 120, 240):
        circle(holes, "RotorHoleDiameter", angle)
    pocket = body.newObject("PartDesign::Pocket", "RotorMountingBores")
    pocket.Profile = holes
    pocket.Reversed = True
    pocket.setExpression("Length", "Dimensions.WebThickness")
    doc.recompute()
    for obj in [web, pad, profile, rim, holes]:
        obj.Visibility = False
    pocket.Visibility = True
    return body


def verify_rim(doc):
    doc.recompute()
    for obj in doc.Objects:
        if "Invalid" in obj.State:
            raise ValueError(f"Invalid feature: {obj.Name}")
        if obj.TypeId == "Sketcher::SketchObject" and not obj.FullyConstrained:
            raise ValueError(f"Underconstrained: {obj.Name}")
    shape = doc.InWheelRim.Shape
    assert shape.isValid() and len(shape.Solids) == 1
    p = doc.Dimensions
    def mm(alias):
        return getattr(p, alias).Value

    width, outer, inner, land = map(mm, ("RimWidth", "RimOuterDiameter",
                                         "RimInnerDiameter", "RimCenterDiameter"))
    web, motor = mm("WebThickness"), mm("MotorOuterDiameter")
    def close(a, b):
        assert abs(a - b) < 1e-5, (a, b)

    bounds = shape.optimalBoundingBox(False)
    close(bounds.XLength, outer)
    close(bounds.YLength, outer)
    close(bounds.ZLength, width)
    close((outer - land)/2, mm("RimFlangeHeight"))
    close((land - inner)/2, mm("RimWallThickness"))
    close((inner - motor)/2, mm("RadialClearance"))
    # Intersect the actual solid at midspan to measure the barrel and wall.
    rings = shape.section(Part.makePlane(outer*2, outer*2, V(-outer, -outer, width/2)))
    diameters = sorted({round(2*edge.Curve.Radius, 6) for edge in rings.Edges})
    assert diameters == [round(inner, 6), round(land, 6)]
    shell = Part.makeCylinder(motor/2, mm("MotorHeight"), V(0, 0, web))
    boss = Part.makeCylinder(mm("RotorBossDiameter")/2, mm("RotorBossHeight"),
                             V(0, 0, web), V(0, 0, -1))
    for envelope in (shell, boss):
        close(shape.common(envelope).Volume, 0)
    # Use the circular rims of the finished bores to check size, depth and XY.
    expected = [(0, 0, mm("BossHole"))]
    radius = mm("RotorPCD") / 2
    half_pitch = mm("RotorScrewPitch") / 2
    expected += [(x, y, mm("RotorHoleDiameter")) for x, y in
                 [(radius, 0), (-radius / 2, half_pitch), (-radius / 2, -half_pitch)]]
    for x, y, dia in expected:
        heights = [edge.Curve.Location.z for edge in shape.Edges
                   if isinstance(edge.Curve, Part.Circle)
                   and abs(edge.Curve.Radius*2-dia) < 1e-6
                   and abs(edge.Curve.Location.x-x) < 1e-6
                   and abs(edge.Curve.Location.y-y) < 1e-6]
        assert any(abs(z) < 1e-6 for z in heights)
        assert any(abs(z-web) < 1e-6 for z in heights)
    return shape


def window_parameters(sheet):
    cells = sheet.getNonEmptyCells()
    row = max(int(cell[1:]) for cell in cells)
    for name, value, description in [
        ("HubRadius", "11 mm", "Continuous hub around the rotor screw heads"),
        ("RimLand", "1.8 mm", "Radial land between windows and barrel bore"),
        ("WindowOuterRadius", "=RimInnerDiameter / 2 - RimLand", "Outer window arc"),
        ("WindowInnerAngle", "23 deg", "Window half angle at hub"),
        ("WindowOuterAngle", "28 deg", "Window half angle at rim"),
        ("WindowCornerRadius", "1.5 mm", "Corner blend in the face plane"),
        ("SpokeCount", "5", "Number of identical spokes"),
    ]:
        row += 1
        sheet.set(f"A{row}", name)
        sheet.set(f"B{row}", value)
        sheet.setAlias(f"B{row}", name)
        sheet.set(f"C{row}", "DESIGN - " + description)
    sheet.Document.recompute()


def window_sketch(body, sheet):
    sketch = body.newObject("Sketcher::SketchObject", "SpokeWindowOutline")
    pairs = []
    for radius_name, angle_name in [("HubRadius", "WindowInnerAngle"),
                                    ("WindowOuterRadius", "WindowOuterAngle")]:
        radius = getattr(sheet, radius_name).Value
        angle = math.radians(getattr(sheet, angle_name).Value)
        arc = Part.ArcOfCircle(Part.Circle(V(), V(0, 0, 1), radius), -angle, angle)
        i = sketch.addGeometry(arc, False)
        sketch.addConstraint(C("Coincident", i, 3, -1, 1))
        bind(sketch, C("Radius", i, radius), f"Dimensions.{radius_name}")
        for end, sign in [(1, -1), (2, 1)]:
            bind(sketch, C("DistanceY", i, end, sign * radius * math.sin(angle)),
                             f"{sign} * Dimensions.{radius_name} * sin(Dimensions.{angle_name})")
        pairs.append((arc.StartPoint, arc.EndPoint))
    for end in (1, 2):
        a, b = (pair[end-1] for pair in pairs)
        line = sketch.addGeometry(Part.LineSegment(a, b), False)
        sketch.addConstraint(C("Coincident", line, 1, 0, end))
        sketch.addConstraint(C("Coincident", line, 2, 1, end))
    return sketch


def build(doc):
    body = build_rim(doc)
    sheet = doc.Dimensions
    window_parameters(sheet)
    outline = window_sketch(body, sheet)
    cut = body.newObject("PartDesign::Pocket", "CutSpokeWindow")
    cut.Profile = outline
    cut.Reversed = True
    cut.setExpression("Length", "Dimensions.WebThickness")
    doc.recompute()
    repeat = body.newObject("PartDesign::PolarPattern", "FiveSpokeWindows")
    repeat.Originals = [cut]
    repeat.Axis = (outline, ["N_Axis"])
    repeat.Angle = 360
    repeat.setExpression("Occurrences", "Dimensions.SpokeCount")
    body.Tip = repeat
    doc.recompute()
    # The window corners are axial edges on the two window radii.
    radii = [sheet.HubRadius.Value, sheet.WindowOuterRadius.Value]
    corners = []
    for i, edge in enumerate(repeat.Shape.Edges, start=1):
        bounds = edge.BoundBox
        if bounds.XLength + bounds.YLength < 1e-6 and bounds.ZLength > 1e-6:
            radius = math.hypot(bounds.XMin, bounds.YMin)
            if any(abs(radius-r) < 1e-6 for r in radii):
                corners.append(f"Edge{i}")
    assert len(corners) == 4 * int(sheet.SpokeCount)
    blend = body.newObject("PartDesign::Fillet", "RoundWindowCorners")
    blend.Base = (repeat, corners)
    blend.setExpression("Radius", "Dimensions.WindowCornerRadius")
    doc.recompute()
    for obj in (doc.RotorMountingBores, outline, cut, repeat):
        obj.Visibility = False
    blend.Visibility = True
    return body


def verify(doc):
    shape = verify_rim(doc)
    sheet = doc.Dimensions
    section = shape.section(Part.makePlane(70, 70, V(-35, -35, sheet.WebThickness.Value/2)))
    # The web section contains the outer wire, boss, three bores and five windows.
    assert len(Part.sortEdges(section.Edges)) == 5 + int(sheet.SpokeCount)
    return shape


def main():
    out = Path(os.environ.get("WHEEL_OUTPUT", HERE)).resolve()
    out.mkdir(parents=True, exist_ok=True)
    names = ("wheel.FCStd", "wheel.step", "wheel.stl")
    for name in names:
        if (out / name).exists():
            raise FileExistsError(out / name)
    with TemporaryDirectory(dir=out) as work:
        native, step, stl = [Path(work) / name for name in names]
        doc = App.newDocument("FiveSpokeWheel")
        body = build(doc)
        shape = verify(doc)
        if App.GuiUp:
            import FreeCADGui as Gui
            view = Gui.activeDocument().activeView()
            view.setCameraOrientation(App.Rotation(V(1, 0, 0), 156))
            view.fitAll()
        doc.saveAs(str(native))
        Part.export([body], str(step))
        mesh = MeshPart.meshFromShape(Shape=shape, LinearDeflection=0.02,
                                      AngularDeflection=0.07, Relative=False)
        mesh.write(str(stl))
        volume = shape.Volume
        App.closeDocument(doc.Name)
        doc = App.openDocument(str(native))
        verify(doc)
        App.closeDocument(doc.Name)
        exchange = Part.read(str(step))
        assert exchange.isValid() and len(exchange.Solids) == 1
        assert abs(exchange.Volume - volume) < 1e-4
        mesh = Mesh.Mesh(str(stl))
        assert mesh.isSolid() and mesh.countComponents() == 1
        assert abs(mesh.Volume / volume - 1) < 0.001
        for name in names:
            os.link(Path(work) / name, out / name)
        print(f"Validated: {volume:.2f} mm^3, {mesh.CountFacets} triangles")


if __name__ == "__main__":
    main()
