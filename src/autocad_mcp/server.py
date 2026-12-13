"""AutoCAD MCP Server — consolidated tools with operation dispatch.

Tools: drawing, entity, layer, block, annotation, pid, architecture, view, system
"""

from __future__ import annotations

import structlog
from mcp.server.fastmcp import FastMCP

from autocad_mcp import __version__
from autocad_mcp.client import (
    _json,
    _safe,
    add_screenshot_if_available,
    get_backend,
)

# FastMCP validates return types via Pydantic. Tools that may return
# ImageContent (screenshot) alongside TextContent need a union return type.
ToolResult = str | list

log = structlog.get_logger()

mcp = FastMCP("autocad-mcp")


# ==========================================================================
# 1. drawing — File/drawing management
# ==========================================================================


@mcp.tool(annotations={"title": "AutoCAD Drawing Operations", "readOnlyHint": False}, structured_output=False)
@_safe("drawing")
async def drawing(
    operation: str,
    data: dict | None = None,
    include_screenshot: bool = False,
) -> ToolResult:
    """Drawing file management.

    Operations:
      create     — Create a new empty drawing. data: {name?}
      open       — Open an existing drawing. data: {path}
      info       — Get drawing extents, entity count, layers, blocks.
      save       — Save current drawing. data: {path?} (saves to path if given, else QSAVE)
      save_as_dxf — Export as DXF. data: {path}
      plot_pdf   — Plot to PDF. data: {path}
      purge      — Purge unused objects.
      get_variables — Get system variables. data: {names: [...]}
      undo       — Undo last operation.
      redo       — Redo last undone operation.
    """
    data = data or {}
    backend = await get_backend()

    if operation == "create":
        result = await backend.drawing_create(data.get("name"))
    elif operation == "info":
        result = await backend.drawing_info()
    elif operation == "save":
        result = await backend.drawing_save(data.get("path"))
    elif operation == "save_as_dxf":
        result = await backend.drawing_save_as_dxf(data["path"])
    elif operation == "plot_pdf":
        result = await backend.drawing_plot_pdf(data["path"])
    elif operation == "purge":
        result = await backend.drawing_purge()
    elif operation == "get_variables":
        result = await backend.drawing_get_variables(data.get("names"))
    elif operation == "open":
        result = await backend.drawing_open(data["path"])
    elif operation == "undo":
        result = await backend.undo()
    elif operation == "redo":
        result = await backend.redo()
    else:
        return _json({"error": f"Unknown drawing operation: {operation}"})

    return await add_screenshot_if_available(result, include_screenshot)


# ==========================================================================
# 2. entity — Entity CRUD + modification
# ==========================================================================


@mcp.tool(annotations={"title": "AutoCAD Entity Operations", "readOnlyHint": False}, structured_output=False)
@_safe("entity")
async def entity(
    operation: str,
    x1: float | None = None,
    y1: float | None = None,
    x2: float | None = None,
    y2: float | None = None,
    points: list[list[float]] | None = None,
    layer: str | None = None,
    entity_id: str | None = None,
    data: dict | None = None,
    include_screenshot: bool = False,
) -> ToolResult:
    """Entity creation, querying, and modification.

    Create operations:
      create_line       — x1, y1, x2, y2, layer?
      create_circle     — data: {cx, cy, radius}, layer?
      create_polyline   — points: [[x,y],...], data: {closed?}, layer?
      create_rectangle  — x1, y1, x2, y2, layer?
      create_arc        — data: {cx, cy, radius, start_angle, end_angle}, layer?
      create_ellipse    — data: {cx, cy, major_x, major_y, ratio}, layer?
      create_mtext      — data: {x, y, width, text, height?}, layer?
      create_hatch      — entity_id, data: {pattern?, scale?, angle?}  (pattern SOLID for a fill)

    Read operations:
      list              — layer? → list entities
      count             — layer? → count entities
      get               — entity_id → entity details

    Modify operations:
      copy    — entity_id, data: {dx, dy}
      move    — entity_id, data: {dx, dy}
      rotate  — entity_id, data: {cx, cy, angle}
      scale   — entity_id, data: {cx, cy, factor}
      mirror  — entity_id, x1, y1, x2, y2
      offset  — entity_id, data: {distance}
      array   — entity_id, data: {rows, cols, row_dist, col_dist}
      fillet  — data: {id1, id2, radius}
      chamfer — data: {id1, id2, dist1, dist2}
      erase   — entity_id
    """
    data = data or {}
    backend = await get_backend()

    # --- Create ---
    if operation == "create_line":
        result = await backend.create_line(x1, y1, x2, y2, layer)
    elif operation == "create_circle":
        result = await backend.create_circle(data["cx"], data["cy"], data["radius"], layer)
    elif operation == "create_polyline":
        result = await backend.create_polyline(points or [], data.get("closed", False), layer)
    elif operation == "create_rectangle":
        result = await backend.create_rectangle(x1, y1, x2, y2, layer)
    elif operation == "create_arc":
        result = await backend.create_arc(data["cx"], data["cy"], data["radius"], data["start_angle"], data["end_angle"], layer)
    elif operation == "create_ellipse":
        result = await backend.create_ellipse(data["cx"], data["cy"], data["major_x"], data["major_y"], data["ratio"], layer)
    elif operation == "create_mtext":
        result = await backend.create_mtext(data["x"], data["y"], data["width"], data["text"], data.get("height", 2.5), layer)
    elif operation == "create_hatch":
        result = await backend.create_hatch(entity_id, data.get("pattern", "ANSI31"), data.get("scale", 1.0), data.get("angle", 0.0))
    # --- Read ---
    elif operation == "list":
        result = await backend.entity_list(layer)
    elif operation == "count":
        result = await backend.entity_count(layer)
    elif operation == "get":
        result = await backend.entity_get(entity_id)
    # --- Modify ---
    elif operation == "copy":
        result = await backend.entity_copy(entity_id, data["dx"], data["dy"])
    elif operation == "move":
        result = await backend.entity_move(entity_id, data["dx"], data["dy"])
    elif operation == "rotate":
        result = await backend.entity_rotate(entity_id, data["cx"], data["cy"], data["angle"])
    elif operation == "scale":
        result = await backend.entity_scale(entity_id, data["cx"], data["cy"], data["factor"])
    elif operation == "mirror":
        result = await backend.entity_mirror(entity_id, x1, y1, x2, y2)
    elif operation == "offset":
        result = await backend.entity_offset(entity_id, data["distance"])
    elif operation == "array":
        result = await backend.entity_array(entity_id, data["rows"], data["cols"], data["row_dist"], data["col_dist"])
    elif operation == "fillet":
        result = await backend.entity_fillet(data["id1"], data["id2"], data["radius"])
    elif operation == "chamfer":
        result = await backend.entity_chamfer(data["id1"], data["id2"], data["dist1"], data["dist2"])
    elif operation == "erase":
        result = await backend.entity_erase(entity_id)
    else:
        return _json({"error": f"Unknown entity operation: {operation}"})

    return await add_screenshot_if_available(result, include_screenshot)


