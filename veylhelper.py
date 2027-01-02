"""Help system for Veyl: powers help() and help(topic).

Reads veylenc.vobj (JSON) from the same folder as this file.
"""
import difflib
import json
import textwrap
from pathlib import Path

DATA_FILE = Path(__file__).with_name("veylenc.vobj")
INDEX_KEY = "<<topic>>"
EXIT_WORDS = {"q", ":q", "exit"}   # not "quit": that is a help topic

# category name (from <<topic>>) -> "syntax type" used by the entries
CATEGORIES = {
    "keyword": "keyword", "keywords": "keyword",
    "built in": "built in", "builtins": "built in",
    "functions": "function",
    "methods": "methods",
    "sse": "sse",
    "library": "library", "libraries": "library",
    "syntax": "syntax",
}


class VeylHelper:
    def __init__(self, vey=None, data_file=DATA_FILE):
        self.vey = vey
        self.data = {}
        self.load_error = None
        try:
            with open(data_file, encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError) as e:
            self.load_error = f"help: could not read {data_file}: {e}"

        self.entries = {k: v for k, v in self.data.items() if k != INDEX_KEY}
        self.names = {k.lower(): k for k in self.entries}
        self.aliases = {}
        for name, entry in self.entries.items():
            for alias in entry.get("aliases") or []:
                key = alias.lower().replace("-", " ")
                self.aliases.setdefault(key, []).append(name)

    # ---------- entry point used by VEY.helper ----------
    def start(self, topic="<none>"):
        if self.load_error:
            print(self.load_error)
        elif topic == "<none>":
            self.repl()
        else:
            self.show(topic)

    def repl(self):
        print(f"""
Welcome to Veyl's built in help utility function!
Current version: {self.version}

This interface gives you information, guides, and examples for Veyls syntax.
Especially for users who are using the language for the first time and wants to learn more about it.
There are 5 topics,
Keyword, Functions, SSE, Modules, Symbols
All having separate functionality and use cases.

You can type these 5 topics to get a list of all the available elements it includes.

Veyl is still under development.
        """)
        while True:
            try:
                query = input("help> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return
            if query.lower() in EXIT_WORDS:
                return
            if query:
                self.show(query)

    # ---------- lookup ----------
    def show(self, query):
        query = str(query).strip()
        if len(query) > 1 and query[0] == query[-1] and query[0] in "\"'":
            query = query[1:-1].strip()
        low = query.lower()

        if low in ("", "topics"):
            return self.list_topics()
        if low.startswith("search "):
            return self.search(low[7:].strip())

        name = self.find(low)
        if name:
            return print(self.format(name))
        if low in CATEGORIES:
            return self.list_category(low)

        matches = self.aliases.get(low.replace("-", " "), [])
        if len(matches) == 1:
            return print(self.format(matches[0]))
        if matches:
            return print(f"'{query}' can mean: {', '.join(matches)}")

        close = difflib.get_close_matches(
            low, list(self.names) + list(self.aliases), n=4, cutoff=0.6)
        found = []
        for c in close:
            for n in ([self.names[c]] if c in self.names else self.aliases[c]):
                if n not in found:
                    found.append(n)
        hint = f" Did you mean: {', '.join(found)}?" if found else \
            f" Try 'search {query}' or 'topics'."
        print(f"No help for '{query}'.{hint}")

    def find(self, low):
        # exact first, so "open" and "open()" stay separate entries
        for key in (low, low.removesuffix("()"), "." + low.removesuffix("()")):
            if key in self.names:
                return self.names[key]
        return None

    # ---------- listings ----------
    def _print_names(self, title, names):
        print(f"\n{title}")
        print(textwrap.fill(", ".join(names), width=76,
                            initial_indent="  ", subsequent_indent="  ",
                            break_long_words=False, break_on_hyphens=False))

    def list_category(self, category):
        kind = CATEGORIES[category]
        names = [n for n, e in self.entries.items() if e.get("syntax type") == kind]
        self._print_names(f"{category} ({len(names)})", names)

    def list_topics(self):
        for category in self.data.get(INDEX_KEY, []):
            if category in CATEGORIES:
                self.list_category(category)

    def search(self, word):
        if not word:
            return print("Usage: search <word>")
        hits = [n for n, e in self.entries.items()
                if word in json.dumps([n, e.get("aliases"), e.get("description"),
                                       e.get("extra")]).lower()]
        if hits:
            self._print_names(f"Topics mentioning '{word}'", hits)
        else:
            print(f"Nothing mentions '{word}'.")

    # ---------- formatting ----------
    def format(self, name):
        entry = self.entries[name]
        lines = [f"Name ({name})"]

        def field(label, value, last=False):
            branch, pipe = ("|- ", "|  ") if not last else ("|- ", "   ")
            body = self._render(value)
            if len(body) == 1 and len(label) + len(body[0]) < 70:
                lines.append(f"{branch}{label}: {body[0]}")
            else:
                lines.append(f"{branch}{label}:")
                lines.extend(f"{pipe}    {b}".rstrip() for b in body)

        field("syntax type", entry.get("syntax type"))
        field("syntax argument", entry.get("syntax argument"))
        field("aliases", ", ".join(entry.get("aliases") or []))
        field("description", self._wrap(entry.get("description")))
        field("example uses", (entry.get("example uses") or "").strip())
        field("error cases",
              ", ".join(str(c) for c in entry.get("error cases") or []))
        field("extra", entry.get("extra"), last=True)
        return "\n" + "\n".join(lines)

    @staticmethod
    def _wrap(text):
        return "\n".join(textwrap.fill(line, width=70)
                         for line in (text or "").strip().splitlines())

    def _render(self, value):
        """Turn a string / dict / list / None into a list of lines."""
        if value in (None, "", [], {}):
            return ["none"]
        if isinstance(value, dict):
            out = []
            for key, item in value.items():
                sub = self._render(item)
                if len(sub) == 1:
                    out.extend(textwrap.wrap(f"{key}: {sub[0]}", width=70,
                                             subsequent_indent="    "))
                else:
                    out.append(f"{key}:")
                    out.extend("  " + s for s in sub)
            return out
        if isinstance(value, list):
            return [line for item in value for line in self._render(item)]
        text = str(value)
        if "\n" not in text and len(text) > 70:
            text = textwrap.fill(text, width=70)
        return text.splitlines()


if __name__ == "__main__":
    VeylHelper().start()
