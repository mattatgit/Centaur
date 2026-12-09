"""Read the most recent local creation journal without opening any project."""

import json
import sys
import uuid
from pathlib import Path


def report(directory):
    files = []
    for file in directory.glob("*.jsonl"):
        try:
            if str(uuid.UUID(file.stem)) == file.stem and not file.is_symlink():
                files.append(file)
        except ValueError:
            continue
    if not files:
        return "No creation timing journal was recorded in this profile."
    newest = max(files, key=lambda item: item.stat().st_mtime_ns)
    rows = []
    with newest.open("rb") as stream:
        for line in stream.read(17000).splitlines():
            try:
                row = json.loads(line)
                if (
                    isinstance(row, dict)
                    and isinstance(row.get("stage"), str)
                    and row["stage"].isascii()
                    and row["stage"].replace("_", "").isalpha()
                    and type(row.get("ms")) is int
                    and type(row.get("draft")) is int
                ):
                    rows.append(row)
            except (ValueError, UnicodeError):
                continue
    if not rows:
        return "The creation journal has no complete timing events."
    rows.sort(key=lambda row: row["ms"])
    start = rows[0]["ms"]
    lines = [f"Creation {newest.stem}"]
    for row in rows:
        draft = f" (draft {row['draft']})" if row["draft"] else ""
        lines.append(f"{row['ms'] - start:>7} ms  {row['stage']}{draft}")
    first = next(
        (row["ms"] for row in rows if row["stage"] == "gtk_draft_painted"), None
    )
    last = next(
        (row["ms"] for row in rows if row["stage"] == "gtk_interactive_painted"), None
    )
    lines.append(
        f"First painted draft to interactive preview: {last - first} ms"
        if first is not None and last is not None
        else "Draft-to-interactive interval unavailable."
    )
    return "\n".join(lines)


if __name__ == "__main__":
    print(report(Path(sys.argv[1])))