# ==========================================================================
# 3. layer — Layer management
# ==========================================================================


@mcp.tool(annotations={"title": "AutoCAD Layer Operations", "readOnlyHint": False}, structured_output=False)
@_safe("layer")
async def layer(
    operation: str,
    data: dict | None = None,
    include_screenshot: bool = False,
) -> ToolResult:
    """Layer creation and management.

    Operations:
      list            — List all layers with properties.
      create          — data: {name, color?, linetype?}
      set_current     — data: {name}
      set_properties  — data: {name, color?, linetype?, lineweight?}
      freeze          — data: {name}
      thaw            — data: {name}
      lock            — data: {name}
      unlock          — data: {name}
    """
    data = data or {}
    backend = await get_backend()

    if operation == "list":
        result = await backend.layer_list()
    elif operation == "create":
        result = await backend.layer_create(data["name"], data.get("color", "white"), data.get("linetype", "CONTINUOUS"))
    elif operation == "set_current":
        result = await backend.layer_set_current(data["name"])
    elif operation == "set_properties":
        result = await backend.layer_set_properties(data["name"], data.get("color"), data.get("linetype"), data.get("lineweight"))
    elif operation == "freeze":
        result = await backend.layer_freeze(data["name"])
    elif operation == "thaw":
        result = await backend.layer_thaw(data["name"])
    elif operation == "lock":
        result = await backend.layer_lock(data["name"])
    elif operation == "unlock":
        result = await backend.layer_unlock(data["name"])
    else:
        return _json({"error": f"Unknown layer operation: {operation}"})

    return await add_screenshot_if_available(result, include_screenshot)


# ==========================================================================
# 4. block — Block operations
# ==========================================================================


@mcp.tool(annotations={"title": "AutoCAD Block Operations", "readOnlyHint": False}, structured_output=False)
@_safe("block")
async def block(
    operation: str,
    data: dict | None = None,
    include_screenshot: bool = False,
) -> ToolResult:
    """Block definition, insertion, and attribute management.

    Operations:
      list                 — List all block definitions.
      insert               — data: {name, x, y, scale?, rotation?, block_id?}
      insert_with_attributes — data: {name, x, y, scale?, rotation?, attributes: {tag: value}}
      get_attributes       — data: {entity_id}
      update_attribute     — data: {entity_id, tag, value}
      define               — data: {name, entities: [{type, ...}]}
    """
    data = data or {}
    backend = await get_backend()

    if operation == "list":
        result = await backend.block_list()
    elif operation == "insert":
        result = await backend.block_insert(
            data["name"], data["x"], data["y"],
            data.get("scale", 1.0), data.get("rotation", 0.0), data.get("block_id"),
        )
    elif operation == "insert_with_attributes":
        result = await backend.block_insert_with_attributes(
            data["name"], data["x"], data["y"],
            data.get("scale", 1.0), data.get("rotation", 0.0), data.get("attributes"),
        )
    elif operation == "get_attributes":
        result = await backend.block_get_attributes(data["entity_id"])
    elif operation == "update_attribute":
        result = await backend.block_update_attribute(data["entity_id"], data["tag"], data["value"])
    elif operation == "define":
        result = await backend.block_define(data["name"], data.get("entities", []))
    else:
        return _json({"error": f"Unknown block operation: {operation}"})

    return await add_screenshot_if_available(result, include_screenshot)


# ==========================================================================
# 5. annotation — Text, dimensions, leaders
# ==========================================================================


@mcp.tool(annotations={"title": "AutoCAD Annotation Operations", "readOnlyHint": False}, structured_output=False)
@_safe("annotation")
async def annotation(
    operation: str,
    data: dict | None = None,
    include_screenshot: bool = False,
) -> ToolResult:
    """Annotation: text, dimensions, and leaders.

    Operations:
      create_text             — data: {x, y, text, height?, rotation?, layer?}
      create_dimension_linear — data: {x1, y1, x2, y2, dim_x, dim_y}
      create_dimension_aligned — data: {x1, y1, x2, y2, offset}
      create_dimension_angular — data: {cx, cy, x1, y1, x2, y2}
      create_dimension_radius — data: {cx, cy, radius, angle}
      create_leader           — data: {points: [[x,y],...], text}
    """
    data = data or {}
    backend = await get_backend()

    if operation == "create_text":
        result = await backend.create_text(
            data["x"], data["y"], data["text"],
            data.get("height", 2.5), data.get("rotation", 0.0), data.get("layer"),
        )
    elif operation == "create_dimension_linear":
        result = await backend.create_dimension_linear(
            data["x1"], data["y1"], data["x2"], data["y2"], data["dim_x"], data["dim_y"],
        )
    elif operation == "create_dimension_aligned":
        result = await backend.create_dimension_aligned(
            data["x1"], data["y1"], data["x2"], data["y2"], data["offset"],
        )
    elif operation == "create_dimension_angular":
        result = await backend.create_dimension_angular(
            data["cx"], data["cy"], data["x1"], data["y1"], data["x2"], data["y2"],
        )
    elif operation == "create_dimension_radius":
        result = await backend.create_dimension_radius(
            data["cx"], data["cy"], data["radius"], data["angle"],
        )
    elif operation == "create_leader":
        result = await backend.create_leader(data["points"], data["text"])
    else:
        return _json({"error": f"Unknown annotation operation: {operation}"})

    return await add_screenshot_if_available(result, include_screenshot)


# ==========================================================================
# 6. pid — P&ID operations (CTO library)
# ==========================================================================


