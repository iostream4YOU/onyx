"""Apple Shortcuts as a silent bridge to apps that have no API.

WhatsApp for Mac ships an Intents extension that handles Apple's INSendMessageIntent. Shortcuts'
"Send Message" action hands the message to that background extension, so it is sent with no
WhatsApp window and no change of focus. Officially supported, unlike unofficial WhatsApp clients.

ONYX builds a tiny shortcut, "ONYX WhatsApp", that reads {"to": ..., "text": ...} from its input
and sends it with Show When Run off. You add it once (Shortcuts asks you to confirm); after that
ONYX runs it with the `shortcuts` command-line tool.
"""

from __future__ import annotations

import json
import plistlib
import subprocess
import tempfile
import uuid
from pathlib import Path

WHATSAPP_SHORTCUT = "ONYX WhatsApp"
_WHATSAPP_APP = {"BundleIdentifier": "net.whatsapp.WhatsApp", "Name": "WhatsApp", "TeamIdentifier": "57T9237FN3"}


def _output(action_uuid: str, name: str) -> dict:
    return {"OutputUUID": action_uuid, "Type": "ActionOutput", "OutputName": name}


def _attachment(value: dict) -> dict:
    return {"Value": value, "WFSerializationType": "WFTextTokenAttachment"}


def _text(value: dict) -> dict:
    return {"Value": {"string": "￼", "attachmentsByRange": {"{0, 1}": value}}, "WFSerializationType": "WFTextTokenString"}


def whatsapp_workflow() -> dict:
    """The shortcut: Get Dictionary from Input → "to" and "text" → Send Message via WhatsApp."""
    parse, to, text = (str(uuid.uuid4()).upper() for _ in range(3))
    actions = [
        {"WFWorkflowActionIdentifier": "is.workflow.actions.detect.dictionary",
         "WFWorkflowActionParameters": {"UUID": parse, "WFInput": _attachment({"Type": "ExtensionInput"})}},
        {"WFWorkflowActionIdentifier": "is.workflow.actions.getvalueforkey",
         "WFWorkflowActionParameters": {"UUID": to, "WFDictionaryKey": "to",
                                        "WFInput": _attachment(_output(parse, "Dictionary"))}},
        {"WFWorkflowActionIdentifier": "is.workflow.actions.getvalueforkey",
         "WFWorkflowActionParameters": {"UUID": text, "WFDictionaryKey": "text",
                                        "WFInput": _attachment(_output(parse, "Dictionary"))}},
        {"WFWorkflowActionIdentifier": "is.workflow.actions.sendmessage",
         "WFWorkflowActionParameters": {
             "IntentAppDefinition": _WHATSAPP_APP,
             "ShowWhenRun": False,
             "WFSendMessageActionRecipients": _attachment(_output(to, "Dictionary Value")),
             "WFSendMessageContent": _text(_output(text, "Dictionary Value")),
         }},
    ]
    return {
        "WFWorkflowActions": actions,
        "WFWorkflowClientVersion": "2607.0.2",
        "WFWorkflowMinimumClientVersion": 900,
        "WFWorkflowMinimumClientVersionString": "900",
        "WFWorkflowIcon": {"WFWorkflowIconStartColor": 4292093695, "WFWorkflowIconGlyphNumber": 59511},
        "WFWorkflowImportQuestions": [],
        "WFWorkflowInputContentItemClasses": ["WFStringContentItem", "WFGenericFileContentItem", "WFDictionaryContentItem"],
        "WFWorkflowOutputContentItemClasses": [],
        "WFWorkflowTypes": [],
        "WFQuickActionSurfaces": [],
        "WFWorkflowHasShortcutInputVariables": True,
        "WFWorkflowHasOutputFallback": False,
    }


def build_whatsapp_shortcut(out_dir: Path) -> Path:
    """Write and sign "ONYX WhatsApp.shortcut" in out_dir. Opening it asks you to add it."""
    out_dir.mkdir(parents=True, exist_ok=True)
    raw = out_dir / "ONYX WhatsApp.unsigned.shortcut"
    signed = out_dir / f"{WHATSAPP_SHORTCUT}.shortcut"
    raw.write_bytes(plistlib.dumps(whatsapp_workflow(), fmt=plistlib.FMT_BINARY))
    subprocess.run(["shortcuts", "sign", "--mode", "anyone", "--input", str(raw), "--output", str(signed)],
                   check=True, capture_output=True, text=True, timeout=60)
    raw.unlink(missing_ok=True)
    return signed


def installed(name: str) -> bool:
    try:
        out = subprocess.run(["shortcuts", "list"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return name in out.splitlines()


def run(name: str, payload: dict, timeout: float = 30) -> str:
    """Run a shortcut with a JSON payload as its input. Raises RuntimeError with Shortcuts' reason."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(payload, f, ensure_ascii=False)
        path = f.name
    try:
        p = subprocess.run(["shortcuts", "run", name, "--input-path", path], capture_output=True, text=True,
                           timeout=timeout)
    finally:
        Path(path).unlink(missing_ok=True)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout).strip() or f"The {name} shortcut failed.")
    return p.stdout.strip()


if __name__ == "__main__":  # python -m onyx.mac.shortcuts: build the WhatsApp shortcut and open it to add
    import sys

    if installed(WHATSAPP_SHORTCUT):
        print(f'"{WHATSAPP_SHORTCUT}" is already in Shortcuts.')
        sys.exit(0)
    path = build_whatsapp_shortcut(Path.home() / ".onyx" / "shortcuts")
    subprocess.run(["open", str(path)], check=False)
    print(f'Opened {path.name}. Click "Add Shortcut" in Shortcuts, and ONYX will send WhatsApp messages without opening WhatsApp.')
