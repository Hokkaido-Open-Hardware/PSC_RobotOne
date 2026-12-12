"""FreeCAD 26.3 Python console: import runpy; runpy.run_path(path)["main"]().
MOTOR_OUTPUT selects the output directory. The reference STEP is needed only
when regenerating. The FCStd contains the extracted exterior tooling.
"""
import FreeCAD as App
import Import
import Part
import Sketcher
import math
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from itertools import combinations, product

HERE = Path(__file__).resolve().parent
NAME = "bldc_motor_2208_80T"
V = App.Vector
Z = V(0, 0, 1)
SILVER, BLACK = (.78, .80, .83), (.10, .11, .125)
STEEL, IRON, COPPER, MAGNET = (.65, .69, .73), (.29, .31, .33), (.80, .37, .14), (.25, .26, .28)
ROWS = [
    ("MotorHeight", "24.25 mm", "Mount to mount, assembled STEP"),
    ("StatorPitchX", "19 mm", "Opposed pair"), ("StatorPitchY", "16 mm", "Opposed pair"),
    ("RotorPCD", "12 mm", "Three M2 holes at 120 degree intervals"),
    ("StatorBore", "3 mm", "Nominal M3 in STEP"), ("RotorBore", "2 mm", "Nominal M2 in STEP"),
    ("BossDiameter", "8 mm", "Cylindrical land"), ("BossHeight", "1.5 mm", "Above mounting face"),
    ("BossRound", "0.2 mm", "Root and tip rounds"),
    ("ShaftDiameter", "3 mm", "Rear journal"), ("RearExtension", "1.9 mm", "Behind fixed face"),
    ("BearingOD", "8 mm", "Assumed sealed ring"), ("BearingWidth", "2.5 mm", "Assumed"),
    ("MagnetID", "22.7 mm", "Reference bell bore"), ("MagnetOD", "24.8 mm", "Assumed pocket"),
    ("MagnetHeight", "10 mm", "Assumed"), ("MagnetArc", "24 deg", "Assumed sector, 14 repeats"),
    ("RotorAngle", "0 deg", "Moving assembly about Z"),
    ("SensorDiameter", "30 mm", "Reserved envelope"), ("SensorDepth", "4 mm", "Reserved envelope"),
    ("SensorGap", "2 mm", "Behind shaft end"),
]


def data_sheet(doc):
    s = doc.addObject("Spreadsheet::Sheet", "Dimensions")
    for i, (name, value, note) in enumerate(ROWS, 2):
        for col, val in zip("ABC", (name, value, note)):
            s.set(f"{col}{i}", val)
        s.setAlias(f"B{i}", name)
    for c, label, width in zip("ABC", ("Parameter", "Value", "Basis"), (190, 110, 340)):
        s.set(c + "1", label)
        s.setColumnWidth(c, width)
    doc.recompute()
    return s


def reference_shapes(work):
    relative = Path("external/Micro-Wheeled_leg-Robot/1.RobotModel/OriginalRobotModel.stp")
    src = next(p / relative for p in HERE.parents if (p / relative).is_file()).read_text()
    entities = {int(i): v for i, v in re.findall(r"#(\d+)\s*=\s*(.*?);", src, re.S)}
    results = []
    # The reference uses supplemental BREP representations. Follow only the
    # two product definitions and their BREP links (repository revision in spec).
    for label, product_id, roots, offset in [
            ("BASE", 172242, (3142, 171886, 3101), 3.475),
            ("OUTRUNNER", 172243, (3143, 171887, 3102), 16.55)]:
        assert "QUANUM GIMBAL MOTOR 2208 " + label in entities[product_id]
        ids = set()
        def collect(i):
            if i not in ids:
                ids.add(i)
                for child in re.findall(r"#(\d+)", entities[i]):
                    collect(int(child))
        for root in roots:
            collect(root)
        path = work / (label + ".step")
        path.write_text(src.split("DATA;")[0] + "DATA;\n" +
                        "\n".join(f"#{i}={entities[i]};" for i in sorted(ids)) +
                        "\nENDSEC;\nEND-ISO-10303-21;")
        shape = Part.read(str(path)).Solids[0]
        shape.rotate(V(), V(1, 1, 1), 120)  # X,Y,Z <- original Z,X,Y
        shape.translate(V(0, 0, offset))
        results.append(shape)
    return results