@mcp.tool(annotations={"title": "P&ID Operations (CTO Library)", "readOnlyHint": False}, structured_output=False)
@_safe("pid")
async def pid(
    operation: str,
    data: dict | None = None,
    include_screenshot: bool = False,
) -> ToolResult:
    """P&ID drawing with CTO symbol library.

    Operations:
      setup_layers     — Create standard P&ID layers.
      insert_symbol    — data: {category, symbol, x, y, scale?, rotation?}
      list_symbols     — data: {category}
      draw_process_line — data: {x1, y1, x2, y2}
      connect_equipment — data: {x1, y1, x2, y2}
      add_flow_arrow   — data: {x, y, rotation?}
      add_equipment_tag — data: {x, y, tag, description?}
      add_line_number  — data: {x, y, line_num, spec}
      insert_valve     — data: {x, y, valve_type, rotation?, attributes?}
      insert_instrument — data: {x, y, instrument_type, rotation?, tag_id?, range_value?}
      insert_pump      — data: {x, y, pump_type, rotation?, attributes?}
      insert_tank      — data: {x, y, tank_type, scale?, attributes?}
    """
    data = data or {}
    backend = await get_backend()

    if operation == "setup_layers":
        result = await backend.pid_setup_layers()
    elif operation == "insert_symbol":
        result = await backend.pid_insert_symbol(
            data["category"], data["symbol"], data["x"], data["y"],
            data.get("scale", 1.0), data.get("rotation", 0.0),
        )
    elif operation == "list_symbols":
        result = await backend.pid_list_symbols(data["category"])
    elif operation == "draw_process_line":
        result = await backend.pid_draw_process_line(data["x1"], data["y1"], data["x2"], data["y2"])
    elif operation == "connect_equipment":
        result = await backend.pid_connect_equipment(data["x1"], data["y1"], data["x2"], data["y2"])
    elif operation == "add_flow_arrow":
        result = await backend.pid_add_flow_arrow(data["x"], data["y"], data.get("rotation", 0.0))
    elif operation == "add_equipment_tag":
        result = await backend.pid_add_equipment_tag(data["x"], data["y"], data["tag"], data.get("description", ""))
    elif operation == "add_line_number":
        result = await backend.pid_add_line_number(data["x"], data["y"], data["line_num"], data["spec"])
    elif operation == "insert_valve":
        result = await backend.pid_insert_valve(
            data["x"], data["y"], data["valve_type"],
            data.get("rotation", 0.0), data.get("attributes"),
        )
    elif operation == "insert_instrument":
        result = await backend.pid_insert_instrument(
            data["x"], data["y"], data["instrument_type"],
            data.get("rotation", 0.0), data.get("tag_id", ""), data.get("range_value", ""),
        )
    elif operation == "insert_pump":
        result = await backend.pid_insert_pump(
            data["x"], data["y"], data["pump_type"],
            data.get("rotation", 0.0), data.get("attributes"),
        )
    elif operation == "insert_tank":
        result = await backend.pid_insert_tank(
            data["x"], data["y"], data["tank_type"],
            data.get("scale", 1.0), data.get("attributes"),
        )
    else:
        return _json({"error": f"Unknown pid operation: {operation}"})

    return await add_screenshot_if_available(result, include_screenshot)


# ==========================================================================
# 6b. architecture — Walls, doors, windows, grids, columns, rooms
# ==========================================================================


@mcp.tool(annotations={"title": "Architectural Drawing (Kien truc)", "readOnlyHint": False}, structured_output=False)
@_safe("architecture")
async def architecture(
    operation: str,
    data: dict | None = None,
    include_screenshot: bool = False,
) -> ToolResult:
    """Architectural plan drawing (ve mat bang kien truc). Units: mm, angles: degrees.

    Operations:
      setup        — Create standard layers A-TUONG, A-COT, A-CUA, A-TRUC, A-KICHTHUOC, A-CHU,
                     A-THIETBI, A-HATCH-TUONG and set DIMSCALE. data: {dim_scale?: 100}
      wall         — Wall from a centreline path, doors/windows cut in.
                     data: {points: [[x,y],...], thickness?: 200, closed?: false,
                            justify?: center|left|right, hatch?: "SOLID"|"ANSI31"|null,
                            openings?: [{segment: 0-based index, offset: mm from segment start,
                                         width, type: door|window|opening, swing?: left|right,
                                         hinge?: start|end, double?: bool, label?: "D1"}]}
      room         — Rectangular room on wall centrelines. data: {x, y, width, depth,
                     wall_thickness?: 200, name?, hatch?, openings?: [{side: bottom|right|top|left,
                     offset: mm from left/bottom end, width, type, swing?: in|out, hinge?: start|end,
                     double?, label?}]}
      grid         — Grid axes 1,2,3 (vertical) and A,B,C (horizontal) with bubbles and dimensions.
                     data: {x_spacings: [3600, 4200], y_spacings: [4500, 3000], origin?: [0,0],
                            extension?: 2000, bubble_radius?: 400, dimensions?: true, both_ends?: false,
                            x_labels?, y_labels?}
      columns      — Rectangular columns. data: {positions?: [[x,y],...] | x_spacings+y_spacings+origin
                     (all grid intersections), size_x?: 220, size_y?, fill?: "SOLID"|null}
      room_label   — Room name + area. data: {points: [[x,y],...], name, text_height?: 300, unit?: mm}
      dimension_chain — Continuous dims. data: {points: [[x,y],...], direction: x|y, at: y (or x) of dim line}
      area         — Area/centroid of a polygon. data: {points, unit?: mm} (no drawing)

    Tip: call setup once per drawing first. Walls do not auto-trim T-junctions between
    separate wall calls; draw an outer wall as one closed path, then partitions.
    """
    from autocad_mcp import architecture as arch

    data = data or {}

    if operation == "area":
        area = arch.polygon_area(data["points"])
        unit = data.get("unit", "mm")
        factor = 1e6 if unit == "mm" else 1e4 if unit == "cm" else 1.0
        return _json({"ok": True, "payload": {"area_m2": round(area / factor, 4),
                                               "centroid": list(arch.polygon_centroid(data["points"]))}})

    backend = await get_backend()
    from autocad_mcp.backends.base import CommandResult

    if operation == "setup":
        layers = await arch.setup_layers(backend)
        dim = await backend.set_dimension_scale(float(data.get("dim_scale", 100)))
        result = CommandResult(ok=all(r["ok"] for r in layers), payload={
            "layers": layers, "dim_scale": dim.ok and float(data.get("dim_scale", 100)),
            **({"dim_scale_error": dim.error} if not dim.ok else {}),
        })
        return await add_screenshot_if_available(result, include_screenshot)

    if operation == "wall":
        prims = arch.wall_primitives(
            data["points"], data.get("thickness", 200), data.get("closed", False),
            data.get("justify", "center"), data.get("openings"),
            layer=data.get("layer", arch.LAYER_WALL), hatch=data.get("hatch"),
        )
    elif operation == "room":
        prims = arch.room_primitives(
            data["x"], data["y"], data["width"], data["depth"], data.get("wall_thickness", 200),
            data.get("openings"), data.get("name"), data.get("hatch"),
            data.get("text_height", 300), data.get("unit", "mm"),
        )
    elif operation == "grid":
        prims = arch.grid_primitives(
            data["x_spacings"], data["y_spacings"], tuple(data.get("origin", (0, 0))),
            data.get("extension", 2000), data.get("bubble_radius", 400), data.get("text_height"),
            data.get("x_labels"), data.get("y_labels"), data.get("dimensions", True),
            data.get("both_ends", False),
        )
    elif operation == "columns":
        positions = data.get("positions")
        if not positions:
            ox, oy = data.get("origin", (0, 0))
            xs = arch.grid_positions(data.get("x_spacings", []), ox)
            ys = arch.grid_positions(data.get("y_spacings", []), oy)
            positions = [[x, y] for y in ys for x in xs]
        prims = arch.column_primitives(positions, data.get("size_x", 220), data.get("size_y"),
                                       data.get("fill", "SOLID"))
    elif operation == "room_label":
        prims = arch.room_label_primitives(data["points"], data["name"], data.get("text_height", 300),
                                           data.get("unit", "mm"), data.get("show_area", True),
                                           position=data.get("position"))
    elif operation == "dimension_chain":
        prims = arch.dimension_chain(data["points"], data.get("direction", "x"), data["at"])
    else:
        return _json({"error": f"Unknown architecture operation: {operation}"})

    result = await arch.draw(backend, prims)
    return await add_screenshot_if_available(result, include_screenshot)


