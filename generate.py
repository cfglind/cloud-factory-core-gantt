#!/usr/bin/env python3
"""
Fetches CORE + linked PLT tickets from Jira and generates gantt-data.json.

Usage:
    export JIRA_EMAIL="your-email@cloudfactory.dk"
    export JIRA_API_TOKEN="your-api-token"
    python generate.py

Get an API token at: https://id.atlassian.net/manage-profile/security/api-tokens
"""

import os, json, base64, sys
from datetime import datetime, timezone
from urllib.request import urlopen, Request
from urllib.parse import urlencode
from urllib.error import URLError, HTTPError

JIRA_BASE   = "https://cloudfactorydk.atlassian.net"
JIRA_BROWSE = f"{JIRA_BASE}/browse"
EXCLUDED_PLT = {"PLT-6165"}  # umbrella link — not meaningful to show per ticket
OUTPUT = "gantt-data.json"


# ── Jira API helpers ──────────────────────────────────────────

def auth_header():
    email = os.environ.get("JIRA_EMAIL", "")
    token = os.environ.get("JIRA_API_TOKEN", "")
    if not email or not token:
        print("ERROR: JIRA_EMAIL and JIRA_API_TOKEN environment variables must be set.", file=sys.stderr)
        sys.exit(1)
    cred = base64.b64encode(f"{email}:{token}".encode()).decode()
    return {"Authorization": f"Basic {cred}", "Accept": "application/json"}

def jira_get(path, params=None):
    url = f"{JIRA_BASE}{path}"
    if params:
        url += "?" + urlencode(params)
    req = Request(url, headers=auth_header())
    try:
        with urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except HTTPError as e:
        print(f"Jira API error {e.code} for {url}: {e.read().decode()}", file=sys.stderr)
        raise

def search(jql, fields, max_results=100):
    data = jira_get("/rest/api/3/search", {
        "jql": jql,
        "fields": ",".join(fields),
        "maxResults": max_results,
    })
    return data["issues"]

def get_issue(key, fields):
    return jira_get(f"/rest/api/3/issue/{key}", {"fields": ",".join(fields)})


# ── Data transformation ───────────────────────────────────────

FIELDS = ["summary", "status", "duedate", "issuetype", "parent", "created", "issuelinks"]

def parse_issue(iss):
    f = iss["fields"]
    parent = f.get("parent") or {}
    linked_plt = []
    for lnk in f.get("issuelinks", []):
        linked = lnk.get("outwardIssue") or lnk.get("inwardIssue") or {}
        k = linked.get("key", "")
        if k.startswith("PLT-") and k not in EXCLUDED_PLT:
            linked_plt.append(k)
    return {
        "key":        iss["key"],
        "summary":    f.get("summary", ""),
        "status":     f.get("status", {}).get("name", ""),
        "duedate":    f.get("duedate"),
        "created":    (f.get("created") or "")[:10],
        "issuetype":  f.get("issuetype", {}).get("name", ""),
        "parent":     parent.get("key"),
        "linked_plt": linked_plt,
    }

def status_class(status, duedate, today):
    s = status.lower().replace(" ", "")
    if s == "done":        return "bar-done"
    if s == "inprogress":  return "bar-inprogress"
    if s == "blocked":     return "bar-blocked"
    if duedate and duedate < today: return "bar-overdue"
    return "bar-todo"

def badge_class(status, duedate, today):
    s = status.lower().replace(" ", "")
    if s == "done":        return "badge-done"
    if s == "inprogress":  return "badge-inprogress"
    if s == "blocked":     return "badge-blocked"
    if duedate and duedate < today: return "badge-overdue"
    return "badge-todo"

def badge_label(status, duedate, today):
    s = status.lower()
    if s == "done":        return "DONE"
    if s == "in progress": return "IN PROGRESS"
    if s == "blocked":     return "BLOCKED"
    if duedate and duedate < today: return "OVERDUE"
    return "TO DO"

def type_icon(issuetype):
    if issuetype == "Epic":    return "◆"
    if issuetype == "Subtask": return "⬡"
    return "☐"

def row_class(issuetype):
    if issuetype == "Epic":    return "row-epic"
    if issuetype == "Subtask": return "row-subtask"
    return "row-task"

def group_html(t, today, extra_class=""):
    icon = type_icon(t["issuetype"])
    rc   = row_class(t["issuetype"]) + (f" {extra_class}" if extra_class else "")
    bc   = badge_class(t["status"], t.get("duedate"), today)
    bl   = badge_label(t["status"], t.get("duedate"), today)
    summary = t["summary"].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return (
        f'<div class="row-label {rc}">'
        f'<span class="type-icon">{icon}</span>'
        f'<a href="{JIRA_BROWSE}/{t["key"]}" target="_blank" class="ticket-key">{t["key"]}</a>'
        f'<span class="ticket-summary">{summary}</span>'
        f'<span class="badge {bc}">{bl}</span>'
        f'</div>'
    )

def item_tooltip(t):
    due = t.get("duedate") or "No due date"
    links = ", ".join(t.get("linked_plt", [])) or "—"
    return f'{t["key"]}: {t["summary"]}\nStatus: {t["status"]}\nDue: {due}\nLinked PLT: {links}'