def cylinder(r, z, h, x=0, y=0, angle=360):
    return Part.makeCylinder(r, h, V(x, y, z), Z, angle)


def body(group, name, shape=None):
    b = group.newObject("PartDesign::Body", name)
    if shape is not None:
        feature = b.newObject("PartDesign::Feature", name + "Blank")
        feature.Label = name + " | reference profile"
        feature.Shape = shape
    return b


def finish(b, color):
    b.Document.recompute()
    for item in b.Group:
        item.Visibility = item == b.Tip
    b.Visibility = True
    if App.GuiUp:
        for item in (b, b.Tip):
            item.ViewObject.ShapeColor = color
            item.ViewObject.Deviation = .12


def primitive(b, name, kind, radius, height, base):
    f = b.newObject("PartDesign::" + kind + "Cylinder", name)
    for prop, val in (("Radius", radius), ("Height", height), ("Placement.Base.z", base)):
        if isinstance(val, str):
            f.setExpression(prop, val)
        elif prop == "Placement.Base.z":
            f.Placement = App.Placement(V(0, 0, val), App.Rotation())
        else:
            setattr(f, prop, val)
    return f


def mounting_pocket(b, stator):
    sk = b.newObject("Sketcher::SketchObject", "FixedHoleCentres" if stator else "RotatingHoleCentres")
    z, depth = (0, 1.5) if stator else (21.45, 2.8)
    sk.Placement = App.Placement(V(0, 0, z), App.Rotation())
    if stator:
        centers = [(9.5, 0, "Dimensions.StatorPitchX / 2", None),
                   (-9.5, 0, "-Dimensions.StatorPitchX / 2", None),
                   (0, 8, None, "Dimensions.StatorPitchY / 2"),
                   (0, -8, None, "-Dimensions.StatorPitchY / 2")]
    else:
        radius = b.Document.Dimensions.RotorPCD.Value / 2
        centers = [(radius * math.cos(math.radians(a)), radius * math.sin(math.radians(a)),
                    f"Dimensions.RotorPCD / 2 * cos({a} deg)",
                    f"Dimensions.RotorPCD / 2 * sin({a} deg)" if a else None)
                   for a in (0, 120, 240)]
    for x, y, x_expr, y_expr in centers:
        i = sk.addGeometry(Part.Circle(V(x, y, 0), Z, 1.5 if stator else 1), False)
        for coord, axis, val, expr in (("X", -2, x, x_expr), ("Y", -1, y, y_expr)):
            if expr:
                j = sk.addConstraint(Sketcher.Constraint("Distance" + coord, i, 3, val))
                sk.setExpression(f"Constraints[{j}]", expr)
            else:
                sk.addConstraint(Sketcher.Constraint("PointOnObject", i, 3, axis))
        j = sk.addConstraint(Sketcher.Constraint("Diameter", i, 3 if stator else 2))
        sk.setExpression(f"Constraints[{j}]", "Dimensions." + ("StatorBore" if stator else "RotorBore"))
    cut = b.newObject("PartDesign::Pocket", "StatorThreads" if stator else "RotorThreads")
    cut.Profile, cut.Reversed, cut.Length = sk, True, depth