# ==========================================================================
# 6c. trien_khai — Construction drawings + drawing QA/QC (Tu ve CAD trien khai)
# ==========================================================================


@mcp.tool(annotations={"title": "Construction Drawings and QA/QC (Tu ve CAD trien khai)", "readOnlyHint": False},
          structured_output=False)
@_safe("trien_khai")
async def trien_khai(
    operation: str,
    data: dict | None = None,
    include_screenshot: bool = False,
) -> ToolResult:
    """Construction drawings from sketch data, counter plan/elevation, and drawing QA/QC.
    Units: mm. Layers follow NCS v5 (A-WALL, A-FLOR-CSWK, A-ANNO-DIMS, A-ANNO-NOTE,
    A-ANNO-NPLT non-plotting, ...). Drawing works on COM, AutoCAD LT and DXF alike.

    Operations:
      setup            — Create NCS layers (with EN/VI descriptions). Call once per drawing.
      check_dimensions — data: {overall_mm, segments_mm: [...], tolerance_mm?: 2}. No drawing.
      sketch_plan      — Rectangle from sketch numbers, checked first; discrepancies are written
                         on A-ANNO-NPLT. data: {width_mm, depth_mm, wall_thickness_mm?: 110,
                         segments_x_mm?, segments_y_mm?, notes?: [..], origin?: [0,0],
                         element?: wall|counter, tolerance_mm?: 2, text_height?: 120,
                         dimensions?: true, output_dxf?: path}
      counters         — Counter modules in plan + front elevation. data: {modules: [{code, name_en,
                         name_vi?, x_mm, y_mm, w_mm, d_mm, h_mm, customer_side?: front|back|left|right,
                         recess_type?: overhang|toe_kick|none, recess_depth_mm?, recess_height_mm?}],
                         elevation_offset_mm?: 4000, text_height?: 100, output_dxf?: path}
      qc_rules         — The QA/QC checklist (EN/VI). data: {check?: auto|review}. Apply the
                         "review" rules while reading the drawing PDFs.
      qc_check         — Check numeric rules. data: {seats_total, toilet_rooms, toilets_separate?,
                         extra_fixtures?, aisles?: [{name, clear_width_mm}], counters?: [{code,
                         recess_type, recess_depth_mm}], parking?: {motorbike, car}}
      issue_log        — Export findings. data: {findings: [...], out_json, out_table?: .xlsx|.csv}
                         Each finding: issue_id, category (2D-3D|2D-MEP|FUNCTION|OUTDOOR|SPEC),
                         severity (High|Medium|Low), sheet_ref, page (1-based PDF page), location,
                         description_en, description_vi, recommendation_en, recommendation_vi, box?
      markup_pdf       — Add findings to a PDF as real comments. data: {input_pdf, output_pdf,
                         findings}; box = [x0,y0,x1,y1] in PDF points (top-left origin).
    """
    from autocad_mcp import tu_ve_cad_trien_khai as tk

    data = data or {}

    if operation == "check_dimensions":
        return _json({"ok": True, "payload": tk.validate_chain(
            data["overall_mm"], data["segments_mm"], data.get("tolerance_mm", 2.0))})
    if operation == "qc_rules":
        return _json({"ok": True, "payload": {"rules": tk.qc_rules(data.get("check")),
                                               "categories": tk.CATEGORIES}})
    if operation == "qc_check":
        issues = tk.qc_check_layout(data)
        return _json({"ok": True, "payload": {"issues": issues, "count": len(issues)}})
    if operation == "issue_log":
        return _json({"ok": True, "payload": tk.export_issue_log(
            data["findings"], data["out_json"], data.get("out_table"))})
    if operation == "markup_pdf":
        return _json({"ok": True, "payload": tk.markup_pdf(
            data["input_pdf"], data["output_pdf"], data["findings"])})

    backend = await get_backend()
    from autocad_mcp.backends.base import CommandResult

    if operation == "setup":
        layers = await tk.setup(backend)
        result = CommandResult(ok=all(r["ok"] for r in layers), payload={"layers": layers})
        return await add_screenshot_if_available(result, include_screenshot)

    if operation == "sketch_plan":
        prims, report = tk.sketch_plan(
            data["width_mm"], data["depth_mm"], data.get("wall_thickness_mm", 110.0),
            data.get("segments_x_mm"), data.get("segments_y_mm"), data.get("notes"),
            tuple(data.get("origin", (0.0, 0.0))), data.get("element", "wall"),
            data.get("tolerance_mm", 2.0), data.get("text_height", 120.0), data.get("dimensions", True),
        )
    elif operation == "counters":
        prims, report = tk.counter_modules(
            data["modules"], data.get("elevation_offset_mm", 4000.0), data.get("text_height", 100.0),
            data.get("top_thickness_mm", 40.0), data.get("dimensions", True),
        )
    else:
        return _json({"error": f"Unknown trien_khai operation: {operation}"})

    await tk.setup(backend)
    result = await tk.draw(backend, prims, data.get("output_dxf"))
    result.payload["report"] = report
    return await add_screenshot_if_available(result, include_screenshot)


# ==========================================================================
# 6d. ho_so — Prepare a construction document set (Chuan bi ho so trien khai)
# ==========================================================================


class _ComConv:
    def __init__(self, backend):
        self.pt = backend._pt
        self.doubles = backend._doubles


async def _com_doc():
    backend = await get_backend()
    if backend.name != "com":
        raise RuntimeError("Buoc nay can AutoCAD ban day du (COM). / This step needs full AutoCAD (COM backend).")
    return backend, backend._doc, _ComConv(backend)


@mcp.tool(annotations={"title": "Prepare Construction Document Set (Chuan bi ho so trien khai)",
                       "readOnlyHint": False}, structured_output=False)
