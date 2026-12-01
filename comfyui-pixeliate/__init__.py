"""comfyui-pixeliate : les deux noeuds qui parlent au chat de Pixeliate.

PxPreview ("Pixeliate · Preview") montre un apercu intermediaire.
PxAsk     ("Pixeliate · Ask")     pose une question et attend la reponse.

Installation : ce dossier dans ComfyUI/custom_nodes/ (Pixeliate y met une
jonction), puis redemarrer ComfyUI.
"""
import os
import sys

try:
    from .nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS
except ImportError:
    # ComfyUI charge le pack comme un module isole : on charge nodes.py nous-memes
    # (un nom unique, pour ne pas masquer le module 'nodes' de ComfyUI).
    import importlib.util

    _HERE = os.path.dirname(os.path.abspath(__file__))
    _NAME = "comfyui_pixeliate_nodes"
    if _NAME in sys.modules:
        _mod = sys.modules[_NAME]
    else:
        _spec = importlib.util.spec_from_file_location(_NAME, os.path.join(_HERE, "nodes.py"))
        _mod = importlib.util.module_from_spec(_spec)
        sys.modules[_NAME] = _mod
        _spec.loader.exec_module(_mod)
    NODE_CLASS_MAPPINGS = _mod.NODE_CLASS_MAPPINGS
    NODE_DISPLAY_NAME_MAPPINGS = _mod.NODE_DISPLAY_NAME_MAPPINGS

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
