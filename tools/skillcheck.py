"""Check Blueprint's entrypoint, local paths and evaluation data with Python 3."""

import argparse
import json
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path


REFERENCE_LINK = re.compile(r"\]\((?:\./)?(references/[^\s)#]+)(?:#[^)]*)?\)")
LOCAL_PATH = re.compile(
    r"(?<![\w/])(?:tools/[\w*/.-]+\.py|houses/[\w.-]+(?:/[\w*.-]+)*/?)"
)
# This paragraph cites a script from a separate historical Gwangju film checkout.
GWANGJU_CITATION = "the Gwangju `houses/community/community_people.py`"


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def frontmatter_fields(text):
    """Read unquoted, quoted or block-style top-level scalar fields."""
    lines = text.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        return {}
    end = lines.index("---", 1)
    fields = {}
    for index, line in enumerate(lines[1:end], start=1):
        match = re.fullmatch(r"(name|description):[ \t]*(.*)", line)
        if not match:
            continue
        key, value = match.groups()
        if key in fields:
            raise ValueError(f"duplicate frontmatter field: {key}")
        if value in {">", ">-", ">+", "|", "|-", "|+"}:
            parts = []
            for part in lines[index + 1:end]:
                if part and not part[0].isspace():
                    break
                parts.append(part.strip())
            value = (" " if value.startswith(">") else "\n").join(parts)
        elif value.startswith('"'):
            value = json.loads(value)
        elif value.startswith("'") and value.endswith("'"):
            value = value[1:-1].replace("''", "'")
        fields[key] = value
    return fields


def validate_evals(root, add):
    def load(name, skill_field):
        path = f"evals/{name}.json"
        try:
            content = (root / path).read_text(encoding="utf-8")
        except FileNotFoundError:
            add("eval-schema", "error", "Required eval file is missing.", path)
            return None
        try:
            data = json.loads(content)
        except ValueError as error:
            add("input", "error", str(error), path)
            return None
        if not isinstance(data, dict) or data.get(skill_field) != root.name:
            add("eval-schema", "error", f"Expected {skill_field} to equal {root.name}.", path)
            return None
        return data

    path = "evals/triggers.json"
    triggers = load("triggers", "skill")
    if triggers is not None:
        positive = triggers.get("should_trigger")
        if not isinstance(positive, list) or not 12 <= len(positive) <= 16 or not all(map(nonempty, positive)):
            add("eval-schema", "error", "Expected 12–16 non-empty should_trigger queries.", path)
        negative = triggers.get("should_not_trigger")
        if not isinstance(negative, list) or not negative:
            add("eval-schema", "error", "Expected a non-empty should_not_trigger list.", path)
        else:
            for index, case in enumerate(negative):
                if not isinstance(case, dict) or not all(nonempty(case.get(k)) for k in ("query", "better")):
                    add("eval-schema", "error", "Expected query and better strings.", path, index=index)
                elif case["better"] == root.name:
                    add("eval-schema", "error", "A boundary case must name another skill.", path, index=index)

    path = "evals/evals.json"
    scenarios = load("evals", "skill_name")
    if scenarios is None:
        return
    cases = scenarios.get("evals")
    if not isinstance(cases, list) or not 6 <= len(cases) <= 10:
        add("eval-schema", "error", "Expected 6–10 eval scenarios.", path)
        return
    seen = set()
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            add("eval-schema", "error", "Expected an eval object.", path, index=index)
            continue
        identifier = case.get("id")
        if not (nonempty(identifier) or type(identifier) is int) or identifier in seen:
            add("eval-schema", "error", "Expected a unique string or integer id.", path, index=index)
        else:
            seen.add(identifier)
        if not all(nonempty(case.get(key)) for key in ("prompt", "expected_output")):
            add("eval-schema", "error", "Expected prompt and expected_output strings.", path, index=index)
        assertions = case.get("assertions")
        if not isinstance(assertions, list) or not assertions or not all(map(nonempty, assertions)):
            add("eval-schema", "error", "Expected a non-empty list of assertion strings.", path, index=index)