@_safe("ho_so")
async def ho_so(operation: str, data: dict | None = None) -> ToolResult:
    """Prepare a construction document (CD) set before drawing, in the order a CAD admin works.
    Units: mm. Run ``workflow`` for the steps. Steps marked [COM] need full AutoCAD.

    Planning (no AutoCAD needed):
      workflow       - The 10 steps in order.
      brief          - Missing information + questions + inferences. data: {brief: {...}, features?: [..]}
                       features: stair, counter, toilet, pendant, logo, artwork, furniture, planter, new_walls
      stair          - data: {total_rise_mm}
      layer_map      - data: {layers: [names]} -> mapping to NCS standard + layers to review
      sheet_plan     - Sheet register numbered per discipline (HT, KT, TR, VS, QB, KT1, NT, QC, CX...).
                       data: {scope: {...} | sheets: [...], save?: path.json}
      arrange        - Viewport layout + scale. data: {views: [{name, kind, extents}], sheet?: A3}
      spec_read      - data: {path, sheet?} -> rows + spec-style notes (no color, no model)
      light_dims     - Dims light to light (rows/columns). data: {points: [[x,y],..], draw?: false}
      pendants       - H= tags. data: {lights: [{x, y, over?, surface_mm?, H_mm?}], ceiling_mm?, draw?: false}
      item_codes     - Furniture codes by identical definition. data: {items?: [...], prefixes?, from_blocks?:
                       layer, draw?: false}
      detail_types   - Required views / notes / proposals per detail type (counter, toilet, furniture,
                       logo, artwork, planter).
    AutoCAD [COM]:
      survey         - Layouts, layers, xrefs, bound-xref layers, blocks, features found.
      cleanup        - data: {apply?: false, mapping?: {...}, purge?: true}. apply=false only reports.
      setup          - Standard layers + annotative text/dim styles + scale list.
      export_xref    - data: {path} WBLOCK model space to the base xref.
      layouts        - data: {register: path.json, extents: {sheet_key: {view_name: [x0,y0,x1,y1]}},
                       titleblock?: path, info?: {...}, only?: [keys]}
      sheet_set      - data: {register, dst, dwg}
      sheet_list     - data: {register, x?, y?} drawing index table in the current layout
      callout        - data: {register, rect: [x0,y0,x1,y1], label, key}
      refresh_refs   - data: {register}
      spec_table     - data: {path, sheet?, x?, y?, register?} spec table in model space (handle saved)
      spec_sync      - data: {register} re-read Excel and update the table
    """
    from autocad_mcp import ho_so_trien_khai as hs

    data = data or {}

    def ok(payload):
        return _json({"ok": True, "payload": payload})

    if operation == "workflow":
        return ok({"steps": hs.WORKFLOW})
    if operation == "brief":
        return ok(hs.check_brief(data.get("brief", {}), data.get("features")))
    if operation == "stair":
        return ok(hs.infer_stair(float(data["total_rise_mm"])))
    if operation == "layer_map":
        return ok(hs.classify_layers(data["layers"]))
    if operation == "sheet_plan":
        sheets = data.get("sheets") or hs.default_sheet_plan(data.get("scope", {}))
        reg = hs.build_register(sheets, covers=data.get("covers", True))
        if data.get("save"):
            hs.save_register(reg, data["save"])
        return ok(reg)
    if operation == "arrange":
        return ok(hs.arrange_views(data["views"], data.get("sheet", "A3"), data.get("allowed")))
    if operation == "spec_read":
        spec = hs.read_spec(data["path"], data.get("sheet"))
        spec["notes"] = {r.get("code") or str(i): hs.spec_note(r, data.get("template", hs.NOTE_TEMPLATE))
                         for i, r in enumerate(spec["rows"])}
        return ok(spec)
    if operation == "detail_types":
        return ok(hs.DETAIL_TYPES)
    if operation == "pendants":
        prims, report = hs.pendant_tags(data["lights"], data.get("ceiling_mm"), data.get("rules"),
                                        data.get("text_height", 100.0))
        out = {"tags": prims, "report": report}
        if data.get("draw"):
            from autocad_mcp import ho_so_com as hc
            _, doc, conv = await _com_doc()
            out["handles"] = hc.draw_texts(doc, prims, conv)
        return ok(out)
    if operation == "light_dims":
        prims = hs.light_dims(data["points"], data.get("tolerance_mm", 50.0), data.get("offset_mm", 400.0))
        if not data.get("draw"):
            return ok({"dims": prims, "count": len(prims)})
        from autocad_mcp import tu_ve_cad_trien_khai as tk
        backend = await get_backend()
        result = await tk.draw(backend, prims)
        return _json({"ok": result.ok, "payload": {**result.payload, "count": len(prims)}})
    if operation == "item_codes":
        items = data.get("items")
        doc = conv = None
        if items is None:
            from autocad_mcp import ho_so_com as hc
            _, doc, conv = await _com_doc()
            items = hc.block_instances(doc, data.get("from_blocks") or None)
        codes = hs.assign_item_codes(items, data.get("prefixes"))
        if data.get("draw"):
            from autocad_mcp import ho_so_com as hc
            if doc is None:
                _, doc, conv = await _com_doc()
            codes["handles"] = hc.draw_texts(doc, hs.item_tag_prims(codes, data.get("text_height", 120.0)), conv)
        return ok(codes)

    from autocad_mcp import ho_so_com as hc

    backend, doc, conv = await _com_doc()
    reg_path = data.get("register")
    reg = hs.load_register(reg_path) if reg_path else None

    if operation == "survey":
        return ok(hc.survey(doc, data.get("max_entities", 50000)))
    if operation == "cleanup":
        info = hc.survey(doc)
        plan = hs.classify_layers([lay["name"] for lay in info["layers"]])
        mapping = data.get("mapping") or plan["mapping"]
        if not data.get("apply"):
            return ok({"dry_run": True, "mapping": mapping, "review": plan["review"],
                       "note": "Goi lai voi apply=true sau khi nguoi dung duyet bang gop layer."})
        out = {"merge": hc.merge_layers(doc, mapping)}
        if data.get("purge", True):
            out["purge"] = hc.purge_audit(doc)
        return ok(out)
    if operation == "setup":
        return ok({"layers": hc.ensure_layers(doc), "styles": hc.setup_styles(doc)})
    if operation == "export_xref":
        return ok(hc.export_base_xref(doc, data["path"]))
    if operation == "layouts":
        results = []
        only = set(data.get("only") or [])
        for sh in reg["sheets"]:
            if only and sh["key"] not in only:
                continue
            ext = (data.get("extents") or {}).get(sh["key"], {})
            views = [{**v, "extents": ext[v["name"]]} for v in sh.get("views", []) if v["name"] in ext]
            arr = hs.arrange_views(views, data.get("sheet", "A3")) if views else {"viewports": [], "sheet": data.get("sheet", "A3")}
            r = hc.create_layout(doc, sh, arr, data.get("titleblock"), conv, info=data.get("info"))
            r["missing_extents"] = [v["name"] for v in sh.get("views", []) if v["name"] not in ext]
            if arr.get("error"):
                r["errors"].append({"arrange": arr["error"]})
            results.append(r)
        return ok({"layouts": results})
    if operation == "sheet_set":
        return ok(hc.create_sheet_set(data["dst"], reg, data["dwg"], data.get("name", "HSKT")))
    if operation == "sheet_list":
        space = doc.ActiveLayout.Block
        return ok(hc.sheet_list_table(space, reg, conv, data.get("x", 30.0), data.get("y", 280.0)))
    if operation == "callout":
        r = hc.callout(doc, data["rect"], data["label"], data["key"], reg, conv, data.get("text_height", 250.0))
        hs.save_register(reg, reg_path)
        return ok(r)
    if operation == "refresh_refs":
        return ok(hc.refresh_references(doc, reg))
    if operation == "spec_table":
        spec = hs.read_spec(data["path"], data.get("sheet"))
        rows = hs.spec_table_rows(spec["rows"])
        r = hc.table_from_rows(doc.ModelSpace, rows, conv, data.get("x", 0.0), data.get("y", 0.0),
                               title=data.get("title", "BANG VAT LIEU HOAN THIEN"))
        if reg is not None:
            reg["spec_link"] = {"path": data["path"], "sheet": data.get("sheet"), "table": r["handle"]}
            hs.save_register(reg, reg_path)
        return ok({**r, "warnings": spec.get("warnings", [])})
    if operation == "spec_sync":
        link = reg["spec_link"]
        spec = hs.read_spec(link["path"], link.get("sheet"))
        return ok(hc.update_table(doc, link["table"], hs.spec_table_rows(spec["rows"])))
    return _json({"error": f"Unknown ho_so operation: {operation}"})


