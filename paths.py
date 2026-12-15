# SPDX-License-Identifier: GPL-2.0-or-later
"""Where Motion Forge keeps user presets.

Blender deletes an extension's own user folder when the extension is
uninstalled, and that folder also changes with the install source (a ZIP
install and an install from the update link land in different repositories).
So presets live in Blender's config folder instead, which survives both:

    <config>/graph_team/motion_forge/<subfolder>

A "Presets Folder" preference can point somewhere else (for example a synced
drive). The first time a subfolder is used, presets from the old places are
copied in. Existing files are never overwritten.
"""

import glob
import os
import shutil

import bpy

PACKAGE = __package__
MARKER = ".motion_forge_migrated"


def default_root():
    return bpy.utils.user_resource("CONFIG", path=os.path.join("graph_team", "motion_forge"), create=True)


def custom_root():
    addon = bpy.context.preferences.addons.get(PACKAGE)
    prefs = getattr(addon, "preferences", None)
    folder = getattr(prefs, "presets_folder", "") if prefs else ""
    folder = bpy.path.abspath(folder.strip()) if folder and folder.strip() else ""
    return os.path.normpath(folder) if folder else ""


def root():
    return custom_root() or default_root()


def _old_folders(sub):
    """Folders that may hold presets from Motion Forge 1.0.x."""
    found = []
    try:
        path = bpy.utils.extension_path_user(PACKAGE, path=sub, create=False)
        if path:
            found.append(path)
            # The same extension installed from another repository (ZIP vs. update link)
            ext_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.normpath(path))))
            found += glob.glob(os.path.join(ext_root, "*", "motion_forge", sub))
    except (ValueError, TypeError, AttributeError):
        pass
    return found


def _copy_missing(src, dst):
    copied = 0
    if not os.path.isdir(src) or os.path.normpath(src) == os.path.normpath(dst):
        return 0
    for name in os.listdir(src):
        if name.startswith(".") or name.startswith("._"):
            continue
        s, d = os.path.join(src, name), os.path.join(dst, name)
        if os.path.isfile(s) and not os.path.exists(d):
            try:
                shutil.copy2(s, d)
                copied += 1
            except OSError:
                pass
    return copied


def preset_dir(sub):
    """The folder for one kind of preset, created and migrated on first use."""
    folder = os.path.join(root(), sub)
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        folder = os.path.join(default_root(), sub)
        os.makedirs(folder, exist_ok=True)
    marker = os.path.join(folder, MARKER)
    if not os.path.exists(marker):
        sources = list(_old_folders(sub))
        if custom_root():
            sources.insert(0, os.path.join(default_root(), sub))
        for src in sources:
            _copy_missing(src, folder)
        try:
            with open(marker, "w", encoding="utf-8") as f:
                f.write("Presets from older places were copied here once.\n")
        except OSError:
            pass
    return folder