def housing(fixed, moving, base, rotor):
    floor = base.common(cylinder(14, 0, 1.5))
    annulus = cylinder(14, 1.5, 5.45).cut(cylinder(11.7499, 1.5, 5.45))
    # The other piece in this crop is the moulded reference cable.
    rim = max(base.common(annulus).Solids, key=lambda s: s.Volume)
    blank = floor.fuse(rim).cut(cylinder(4.0, -.01, 2))
    for x, y in ((9.5, 0), (-9.5, 0), (0, 8), (0, -8)):
        blank = blank.fuse(cylinder(1.5, 0, 1.5, x, y))
    stator = body(fixed, "Stator", blank.removeSplitter())
    mounting_pocket(stator, True)
    finish(stator, SILVER)

    # Strip only the integral spindle, boss and nominal bores from the master.
    blank = rotor.cut(cylinder(5, 24.25, 3))
    for a, b in product((-1, 1), repeat=2):
        blank = blank.fuse(cylinder(1, 21.45, 2.8, a * math.sqrt(18), b * math.sqrt(18)))
    # The reference has ventilation slots at the new bolt positions.
    # Add local mounting lands so each bore has a complete cylindrical wall.
    for angle in (0, 120, 240):
        a = math.radians(angle)
        blank = blank.fuse(cylinder(2, 21.45, 2.8, 6 * math.cos(a), 6 * math.sin(a)))
    bell = body(moving, "Rotor", blank.removeSplitter())
    primitive(bell, "MagnetRecess", "Subtractive", "Dimensions.MagnetOD/2",
              "Dimensions.MagnetHeight", 7.55)
    mounting_pocket(bell, False)
    primitive(bell, "ShaftSocket", "Subtractive", "Dimensions.ShaftDiameter/2", 9, 15.25)
    boss = primitive(bell, "Register", "Additive", "Dimensions.BossDiameter/2",
                     "Dimensions.BossHeight", 24.25)
    bell.Document.recompute()
    rims = ["Edge%d" % i for i, edge in enumerate(boss.Shape.Edges, 1)
            if isinstance(edge.Curve, Part.Circle) and abs(edge.Curve.Radius - 4) < 1e-6
            and abs(edge.Curve.Location.x) < 1e-6 and edge.BoundBox.ZMin > 24.24]
    assert len(rims) == 2
    fillet = bell.newObject("PartDesign::Fillet", "RegisterRounds")
    fillet.Base = (boss, rims)
    fillet.setExpression("Radius", "Dimensions.BossRound")
    finish(bell, BLACK)
    if App.GuiUp:
        colors = [SILVER if f.CenterOfMass.z > 19.55 else BLACK for f in fillet.Shape.Faces]
        fillet.ViewObject.DiffuseColor = colors
        bell.ViewObject.DiffuseColor = colors


def rounded_block(x, y, z, dx, dy, dz, r):
    block = Part.makeBox(dx, dy, dz, V(x, y, z))
    ends = [e for e in block.Edges if e.BoundBox.XLength > dx - 1e-5]
    return block.makeFillet(r, ends)


def internals(fixed, moving):
    hub = cylinder(5.2, 1.5, 14)
    iron = cylinder(6.0, 5, 9)
    # One radial neck and curved pole shoe per observed winding station.
    tooth = Part.makeBox(4.8, 1.8, 8, V(5.6, -.9, 6))
    shoe = cylinder(11.15, 5, 10).cut(cylinder(10, 5, 10))
    shoe = shoe.common(Part.makeBox(3, 5.4, 10, V(9, -2.7, 5)))
    pole = tooth.fuse(shoe)
    outer = rounded_block(6.25, -2.2, 3.85, 3.35, 4.4, 12.7, 1.6)
    inner = rounded_block(6.15, -1.05, 5.8, 3.55, 2.1, 8.4, .18)
    coil = outer.cut(inner)
    for i in range(9):
        angle = 180 + 40*i
        p, c = pole.copy(), coil.copy()
        for s in (p, c):
            s.rotate(V(), Z, angle)
        iron = iron.fuse(p)
        finish(body(fixed, "CopperCoil%02d" % (i + 1), c), COPPER)
    core = body(fixed, "StatorCore", hub.fuse(iron).removeSplitter())
    primitive(core, "JournalPassage", "Subtractive", "Dimensions.ShaftDiameter/2 + 0.2 mm", 16, 0)
    for n,z in (("Rear", .2), ("Front", 13)):
        primitive(core, n+"Seat", "Subtractive", "Dimensions.BearingOD/2", "Dimensions.BearingWidth", z)
        bearing = body(fixed, n+"Bearing")
        primitive(bearing, n+"OuterRace", "Additive", "Dimensions.BearingOD/2", "Dimensions.BearingWidth", z)
        primitive(bearing, n+"BearingBore", "Subtractive", "Dimensions.ShaftDiameter/2", "Dimensions.BearingWidth", z)
        finish(bearing, STEEL)
    finish(core, IRON)
    for i in range(14):
        magnet = body(moving, "Magnet%02d" % (i + 1))
        seg = primitive(magnet, "MagneticSector", "Additive", "Dimensions.MagnetOD/2", "Dimensions.MagnetHeight", 7.55)
        seg.setExpression("Angle", "Dimensions.MagnetArc")
        primitive(magnet, "PoleInnerFace", "Subtractive", "Dimensions.MagnetID/2", "Dimensions.MagnetHeight", 7.55)
        magnet.Placement = App.Placement(V(), App.Rotation(Z, i*360/14))
        finish(magnet, MAGNET)