# ==========================================================================
# 7. view — Viewport and screenshot
# ==========================================================================


@mcp.tool(annotations={"title": "AutoCAD View Operations", "readOnlyHint": True}, structured_output=False)
@_safe("view")
async def view(
    operation: str,
    x1: float | None = None,
    y1: float | None = None,
    x2: float | None = None,
    y2: float | None = None,
    data: dict | None = None,
) -> ToolResult:
    """Viewport control and screenshot capture.

    Operations:
      zoom_extents   — Zoom to show all entities.
      zoom_window    — Zoom to window: x1, y1, x2, y2 (top-level or inside data)
      get_screenshot — Capture PNG; data: {screenshot_path?: absolute new .png}.
    """
    backend = await get_backend()

    if operation == "zoom_extents":
        result = await backend.zoom_extents()
        return _json(result.to_dict())
    elif operation == "zoom_window":
        # Other tools take their arguments in `data`; accept that shape here too
        d = data or {}
        x1, y1, x2, y2 = (v if v is not None else d.get(k) for k, v in
                          (("x1", x1), ("y1", y1), ("x2", x2), ("y2", y2)))
        if None in (x1, y1, x2, y2):
            return _json({"ok": False, "error": "zoom_window needs x1, y1, x2, y2"})
        result = await backend.zoom_window(x1, y1, x2, y2)
        return _json(result.to_dict())
    elif operation == "get_screenshot":
        from autocad_mcp.evidence import screenshot_target, save_screenshot
        screenshot_path = (data or {}).get("screenshot_path")
        if screenshot_path:
            screenshot_target(screenshot_path)
        result = await backend.get_screenshot()
        if result.ok and result.payload:
            from mcp.types import ImageContent, TextContent

            evidence = save_screenshot(result.payload, screenshot_path) if screenshot_path else "attached"
            return [
                TextContent(type="text", text=_json({"ok": True, "screenshot": evidence})),
                ImageContent(type="image", data=result.payload, mimeType="image/png"),
            ]
        return _json(result.to_dict())
    else:
        return _json({"error": f"Unknown view operation: {operation}"})


# ==========================================================================
# 8. system — Server management
# ==========================================================================


@mcp.tool(annotations={"title": "AutoCAD MCP System", "readOnlyHint": True}, structured_output=False)
@_safe("system")
async def system(
    operation: str,
    data: dict | None = None,
    include_screenshot: bool = False,
) -> ToolResult:
    """Server status and management.

    Operations:
      status        — Backend info, capabilities, health check.
      health        — Quick health check (ping backend).
      get_backend   — Return current backend name and capabilities.
      runtime       — Return process/runtime details for spawn diagnostics.
      init          — Re-initialize the backend.
      revision      — Journaled native batch/read/export_page/frames/plot/save/checkpoint. data: {action, drawing, ...}
      desktop       — Read Windows state/pending receipt without IPC init; data: {screenshot_path?}.
      worker        — File queue lifecycle. data: {action: observe|prepare|stop|renew, drawing?, session?}. Renew saves and renews the same document; others bypass IPC init.
      job           — Isolated AutoCAD LT job. launch: {action, drawing, ipc_dir, executable}; observe/attach/close: {action, path: absolute job.json}. No keyboard input; close saves first.
      acknowledge   — Acknowledge reconciled completion or proven v2 cancellation. data: {request_id}
      execute_lisp  — Execute arbitrary AutoLISP code (File IPC only). data: {code}

    revision/execute_lisp accept data.screenshot_path (new absolute PNG); saved evidence
    includes bytes/hash. include_screenshot also attaches the image. No mutation retry.
    """
    data = data or {}

    if operation == "job":
        from autocad_mcp.native_job import manage
        return _json(await manage(data))
    elif operation == "status" or operation == "get_backend":
        backend = await get_backend()
        result = await backend.status()
        return await add_screenshot_if_available(result, include_screenshot)
    elif operation == "health":
        try:
            backend = await get_backend()
            result = await backend.status()
            return _json({"ok": result.ok, "backend": backend.name})
        except Exception as e:
            return _json({"ok": False, "error": str(e)})
    elif operation == "runtime":
        import os
        import sys
        from autocad_mcp.build import LOADED, manifest, qualification

        return _json(
            {
                "ok": True,
                "platform": sys.platform,
                "python": sys.executable,
                "cwd": os.getcwd(),
                "pid": os.getpid(),
                "module": __file__,
                "native_transport_build": "queue-worker-v1",
                "loaded_build": LOADED['sha256'],
                "disk_build": manifest()['sha256'],
                "native_qualification": qualification(),
                "backend_env": os.environ.get("AUTOCAD_MCP_BACKEND", "auto"),
                "wsl_interop": bool(os.environ.get("WSL_INTEROP")),
            }
        )
    elif operation == "init":
        # Force re-initialization
        from autocad_mcp import client
        client._backend = None
        backend = await get_backend()
        result = await backend.status()
        return _json(result.to_dict())
    elif operation == "revision":
        from autocad_mcp.revision import execute
        from autocad_mcp.evidence import screenshot_target
        data = dict(data)
        screenshot_path = data.pop("screenshot_path", None)
        if screenshot_path:
            screenshot_target(screenshot_path)
        backend = await get_backend()
        result = await execute(backend, data.pop("action"), data)
        return await add_screenshot_if_available(result, include_screenshot, screenshot_path)
    elif operation == "worker":
        from autocad_mcp.worker_control import control
        from autocad_mcp.config import detect_backend, IPC_DIR, LISP_DIR
        if detect_backend() != 'file_ipc':
            return _json({'ok':False,'error':'NATIVE_BACKEND_REQUIRED'})
        if data.get('action') == 'renew':
            backend = await get_backend()
            result = await backend.worker_transition('save')
            return _json(result.to_dict())
        return _json({'ok':True,'payload':control(IPC_DIR, data.get('action','observe'), data, LISP_DIR)})
    elif operation == "desktop":
        from autocad_mcp.desktop import diagnostics
        from autocad_mcp.config import detect_backend, IPC_DIR
        if detect_backend() != "file_ipc":
            return _json({"ok": False, "error": "NATIVE_BACKEND_REQUIRED"})
        return _json(diagnostics(IPC_DIR, data.get("screenshot_path")))
    elif operation == "acknowledge":
        from autocad_mcp.desktop import acknowledge
        from autocad_mcp.config import detect_backend, IPC_DIR
        if detect_backend() != "file_ipc":
            return _json({"ok": False, "error": "NATIVE_BACKEND_REQUIRED"})
        return _json(acknowledge(IPC_DIR, data["request_id"]))
    elif operation == "execute_lisp":
        from autocad_mcp.evidence import screenshot_target
        screenshot_path = data.get("screenshot_path")
        if screenshot_path:
            screenshot_target(screenshot_path)
        backend = await get_backend()
        if not data.get("code"):
            return _json({"error": "data.code is required"})
        result = await backend.execute_lisp(data["code"])
        return await add_screenshot_if_available(result, include_screenshot, screenshot_path)
    else:
        return _json({"error": f"Unknown system operation: {operation}"})


