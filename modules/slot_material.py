# SPDX-License-Identifier: GPL-2.0-or-later
"""Make the Material tab work on generated objects.

Geometry Nodes ignores the material slots of the object it runs on. These
helpers add a Set Material step to the object's node tree and hand it the
material from the object's own first slot. Inputs live on the modifier, so
duplicates that share a tree can still have different materials.
"""

import bpy

USE = "Use Object Material"
MAT = "Object Material"
TAG = "mf_slot_material"


def first_material(obj):
    return next((s.material for s in obj.material_slots if s.material), None)


def _idents(nt):
    return {it.name: it.identifier for it in nt.interface.items_tree
            if it.item_type == "SOCKET" and it.in_out == "INPUT" and it.name in (USE, MAT)}


def _insert(nt):
    """Put the Set Material step in front of the materials chosen in the
    panel (those win), or at the very end when there are none."""
    chosen = [n for n in nt.nodes if n.bl_idname == "GeometryNodeSetMaterial" and not n.get(TAG)
              and n.inputs["Material"].default_value is not None]

    def feeds(node):
        links = node.inputs["Geometry"].links
        return links[0].from_node if links else None

    target = chosen[0] if chosen else next((n for n in nt.nodes if n.bl_idname == "NodeGroupOutput"), None)
    while target is not None and feeds(target) in chosen:
        target = feeds(target)
    if target is None or not target.inputs["Geometry"].links:
        return False
    for name, stype in ((USE, "NodeSocketBool"), (MAT, "NodeSocketMaterial")):
        if name not in _idents(nt):
            nt.interface.new_socket(name=name, in_out="INPUT", socket_type=stype)
    source = target.inputs["Geometry"].links[0].from_socket
    g_in = nt.nodes.new("NodeGroupInput")
    g_in.location = (target.location.x - 400, target.location.y - 250)
    node = nt.nodes.new("GeometryNodeSetMaterial")
    node[TAG] = True
    node.location = (target.location.x - 180, target.location.y - 150)
    nt.links.new(source, node.inputs["Geometry"])
    nt.links.new(g_in.outputs[USE], node.inputs["Selection"])
    nt.links.new(g_in.outputs[MAT], node.inputs["Material"])
    nt.links.new(node.outputs["Geometry"], target.inputs["Geometry"])
    return True


def _set(mod, ident, value):
    props = getattr(mod, "properties", None)
    inputs = getattr(props, "inputs", None) if props is not None else None
    if inputs is not None and hasattr(inputs, ident):  # Blender 5.x
        holder = getattr(inputs, ident)
        if holder.value != value:
            holder.value = value
            return True
    elif mod.get(ident) != value:  # Blender 4.x
        mod[ident] = value
        return True
    return False


def sync(obj, mod):
    nt = mod.node_group if mod is not None and mod.type == "NODES" else None
    if nt is None:
        return
    mat = first_material(obj)
    if not any(n.get(TAG) for n in nt.nodes):
        if mat is None or not _insert(nt):
            return
    ids = _idents(nt)
    changed = _set(mod, ids[MAT], mat) if mat is not None else False
    if _set(mod, ids[USE], mat is not None) or changed:
        obj.update_tag()


def touched(depsgraph, wanted):
    """Updated objects for which wanted(obj) is true. A new material slot can
    tag only the object's (empty) mesh, so those are followed back too."""
    found = []
    for upd in depsgraph.updates:
        idb = upd.id
        if isinstance(idb, bpy.types.Object):
            if wanted(idb.original):
                found.append(idb.original)
        elif isinstance(idb, bpy.types.Mesh) and not idb.original.vertices:
            mesh = idb.original
            found += [o for o in bpy.data.objects if o.data == mesh and wanted(o)]
    return found