# ── Build groups + items ──────────────────────────────────────

EPIC_ORDER   = ["CORE-1", "CORE-4", "CORE-5", "CORE-14", "CORE-2", "CORE-3"]

def build_gantt(core_tickets, plt_tickets, today):
    by_key   = {t["key"]: t for t in core_tickets}
    children = {}
    for t in core_tickets:
        if t["parent"] and t["parent"] in by_key:
            children.setdefault(t["parent"], []).append(t["key"])

    # Keys already placed into the hierarchy
    placed = set()

    groups = []
    items  = []
    order  = [0]  # mutable counter

    def add_ticket(t, extra_class=""):
        key = t["key"]
        placed.add(key)
        nested = children.get(key, [])

        g = {
            "id":        key,
            "content":   group_html(t, today, extra_class),
            "order":     order[0],
            "className": f"group-{t['issuetype'].lower()}",
            "showNested": True,
        }
        if nested:
            g["nestedGroups"] = nested
        groups.append(g)
        order[0] += 1

        start = t["created"] or today
        end   = t.get("duedate")
        item  = {
            "id":        f"item-{key}",
            "group":     key,
            "content":   f'<span class="bar-label">{key}</span>',
            "start":     start,
            "className": status_class(t["status"], end, today) + (f" {extra_class}" if extra_class else ""),
            "title":     item_tooltip(t),
        }
        if end:
            item["end"]  = end
            item["type"] = "range"
        else:
            item["type"] = "point"
        items.append(item)

    # Epics + their subtrees
    for epic_key in EPIC_ORDER:
        if epic_key not in by_key:
            continue
        add_ticket(by_key[epic_key])
        for child_key in children.get(epic_key, []):
            add_ticket(by_key[child_key])
            for sub_key in children.get(child_key, []):
                add_ticket(by_key[sub_key])

    # Any CORE tickets not yet placed (standalone tasks / unrecognised epics)
    for t in core_tickets:
        if t["key"] not in placed:
            add_ticket(t)

    # PLT section
    plt_keys = [t["key"] for t in plt_tickets]
    groups.append({
        "id":          "plt-header",
        "content":     '<div class="row-label row-section-header">◈ LINKED PLT TICKETS</div>',
        "order":       order[0],
        "className":   "group-section-header",
        "nestedGroups": plt_keys,
        "showNested":  True,
    })
    order[0] += 1

    for t in plt_tickets:
        groups.append({
            "id":        t["key"],
            "content":   group_html(t, today, "row-plt"),
            "order":     order[0],
            "className": "group-plt",
            "showNested": True,
        })
        order[0] += 1

        start = t["created"] or today
        end   = t.get("duedate")
        item  = {
            "id":        f"item-{t['key']}",
            "group":     t["key"],
            "content":   f'<span class="bar-label">{t["key"]}</span>',
            "start":     start,
            "className": status_class(t["status"], end, today) + " bar-plt",
            "title":     f'{t["key"]}: {t["summary"]}\nStatus: {t["status"]}\nDue: {end or "No due date"}',
        }
        if end:
            item["end"]  = end
            item["type"] = "range"
        else:
            item["type"] = "point"
        items.append(item)

    return groups, items


# ── Main ──────────────────────────────────────────────────────

def main():
    today = datetime.now(timezone.utc).date().isoformat()
    print(f"Fetching CORE tickets from Jira…")
    core_raw = search("project = CORE ORDER BY key ASC", FIELDS)
    core     = [parse_issue(i) for i in core_raw]
    print(f"  → {len(core)} tickets")

    # Extract linked PLT keys
    plt_keys = set()
    for t in core:
        for k in t["linked_plt"]:
            plt_keys.add(k)
    print(f"Fetching {len(plt_keys)} linked PLT tickets: {', '.join(sorted(plt_keys))}")

    plt = []
    for k in sorted(plt_keys):
        try:
            raw = get_issue(k, FIELDS)
            plt.append(parse_issue(raw))
            print(f"  → {k}: {plt[-1]['summary'][:50]}")
        except Exception as e:
            print(f"  Warning: could not fetch {k}: {e}", file=sys.stderr)

    groups, items = build_gantt(core, plt, today)

    overdue    = sum(1 for t in core if t.get("duedate") and t["duedate"] < today and t["status"] != "Done")
    in_progress = sum(1 for t in core if t["status"] == "In Progress")
    done       = sum(1 for t in core if t["status"] == "Done")

    data = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "groups": groups,
        "items":  items,
        "meta": {
            "total_core":       len(core),
            "total_linked_plt": len(plt),
            "in_progress":      in_progress,
            "overdue":          overdue,
            "done":             done,
        },
    }

    with open(OUTPUT, "w") as f:
        json.dump(data, f, indent=2)
    print(f"\nWrote {OUTPUT}: {len(groups)} groups, {len(items)} items")
    print(f"Stats: {in_progress} in progress, {overdue} overdue, {done} done")


if __name__ == "__main__":
    main()