# ==========================================================================
# ke_hoach — check a whole drawing plan before drawing, then draw it in one go
# ==========================================================================


@mcp.tool(annotations={"title": "Drawing Plan: check, then draw (Ke hoach ve)", "readOnlyHint": False},
          structured_output=False)
@_safe("ke_hoach")
async def ke_hoach(operation: str, data: dict | None = None, include_screenshot: bool = False) -> ToolResult:
    """Kiem tra ca ke hoach ve TRUOC khi ve, roi ve mot lan dung thu tu; loi giua chung thi xoa lai.

    Operations:
      mau       — Plan template + field help. Read-only.
      kiem_tra  — data: {plan}. Read-only: checks units (mm), numbers, block names exist in the
                  drawing (suggests close names), scale 1, no labels, layer not 0, clashes
                  between modules and required gaps (e.g. aisle >= 900). Draws nothing.
      chay      — data: {plan, rollback?: true}. Runs kiem_tra; draws only if it has no error,
                  steps in the given order. If a step fails, erases what this run drew.
                  Returns handles + doi_chieu_spec: verify the result with it before saying done.
    """
    from autocad_mcp import ke_hoach as kh

    data = data or {}
    if operation == "mau":
        return _json({"plan": kh.TEMPLATE, "help": kh.help_text()})
    if operation not in ("kiem_tra", "chay"):
        return _json({"error": f"Unknown ke_hoach operation: {operation}"})
    plan = data.get("plan", data if "steps" in data else None)
    if plan is None:
        return _json({"error": "data.plan is required (see operation=mau)"})
    backend = await get_backend()
    if operation == "kiem_tra":
        return _json(await kh.check_with_backend(backend, plan))
    out = await kh.run_plan(backend, plan, rollback=bool(data.get("rollback", True)))
    if include_screenshot and out.get("da_ve"):
        from autocad_mcp.backends.base import CommandResult

        return await add_screenshot_if_available(CommandResult(ok=True, payload=out), True)
    return _json(out)


# ==========================================================================
# quay — thu vien module + lap quay tu dong + lien ket mat bang / mat dung
# ==========================================================================


def _quay_cau_hinh(data: dict) -> dict:
    import os

    from autocad_mcp import thu_vien_quay as tv

    src = data.get("cau_hinh") or data.get("cau_hinh_path") or os.environ.get("AUTOCAD_MCP_QUAY_CAU_HINH")
    if not src:
        raise ValueError("can data.cau_hinh (object hoac duong dan .json) hoac bien moi truong "
                         "AUTOCAD_MCP_QUAY_CAU_HINH; tao bang operation cau_hinh_tu_app2d")
    return tv.doc_cau_hinh(src)


@mcp.tool(annotations={"title": "Counter layout: module library, auto layout, plan-elevation link (Quay)",
                       "readOnlyHint": False},
          structured_output=False)