def inspect(root, issues):
    def add(check, severity, message, path, **details):
        key = ":".join(str(part) for part in (check, path, *details.values()))
        issues.append(dict(key=key, check=check, severity=severity, message=message,
                           data=dict(path=path, **details)))

    entry = (root / "SKILL.md").read_text(encoding="utf-8")
    try:
        fields = frontmatter_fields(entry)
    except ValueError as error:
        add("frontmatter", "error", str(error), "SKILL.md")
    else:
        if fields.get("name") != root.name:
            add("name", "error", f"Expected name to equal folder name {root.name}.", "SKILL.md")
        description = fields.get("description")
        if not nonempty(description):
            add("description", "error", "Description is missing or empty.", "SKILL.md")
        elif len(description) > 1024:
            add("description", "error", "Description exceeds 1,024 characters.", "SKILL.md",
                characters=len(description))
    lines = len(entry.splitlines())
    if lines > 300:
        add("line-count", "warning", "SKILL.md exceeds 300 lines.", "SKILL.md", lines=lines)

    links = set(REFERENCE_LINK.findall(entry))
    refs = sorted(path for path in (root / "references").rglob("*") if path.is_file())
    files = {path.relative_to(root).as_posix() for path in refs}
    for path in sorted(files - links):
        add("reference-link", "error", "Reference is not linked from SKILL.md.", path)
    for path in sorted(links - files):
        add("reference-link", "error", "Linked reference does not exist.", path)

    documents = [("SKILL.md", entry)]
    documents.extend((path.relative_to(root).as_posix(), path.read_text(encoding="utf-8"))
                     for path in refs if path.suffix.lower() == ".md")
    for document, body in documents:
        for line_number, line in enumerate(body.splitlines(), start=1):
            if document == "references/apartment-complex.md":
                line = line.replace(GWANGJU_CITATION, "")
            for target in dict.fromkeys(LOCAL_PATH.findall(line)):
                target = target.rstrip(".")
                exists = any(root.glob(target)) if "*" in target else (root / target).exists()
                if not exists:
                    add("local-path", "error", "Named repository path does not exist.", document,
                        line=line_number, target=target)
    validate_evals(root, add)


def check(root):
    issues = []
    try:
        inspect(root, issues)
    except (OSError, UnicodeError) as error:
        issues.append(dict(key="input:read", check="input", severity="error",
                           message=str(error), data={}))
    return issues


def selftest():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "blueprint"
        for parent in ("references", "tools", "houses/demo", "evals"):
            (root / parent).mkdir(parents=True)
        (root / "tools/real.py").touch()
        (root / "houses/demo/build.py").touch()
        ref = root / "references/demo.md"
        ref.write_text("Use tools/real.py and houses/demo/build.py.", encoding="utf-8")
        triggers = {"skill": "blueprint", "should_trigger": [f"집 {i}" for i in range(12)],
                    "should_not_trigger": [{"query": "방 한 장", "better": "cad-interior-render"}]}
        cases = {"skill_name": "blueprint", "evals": [
            dict(id=i, prompt="집", expected_output="film", assertions=["mentions preview"])
            for i in range(6)
        ]}
        for name, value in (("triggers", triggers), ("evals", cases)):
            (root / f"evals/{name}.json").write_text(json.dumps(value), encoding="utf-8")
        entry = root / "SKILL.md"
        valid = "---\nname: blueprint\ndescription: " + "집" * 1024 + "\n---\n"
        entry.write_text(valid + "[Demo](references/demo.md#section)\n", encoding="utf-8")
        assert check(root) == []
        entry.write_text(valid.replace("name: blueprint", "name: other").replace("집\n", "집집\n")
                         + "\n" * 301 + "tools/missing.py houses/demo/missing.py\n", encoding="utf-8")
        ref.write_text("Use tools/also_missing.py.", encoding="utf-8")
        cases["evals"][1]["id"] = 0
        cases["evals"][2]["assertions"] = []
        (root / "evals/evals.json").write_text(json.dumps(cases), encoding="utf-8")
        issues = check(root)
        assert {issue["check"] for issue in issues} == {
            "name", "description", "line-count", "reference-link", "local-path", "eval-schema"
        }
        assert sum(issue["check"] == "local-path" for issue in issues) == 3
        assert sum(issue["check"] == "eval-schema" for issue in issues) == 2
        (root / "evals/triggers.json").write_text("{", encoding="utf-8")
        assert any(issue["check"] == "input" for issue in check(root))


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()
    if args.selftest:
        try:
            selftest()
        except AssertionError as error:
            issues = [dict(key="selftest", check="selftest", severity="error",
                           message=str(error) or "Self-test assertion failed.", data={})]
        else:
            issues = []
    else:
        issues = check(Path(__file__).resolve().parents[1])
    if args.format == "json":
        print(json.dumps(dict(schema="blueprint/issues@1", source="skillcheck",
                              generated=datetime.now(timezone.utc).isoformat(), issues=issues),
                         ensure_ascii=False))
    elif issues:
        for issue in issues:
            print(f"{issue['severity']} {issue['key']}: {issue['message']}")
    else:
        print("skillcheck selftest: PASS" if args.selftest else "skillcheck: PASS")
    if any(issue["check"] == "input" for issue in issues):
        return 2
    return int(any(issue["severity"] == "error" for issue in issues))  # warnings pass, as in the other checks


if __name__ == "__main__":
    sys.exit(main())
