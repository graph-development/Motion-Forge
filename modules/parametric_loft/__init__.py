# SPDX-License-Identifier: GPL-2.0-or-later
"""Parametric Loft: live, non-destructive lofted surfaces built from Curve objects."""

import bpy
from bpy.app.handlers import persistent
from bpy.props import PointerProperty

from .. import slot_material
from . import nodes, ops, overlay, props, ui

ADDON_VERSION = (1, 2, 0)

# Public names kept for scripts and tests.
rebuild_loft_node_tree = nodes.rebuild_loft_node_tree
sync_loft_modifier_inputs = nodes.sync_modifier_inputs

_busy = {"handler": False}


@persistent
def _on_depsgraph_update(scene, depsgraph):
    """Rebuild a loft when a profile gains/loses splines or a curve is deleted."""
    if _busy["handler"]:
        return
    _busy["handler"] = True
    try:
        for obj in scene.objects:
            cfg = getattr(obj, "parametric_loft", None)
            if cfg is None or not cfg.is_loft:
                continue
            if nodes.topology_signature(cfg) != cfg.topo_sig:
                nodes.rebuild_loft_node_tree(obj)
            slot_material.sync(obj, obj.modifiers.get(nodes.MODIFIER_NAME))
        overlay.update_cache(scene, depsgraph)
    except ReferenceError:
        pass
    finally:
        _busy["handler"] = False


@persistent
def _on_load_post(*_args):
    for obj in bpy.data.objects:
        if obj.parametric_loft.is_loft:
            slot_material.sync(obj, obj.modifiers.get(nodes.MODIFIER_NAME))


CLASSES = props.CLASSES + ops.CLASSES + ui.CLASSES


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Object.parametric_loft = PointerProperty(type=props.LOFT_PG_ObjectSettings)
    bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_update)
    bpy.app.handlers.load_post.append(_on_load_post)
    overlay.register()


def unregister():
    overlay.unregister()
    if _on_depsgraph_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_update)
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    if hasattr(bpy.types.Object, "parametric_loft"):
        del bpy.types.Object.parametric_loft
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