@_safe("quay")
async def quay(operation: str, data: dict | None = None, include_screenshot: bool = False) -> ToolResult:
    """Thu vien module quay, lap quay tu dong va lien ket block mat bang <-> mat dung.

    So lieu (kich thuoc, luong, thu tu xep) nam trong file cau hinh JSON cua nguoi dung,
    khong nam trong code. Truyen data.cau_hinh (object hoac duong dan) cho moi operation.

    Operations:
      mau               — Cau hinh mau (so gia) + giai thich truong. Read-only.
      cau_hinh_tu_app2d — data: {html_path, luu?}. Chep bang module/luong/mac dinh tu file HTML
                          app 2D bo tri quay thanh cau hinh (luu ra file neu co 'luu'). Read-only voi ban ve.
      thu_vien          — data: {path, cau_hinh?}. Doc file JSON thu vien module, giu nguyen thu tu,
                          bao cho lech voi cau hinh (chi bao, khong sua).
      bo_tri            — data: {cau_hinh, thong_so: {L, W, luong, bo_tri: auto|thang|goc, chon,
                          tuyen?, kich_thuoc?}}. Tinh vi tri tung module va cac kiem tra. Khong ve.
      ke_hoach          — nhu bo_tri, them ke hoach ve (mat bang + mat dung) va ket qua ke_hoach
                          kiem_tra tren ban ve hien tai. Khong ve.
      ve                — nhu ke_hoach roi ve (ke_hoach chay, xoa lai neu loi); lien_ket (mac dinh
                          true) ghi lien ket mat bang <-> mat dung cho moi module da ve.
      lien_ket          — data: {cap: [{mat_bang: handle, mat_dung: handle, key?, tuyen?}]}.
                          Lien ket cac block co san.
      doc_lien_ket      — data: {handle}. Doc lien ket cua 1 block (backend ezdxf).
      lenh_lisp         — data: {nap?: false}. Ma lenh EHBMD (chon block -> nhay sang ben kia);
                          nap=true thi nap vao AutoCAD qua execute_lisp.
      block_dong        — data: {cau_hinh, keys?, chay?: false}. Tao block dong (vd EHB_<KEY>_DB)
                          chua block mat bang + mat dung, doi bang Visibility "MAT BANG"/"MAT DUNG".
                          Khong sua block goc, khong ghi de block dong da co. chay=true thi chay
                          trong AutoCAD (file_ipc hoac com); ezdxf khong tao duoc block dong.
      kiem_block_dong   — data: {cau_hinh, keys?}. Kiem block dong da tao chua (com: co + la block dong).
    """
    from autocad_mcp import ke_hoach as kh
    from autocad_mcp import lap_quay as lq
    from autocad_mcp import lien_ket as lk
    from autocad_mcp import thu_vien_quay as tv

    data = data or {}
    if operation == "mau":
        return _json({"cau_hinh": tv.CAU_HINH_MAU, "help": tv.help_text()})
    if operation == "cau_hinh_tu_app2d":
        from pathlib import Path

        path = data.get("html_path")
        if not path:
            return _json({"error": "data.html_path is required"})
        cfg = tv.tao_cau_hinh_tu_app2d(Path(path).read_text(encoding="utf-8"), nguon=str(path))
        out = {"ok": True, "so_module": len(cfg["module"]), "luong": cfg["luong"],
               "loi": tv.kiem_cau_hinh(cfg), "cau_hinh": cfg}
        if data.get("luu"):
            import json as _j

            Path(data["luu"]).write_text(_j.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
            out["da_luu"] = str(data["luu"])
        return _json(out)
    if operation == "thu_vien":
        if not data.get("path"):
            return _json({"error": "data.path is required"})
        cfg = _quay_cau_hinh(data) if (data.get("cau_hinh") or data.get("cau_hinh_path")) else None
        return _json(tv.doc_thu_vien(data["path"], cfg))
    if operation == "lenh_lisp":
        if data.get("nap"):
            backend = await get_backend()
            r = await backend.execute_lisp(lk.LENH_LISP)
            return _json({"ok": r.ok, "loi": r.error, "lenh": "EHBMD"})
        return _json({"lisp": lk.LENH_LISP, "lenh": "EHBMD"})
    if operation in ("block_dong", "kiem_block_dong"):
        from autocad_mcp import block_dong as bd

        cfg = _quay_cau_hinh(data)
        dsq = bd.danh_sach(cfg, data.get("keys"))
        ten = [d["dong"] for d in dsq["ds"]]
        out = {"ds": dsq["ds"], "bo_qua": dsq["bo_qua"], "trang_thai": list(bd.TRANG_THAI)}
        if operation == "block_dong" and not data.get("chay"):
            out["lisp"] = bd.LENH_LISP + "\n" + bd.lisp_chay(dsq["ds"])
            out["ghi_chu"] = "Chua chay. Dat chay=true de tao trong AutoCAD, hoac dan lisp vao AutoCAD."
            return _json(out)
        backend = await get_backend()
        if operation == "block_dong":
            if backend.name == "ezdxf":
                return _json({**out, "error": "Block dong chi tao duoc trong AutoCAD (backend file_ipc hoac com)."})
            r1 = await backend.execute_lisp(bd.LENH_LISP)
            if not r1.ok:
                return _json({**out, "error": f"Khong nap duoc lenh: {r1.error}"})
            r2 = await backend.execute_lisp(bd.lisp_chay(dsq["ds"]))
            out["ok"] = r2.ok
            out["loi"] = r2.error
            out["ket_qua"] = bd.doc_ket_qua(r2.payload)
            if backend.name == "com":
                out["ghi_chu"] = "COM gui lenh khong cho ket qua: goi kiem_block_dong sau khi AutoCAD chay xong."
            return _json(out)
        if backend.name == "com":
            out["kiem"] = bd.kiem_com(backend, ten)
        elif backend.name == "ezdxf":
            out["kiem"] = bd.kiem_ezdxf(backend._doc, ten)
        else:
            await backend.execute_lisp(bd.LENH_LISP)
            r = await backend.execute_lisp(
                "(mapcar '(lambda (n) (list n (if (tblsearch \"BLOCK\" n) \"co\" \"chua\") "
                "(if (ehb:la-dong n) \"dong\" \"\"))) (list "
                + " ".join(bd._chuoi(t) for t in ten) + "))")
            out["kiem"] = [{"block": k["block"], "co": k["ket_qua"] == "co", "dong": k["chi_tiet"] == "dong"}
                           for k in bd.doc_ket_qua(r.payload)] if r.ok else []
            out["loi"] = r.error
        return _json(out)
    if operation == "doc_lien_ket":
        backend = await get_backend()
        if backend.name != "ezdxf":
            return _json({"error": "doc_lien_ket chi chay voi backend ezdxf; trong AutoCAD dung lenh EHBMD"})
        return _json({"lien_ket": lk.doc_ezdxf(backend._doc, str(data.get("handle", "")))})
    if operation == "lien_ket":
        backend = await get_backend()
        cap = []
        handles = {}
        for c in data.get("cap") or []:
            cap.append({"mat_bang": c["mat_bang"], "mat_dung": c["mat_dung"],
                        "key": c.get("key", ""), "tuyen": c.get("tuyen", "")})
            handles[c["mat_bang"]] = c["mat_bang"]
            handles[c["mat_dung"]] = c["mat_dung"]
        out = await lk.ghi(backend, cap, handles)
        out["summary_vi"] = lk.tom_tat(out)
        return _json(out)
    if operation not in ("bo_tri", "ke_hoach", "ve"):
        return _json({"error": f"Unknown quay operation: {operation}"})

    cfg = _quay_cau_hinh(data)
    kq = lq.bo_tri(cfg, data.get("thong_so") or {})
    if operation == "bo_tri":
        return _json(kq)
    kh_q = lq.ke_hoach_tu_bo_tri(cfg, kq)
    plan = kh_q["plan"]
    backend = await get_backend()
    out: dict = {"bo_tri": {k: kq[k] for k in ("ok", "kiem_tra", "trinh_tu", "goc", "loi_di",
                                               "khe_A", "min_L", "loi_di_mo_canh")},
                 "chua_ve": kh_q["chua_ve"], "ghi_chu": kh_q["ghi_chu"]}
    _, _, do_duoc = await kh._names(backend)
    lech = tv.doi_chieu_block(cfg, do_duoc)
    if lech:
        out["lech_block"] = lech
    if operation == "ke_hoach" or not kq["ok"]:
        out["ke_hoach"] = await kh.check_with_backend(backend, plan)
        out["plan"] = plan
        if operation == "ve":
            out["summary_vi"] = "Bo tri con loi, chua ve gi. Xem bo_tri.kiem_tra."
        return _json(out)
    r = await kh.run_plan(backend, plan, rollback=bool(data.get("rollback", True)))
    if r.get("doi_chieu_spec"):
        lq.sua_spec(r["doi_chieu_spec"], plan, do_duoc)
    out["ke_hoach"] = r
    if r.get("ok") and data.get("lien_ket", True):
        handles = {d["name"]: d["handle"] for d in r.get("da_ve") or []}
        du_kien = {b["name"]: b["bbox"] for b in r.get("buoc") or [] if b.get("bbox")}
        lkq = await lk.ghi(backend, kh_q["lien_ket"], handles, du_kien)
        lkq["summary_vi"] = lk.tom_tat(lkq)
        out["lien_ket"] = lkq
    out["summary_vi"] = r.get("summary_vi", "") + (
        f" Chua ve {len(kh_q['chua_ve'])} muc (dot, goc, ghe, ban pour): xem chua_ve." if kh_q["chua_ve"] else "")
    if include_screenshot and r.get("da_ve"):
        from autocad_mcp.backends.base import CommandResult

        return await add_screenshot_if_available(CommandResult(ok=True, payload=out), True)
    return _json(out)


# ==========================================================================
# Main entry point
# ==========================================================================


def main():
    """Run the MCP server on stdio transport."""
    import logging
    import sys

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=[logging.StreamHandler(sys.stderr)],
    )

    structlog.configure(
        wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
        cache_logger_on_first_use=True,
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.dev.ConsoleRenderer(),
        ],
    )

    log.info("autocad_mcp_starting", version=__version__)
    mcp.run(transport="stdio")