def cables(fixed):
    # Flat 3-core tail through the reference southwest slot. Control points
    # follow the molded BASE lead; free cable routing remains provisional.
    diag, across = V(-1,-1,0), V(1,-1,0)
    diag.normalize()
    across.normalize()
    for i, color in enumerate(((.36,.16,.09), (.68,.12,.09), (.90,.51,.12))):
        pts = [diag*r + across*((i-1)*1.4) + Z*z for r,z in
               ((9.7,3.65), (13.8,3.8), (18,5), (21.4,9.5), (25,14.3), (30,16.475))]
        spline = Part.BSplineCurve()
        spline.interpolate(pts)
        path = Part.Wire([spline.toShape()])
        section = Part.Wire([Part.makeCircle(.6, pts[0], spline.tangent(spline.FirstParameter)[0])])
        wire = path.makePipeShell([section], True, False)
        finish(body(fixed, "PhaseLead%d" % (i+1), wire), color)


def build(doc, work):
    data_sheet(doc)
    fixed, moving = (doc.addObject("App::Part", name) for name in ("FixedAssembly","RotatingAssembly"))
    base, rotor = reference_shapes(work)
    housing(fixed, moving, base, rotor)
    clip_region = cylinder(3.1, -.8, .2).cut(cylinder(1.5, -.8, .2))
    clip = body(moving, "RearRetainer", base.common(clip_region))
    clip.setExpression("Placement.Base.z", "24.25 mm - Dimensions.MotorHeight")
    finish(clip, STEEL)
    internals(fixed, moving)
    cables(fixed)
    shaft = body(moving, "Shaft")
    primitive(shaft, "Spindle", "Additive", "Dimensions.ShaftDiameter/2",
              "Dimensions.MotorHeight + Dimensions.RearExtension",
              "24.25 mm - Dimensions.MotorHeight - Dimensions.RearExtension")
    # 0.2 x 45 deg rear chamfer from the reference end section.
    doc.recompute()
    edges = [f"Edge{i}" for i,e in enumerate(shaft.Tip.Shape.Edges,1) if e.BoundBox.ZMax < -1.89]
    ch = shaft.newObject("PartDesign::Chamfer", "SpindleEnd")
    ch.Base, ch.Size = (doc.Spindle, edges), .2
    finish(shaft, STEEL)
    moving.setExpression("Placement", "create(<<placement>>; create(<<vector>>; 0; 0; Dimensions.MotorHeight - 24.25 mm); "
                         "create(<<rotation>>; create(<<vector>>; 0; 0; 1); Dimensions.RotorAngle))")
    space = doc.addObject("Part::Cylinder","SensorKeepout")
    space.setExpression("Radius", "Dimensions.SensorDiameter/2")
    space.setExpression("Height", "Dimensions.SensorDepth")
    space.setExpression("Placement.Base.z", "-Dimensions.RearExtension - Dimensions.SensorGap - Dimensions.SensorDepth")
    space.Visibility = False
    if App.GuiUp:
        import FreeCADGui as Gui
        space.ViewObject.Transparency = 80
        Gui.activeDocument().activeView().viewAxonometric()
        Gui.activeDocument().activeView().fitAll()
    doc.recompute()


def close(a,b,tol=1e-5):
    assert abs(a-b)<tol, (a,b)


def verify(doc):
    doc.recompute(None, True)
    for obj in doc.Objects:
        assert "Invalid" not in obj.State, (obj.Name,obj.State)
        if obj.TypeId=="Sketcher::SketchObject":
            assert obj.FullyConstrained
    bodies = doc.findObjects("PartDesign::Body")
    for b in bodies:
        assert b.Shape.isValid() and len(b.Shape.Solids)==1 and b.Shape.Volume>0,b.Name
    assert len(bodies)==33, len(bodies)
    return bodies


