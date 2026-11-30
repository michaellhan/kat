#!/usr/bin/env python3
"""Builds ONE public "Kat Sleep" shortcut that works for every Kat user.

    python3 build.py                      # -> out/Kat Sleep.shortcut (signed, no secrets inside)
    python3 build.py --link URL           # pre-fill the setup question (testing)
    python3 build.py --mac-proxy ZIP_URL  # Mac test build: swaps Health for files from a zip (Health doesn't run on Macs)
    python3 build.py --no-triggers        # leave the automations out

What makes it general (vs. a per-user file):
  * No token in the file. On install, Shortcuts asks one setup question: "Paste your Kat sleep link".
    The link (e.g. https://<kat>/sleep?token=...) carries the user's identity, so one file serves everyone.
  * The automations ship inside the file (WFWorkflowTriggers): Sleep Focus off (woke up), Sleep Focus on
    (lights out) and 12:00 daily. Nobody has to build automations by hand.
  * No Repeat loop. Each column (starts / ends / values) is one variable, so months of history format in
    seconds instead of never finishing.
  * The server picks how far back to send: the shortcut GETs the link first and reads {"days": N}. A new user
    gets their whole history on the first run, later runs send a few days of overlap (the server dedupes).
  * Lights-out needs no second shortcut: every POST carries the current Focus and the send time, so a run
    started by "Sleep Focus turned on" tells Kat when the lights went out.

Sign once on a Mac (`shortcuts sign --mode anyone`), import, share the iCloud link. Contract: see CONTRACT.md.
"""
import argparse, plistlib, subprocess, sys, uuid
from pathlib import Path

NAME = "Kat Sleep"
QUESTION = "Paste your Kat sleep link (Kat sends it to you; it looks like https://…/sleep?token=…)"
FALLBACK_DAYS = "7"  # used only if the server doesn't answer {"days": N}
SLEEP_FOCUS = {"Identifier": "com.apple.sleep.sleep-mode", "DisplayString": "Sleep"}
NOON = {"hour": 12, "minute": 0}

OBJ = "￼"  # Shortcuts' placeholder character for an inline variable


# ---------- plist helpers ----------

def U():
    return str(uuid.uuid4()).upper()


def text(s):
    return {"Value": {"string": s}, "WFSerializationType": "WFTextTokenString"}


def token_text(parts):
    """parts: str or variable refs -> WFTextTokenString with attachmentsByRange."""
    s, att = "", {}
    for p in parts:
        if isinstance(p, str):
            s += p
        else:
            att[f"{{{len(s)}, 1}}"] = p
            s += OBJ
    return {"Value": {"string": s, "attachmentsByRange": att}, "WFSerializationType": "WFTextTokenString"}


def out(uid, name, *aggr):
    d = {"OutputUUID": uid, "OutputName": name, "Type": "ActionOutput"}
    if aggr:
        d["Aggrandizements"] = list(aggr)
    return d


def prop(name):
    return {"Type": "WFPropertyVariableAggrandizement", "PropertyName": name, "PropertyUserInfo": 0}


ISO = {"Type": "WFDateFormatVariableAggrandizement", "WFDateFormatStyle": "ISO 8601", "WFISO8601IncludeTime": True}


def attachment(ref):
    return {"Value": ref, "WFSerializationType": "WFTextTokenAttachment"}


def dict_field(items):
    return {"Value": {"WFDictionaryFieldValueItems": [
        {"WFItemType": 0, "WFKey": text(k), "WFValue": v} for k, v in items]},
        "WFSerializationType": "WFDictionaryFieldValue"}


def act(ident, **params):
    return {"WFWorkflowActionIdentifier": f"is.workflow.actions.{ident}", "WFWorkflowActionParameters": params}


def trigger(identifier, params, min_version=None):
    t = {"WFTriggerIdentifier": identifier, "WFTriggerUUID": U(), "WFTriggerSerializedParameters": params}
    if min_version:
        t["WFTriggerMinimumClientVersion"] = min_version
    return t


# ---------- the shortcut ----------

def samples_health(days_ref):
    """Find Health Samples: Type is Sleep, Start Date is in the last <days_ref> days, oldest first, no limit."""
    uid = U()
    find = act("filter.health.quantity", UUID=uid,
        WFContentItemFilter={"Value": {
            "WFActionParameterFilterPrefix": 1,  # all of the following
            "WFContentPredicateBoundedDate": False,
            "WFActionParameterFilterTemplates": [
                {"Bounded": True, "Operator": 4, "Property": "Type", "Removable": False,
                 "Values": {"Enumeration": {"Value": "Sleep", "WFSerializationType": "WFStringSubstitutableState"}}},
                {"Bounded": True, "Operator": 1001, "Property": "Start Date", "Removable": True,  # is in the last
                 "Values": {"Number": attachment(days_ref), "Unit": 16}},  # 16 = days
            ]},
            "WFSerializationType": "WFContentPredicateTableTemplate"},
        WFContentItemSortProperty="Start Date",
        WFContentItemSortOrder="Oldest First",
        WFContentItemLimitEnabled=False,
    )
    cols = {"starts": ("Start Date", True), "ends": ("End Date", True), "values": ("Value", False)}
    return [find], uid, "Health Samples", cols


def samples_mac_proxy(days_ref, zip_url):
    """Mac test stand-in for Health: files from a zip, filtered by Last Modified Date in the last <days> days.
    Exercises the same filter/variable/column mechanics; Find Health Samples itself only runs on iPhone."""
    dl, unzip, filt = U(), U(), U()
    acts = [
        act("downloadurl", UUID=dl, WFURL=text(zip_url)),
        act("unzip", UUID=unzip, WFArchive=attachment(out(dl, "Contents of URL"))),
        act("filter.files", UUID=filt, WFContentItemInputParameter=attachment(out(unzip, "Files")),
            WFContentItemFilter={"Value": {
                "WFActionParameterFilterPrefix": 1,
                "WFContentPredicateBoundedDate": False,
                "WFActionParameterFilterTemplates": [
                    {"Bounded": True, "Operator": 1001, "Property": "Last Modified Date", "Removable": True,
                     "Values": {"Number": attachment(days_ref), "Unit": 16}},
                ]},
                "WFSerializationType": "WFContentPredicateTableTemplate"},
            WFContentItemSortProperty="Last Modified Date",
            WFContentItemSortOrder="Oldest First",
            WFContentItemLimitEnabled=False),
    ]
    cols = {"starts": ("Last Modified Date", True), "ends": ("Creation Date", True), "values": ("Name", False)}
    return acts, filt, "Files", cols