def main():
    out = Path(os.environ.get("MOTOR_OUTPUT", HERE))
    out.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=out) as directory:
        work=Path(directory)
        doc=App.newDocument("Quanum2208")
        try:
            build(doc,work)
            bodies=verify(doc)
            native,step=(work/(NAME+ext) for ext in (".FCStd",".step"))
            doc.saveAs(str(native))
            if App.GuiUp:
                import ImportGui
                ImportGui.export([doc.FixedAssembly, doc.RotatingAssembly], str(step))
            else:
                Import.export([doc.FixedAssembly, doc.RotatingAssembly], str(step))
        finally:
            App.closeDocument(doc.Name)
        doc=App.openDocument(str(native))
        try:
            bodies=verify(doc)
            exchange=Part.read(str(step))
            assert exchange.isValid() and len(exchange.Solids)==len(bodies)
            close(exchange.Volume,sum(b.Shape.Volume for b in bodies),.03)
            verify_motion(doc)
            verify_assembly(doc)
        finally:
            App.closeDocument(doc.Name)
        for path in (native,step):
            os.replace(path,out/path.name)


def verify_motion(doc):
    fixed=Part.makeCompound([b.Shape for b in doc.FixedAssembly.Group])
    moving=Part.makeCompound([b.Shape for b in doc.RotatingAssembly.Group])
    for angle in (0,17,37,90):
        doc.Dimensions.set(doc.Dimensions.getCellFromAlias("RotorAngle"), f"{angle} deg")
        doc.recompute()
        close(math.degrees(doc.Rotor.getGlobalPlacement().Rotation.Angle), angle)
        close(math.degrees(doc.Shaft.getGlobalPlacement().Rotation.Angle), angle)
        close(math.degrees(doc.Stator.getGlobalPlacement().Rotation.Angle), 0)
        turned=moving.copy()
        turned.rotate(V(),Z,angle)
        close(fixed.common(turned).Volume,0)
    doc.Dimensions.set(doc.Dimensions.getCellFromAlias("RotorAngle"), "0 deg")
    doc.recompute()


def verify_assembly(doc):
    bodies = doc.findObjects("PartDesign::Body")
    for a, b in combinations(bodies, 2):
        if a.Shape.BoundBox.intersect(b.Shape.BoundBox):
            close(a.Shape.common(b.Shape).Volume, 0)
    for b in bodies:
        close(b.Shape.common(doc.SensorKeepout.Shape).Volume, 0)

    def bores(shape, radius, z):
        return {(round(f.Surface.Center.x, 4), round(f.Surface.Center.y, 4))
                for f in shape.Faces if isinstance(f.Surface, Part.Cylinder)
                and f.ParameterRange[1] - f.ParameterRange[0] > 2*math.pi - 1e-6
                and abs(f.Surface.Radius-radius)<1e-6
                and f.BoundBox.ZMin-1e-6 <= z <= f.BoundBox.ZMax+1e-6}

    bb = doc.Rotor.Shape.optimalBoundingBox(False)
    for measured, expected in ((bb.XLength, 27.7), (bb.ZMax, 25.75),
                               (doc.Shaft.Shape.optimalBoundingBox(False).ZMin, -1.9)):
        close(measured, expected)
    assert bores(doc.Stator.Shape, 1.5, 0) == {(9.5,0),(-9.5,0),(0,8),(0,-8)}
    half_pitch = round(3 * math.sqrt(3), 4)
    assert bores(doc.Rotor.Shape, 1, 24.25) == {(6, 0), (-3, half_pitch), (-3, -half_pitch)}
    assert bores(doc.Rotor.Shape, 4, 25) == {(0,0)}

    wheel_path = HERE.parent / "wheel" / "wheel.FCStd"
    existing = next((d for d in App.listDocuments().values()
                     if d.FileName and Path(d.FileName).resolve() == wheel_path), None)
    wheel_doc = existing or App.openDocument(str(wheel_path), True)
    try:
        wheel = wheel_doc.InWheelRim.Shape.copy()
    finally:
        if existing is None:
            App.closeDocument(wheel_doc.Name)
    wheel.Placement = App.Placement(V(0,0,27.25), App.Rotation(V(1,0,0),180))
    assert bores(wheel, 1.15, 24.25) == bores(doc.Rotor.Shape, 1, 24.25)
    interference = {}
    for b in bodies:
        volume = b.Shape.common(wheel).Volume
        if volume > 1e-5:
            interference[b.Name] = volume
    assert set(interference) == {"PhaseLead1", "PhaseLead2", "PhaseLead3"}, interference
    print("Wheel intersection (mm^3):", interference)


if __name__=="__main__":
    main()