def build(link="", mac_proxy=None, triggers=True):
    link_id, get_id, days_id, if_group, if_end, t_yes, t_no, focus_id, now_id, post_id = (U() for _ in range(10))

    actions = [
        # 0: the user's link. The setup question below fills this in on install. A Text action, not a URL
        # action: for a URL action Shortcuts shows a list editor, where an empty list needs a "+" tap first.
        act("gettext", UUID=link_id, WFTextActionText=text(link)),
        # 1-2: ask the server how many days to send -> {"days": N}
        act("downloadurl", UUID=get_id, WFURL=token_text([out(link_id, "Text")]), WFHTTPMethod="GET"),
        act("getvalueforkey", UUID=days_id, WFGetDictionaryValueType="Value", WFDictionaryKey=text("days"),
            WFInput=attachment(out(get_id, "Contents of URL"))),
        # 3-7: If the server answered, use it, otherwise FALLBACK_DAYS
        act("conditional", GroupingIdentifier=if_group, WFControlFlowMode=0, WFCondition=100,  # has any value
            WFInput={"Type": "Variable", "Variable": attachment(out(days_id, "Dictionary Value"))}),
        act("gettext", UUID=t_yes, WFTextActionText=token_text([out(days_id, "Dictionary Value")])),
        act("conditional", GroupingIdentifier=if_group, WFControlFlowMode=1),
        act("gettext", UUID=t_no, WFTextActionText=text(FALLBACK_DAYS)),
        act("conditional", GroupingIdentifier=if_group, WFControlFlowMode=2, UUID=if_end),
    ]
    days_ref = out(if_end, "If Result")

    find_actions, src_id, src_name, cols = (samples_mac_proxy(days_ref, mac_proxy) if mac_proxy
                                            else samples_health(days_ref))
    actions += find_actions

    def column(key):
        prop_name, is_date = cols[key]
        aggr = [prop(prop_name)] + ([ISO] if is_date else [])
        # A multi-item variable inside text becomes one item per line: the whole column, no loop.
        return token_text([out(src_id, src_name, *aggr)])

    actions += [
        act("dnd.getfocus", UUID=focus_id),
        act("date", UUID=now_id, WFDateActionMode="Current Date"),
        act("downloadurl", UUID=post_id,
            WFURL=token_text([out(link_id, "Text")]),
            WFHTTPMethod="POST",
            WFHTTPBodyType="JSON",
            WFJSONValues=dict_field([
                ("starts", column("starts")),
                ("ends", column("ends")),
                ("values", column("values")),
                ("focus", token_text([out(focus_id, "Focus")])),
                ("sentAt", token_text([out(now_id, "Date", ISO)])),
                ("days", token_text([days_ref])),
                ("client", text("kat-sleep-shortcut/1")),
            ])),
    ]

    wf = {
        "WFWorkflowName": NAME,
        "WFWorkflowClientVersion": "2607.0.2",
        "WFWorkflowMinimumClientVersion": 900,
        "WFWorkflowMinimumClientVersionString": "900",
        "WFWorkflowIcon": {"WFWorkflowIconStartColor": 1440408063, "WFWorkflowIconGlyphNumber": 59511},
        "WFWorkflowImportQuestions": [{
            "ActionIndex": 0, "Category": "Parameter", "ParameterKey": "WFTextActionText",
            "Text": QUESTION, "DefaultValue": link,
        }],
        "WFWorkflowTypes": [],
        "WFWorkflowInputContentItemClasses": [],
        "WFWorkflowHasOutputFallback": False,
        "WFWorkflowHasShortcutInputVariables": False,
        "WFQuickActionSurfaces": [],
        "WFWorkflowActions": actions,
    }
    if triggers:
        wf["WFWorkflowTriggers"] = [
            trigger("WFUserFocusActivityTrigger", {"WFFocusEvent": "disable", "WFFocusMode": SLEEP_FOCUS}),  # woke up
            trigger("WFUserFocusActivityTrigger", {"WFFocusMode": SLEEP_FOCUS}),  # lights out (turned on)
            trigger("WFTimeOfDayTrigger", {"WFTimeComponents": NOON}, "5114"),  # safety net
        ]
    return wf


def sign(wf, out_path):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    unsigned = out_path.with_suffix(".unsigned.shortcut")
    with open(unsigned, "wb") as f:
        plistlib.dump(wf, f, fmt=plistlib.FMT_BINARY)
    r = subprocess.run(["shortcuts", "sign", "--mode", "anyone", "--input", str(unsigned), "--output", str(out_path)],
                       capture_output=True, text=True)
    unsigned.unlink(missing_ok=True)
    if r.returncode != 0 or not out_path.exists():
        sys.exit(f"sign failed: {r.stderr or r.stdout}")
    print(f"signed -> {out_path} ({out_path.stat().st_size} bytes)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--link", default="", help="pre-fill the setup question (testing only; leave empty to publish)")
    ap.add_argument("--mac-proxy", metavar="ZIP_URL", help="Mac test build: files from this zip stand in for Health")
    ap.add_argument("--no-triggers", action="store_true")
    ap.add_argument("--name", default=NAME)
    ap.add_argument("--out", default=None)
    ap.add_argument("--unsigned", action="store_true", help="write the plain plist only (for inspection)")
    a = ap.parse_args()
    NAME = a.name
    wf = build(a.link, a.mac_proxy, not a.no_triggers)
    here = Path(__file__).resolve().parent
    dest = Path(a.out) if a.out else here / "out" / f"{NAME}.shortcut"
    if a.unsigned:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(dest, "wb") as f:
            plistlib.dump(wf, f, fmt=plistlib.FMT_BINARY)
        print(f"unsigned -> {dest}")
    else:
        sign(wf, dest)
