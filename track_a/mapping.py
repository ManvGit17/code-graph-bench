"""Turn what a tool printed about a symbol (adapters.base.Ref) into one of our node ids.

A Ref may carry a file, a name (short, qualified or dotted-with-module) and a line that is
either the definition line or a call line. Rules, in order:
  1. file and name: the symbols in that file with that name; the one holding the line.
  2. file and line, no usable name: the innermost function holding the line, else <module>.
  3. name only: read it as module.Qualified.name, then as a name unique in the repository.
In TypeScript the key folds callbacks, object-literal methods and the like into the function
around them, so a tool's finer node is read the same way: with a file and a line, a name that
no listed symbol holding that line carries means the code that holds the line. A name alone
may also match the end of a longer qualified name, if only one does. A name that is a named
function expression or a member of an object literal (truth/typescript/list_folded.js) is read
as the function holding it, with or without a line. Answers in JavaScript
files, which the key does not read, are set aside (`outside`), and so is a callee that is such
a finer node: the key has nothing to judge it by.
In Java the key's ids carry a signature (`Lib.over(int)`, `Lib.<init>(int)`). Names are
compared without it; a signature the tool prints picks the overload, and so does a line. If
several overloads of the name are still left, the answer is `Lib.over(*)`: scoring counts it as
any overload of that name (docs/truth-java.md). A constructor is named as tools write it,
`Lib.Lib` (a tool's `Lib.<init>` is read the same way); in a Java file a name that is exactly a
symbol's is preferred to one that only ends like it, and `C.C` with no constructor written is
the class C (as the key reads `new C()`). A method Java writes itself (a record's accessor, an
enum's values()) has no source, so an answer naming one is set aside (`outside`). A package path (`shop.Checkout.checkout`) leads to the classes in that folder.
Anything else stays unmapped, and is counted as a wrong answer.
"""
import ast
import re

SEPARATORS = re.compile(r"::|/|\.")
SIGNATURE = re.compile(r"\((.*)\)$")  # Java: `over(int)`, `checkout(java.util.List<Item>, Discount)`
ARGUMENTS = re.compile(r"#(\d+)$")  # Java: `over#1`, the number of parameters
GENERICS = re.compile(r"<[^<>]*>")
EXTENSIONS = {".py": "__init__", ".ts": "index", ".tsx": "index", ".mts": "index",
              ".cts": "index"}  # extension -> the file that stands for its folder
# A TypeScript name bound at module level: a declaration that starts its line.
OUTSIDE = (".js", ".jsx", ".mjs", ".cjs")  # not read by the TypeScript key
TS_VARIABLE = re.compile(r"^(?:export\s+)?(?:declare\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)", re.M)


def split_signature(name):
    """`Lib.over(int)` -> ("Lib.over", "int"); `apply()` -> ("apply", ""); `f` -> ("f", None).
    Some tools add the number of parameters: `over#1(int)` is `over(int)`; `over#1` gives "#1".
    Types are reduced as the Java key writes them: no type arguments, last name only."""
    name = name.strip()
    match = SIGNATURE.search(name)
    if not match:
        count = ARGUMENTS.search(name)
        return (name[:count.start()], count.group(0)) if count else (name, None)
    params = match.group(1)
    while GENERICS.search(params):
        params = GENERICS.sub("", params)
    types = [t.strip().replace("...", "[]").replace(" ", "") for t in params.split(",") if t.strip()]
    types = [t.split(".")[-1] if "[" not in t else t.split("[")[0].split(".")[-1] + t[t.index("["):]
             for t in types]
    return ARGUMENTS.sub("", name[:match.start()]), ",".join(types)


def same_count(node, sig):
    """Does this Java id have as many parameters as the signature (`int,String` or `#2`)?"""
    count = lambda types: len(types.split(",")) if types else 0  # noqa: E731
    own = signature_of(node)
    return own is not None and count(own) == (int(sig[1:]) if sig.startswith("#") else count(sig))


def parts_of(name):
    """`.apply()` -> [apply]; `Discount::apply` and `Discount/apply` -> [Discount, apply].
    Java: a signature is dropped, and `Lib.<init>` is `Lib.Lib`."""
    return constructor_named([p for p in SEPARATORS.split(split_signature(name)[0]) if p])


def constructor_named(parts):
    """[Lib, <init>] -> [Lib, Lib]: how Java tools name a constructor."""
    if len(parts) >= 2 and parts[-1] == "<init>":
        return parts[:-1] + [parts[-2]]
    return parts


def signature_of(node):
    """The signature in a Java id, or None."""
    match = SIGNATURE.search(node)
    return match.group(1) if match else None


class Index:
    def __init__(self, symbols, repo_root=""):
        self.root = repo_root.replace("\\", "/").rstrip("/") + "/" if repo_root else ""
        self.by_id = {s["id"]: s for s in symbols}
        self.by_file = {}
        self.by_name = {}  # last part of the name -> symbols
        for s in symbols:
            path, qualified = s["id"].split("::", 1)
            entry = dict(s, path=path, parts=constructor_named(split_signature(qualified)[0].split(".")))
            self.by_file.setdefault(path, []).append(entry)
            self.by_name.setdefault(entry["parts"][-1], []).append(entry)
        self.files = set(self.by_file)
        self.implicit = {}  # Java: file -> {Class.member} that Java writes itself
        for s in symbols:
            for member in s.get("implicit", ()):
                path, qualified = s["id"].split("::", 1)
                self.implicit.setdefault(path, set()).add(f"{qualified}.{member}")
        self.variables = {}  # file -> names assigned at module level
        self.folded = {}  # file -> [{name, qual, line}]: what the key folds away (not Python)
        self.outside_names = set()  # dotted names of the JavaScript files
        self.dotted = {}  # every dotted suffix of a module path -> files
        for path in self.files:
            self._register(path)

    def add_variables(self, path, source):
        """Names bound by an assignment outside any function or class."""
        names = self.variables.setdefault(path, set())
        if not path.endswith(".py"):
            text = source.decode("utf-8-sig", "replace") if isinstance(source, bytes) else source
            names.update(TS_VARIABLE.findall(text))
            return
        todo = list(ast.parse(source).body)
        while todo:
            node = todo.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                names.add(node.id)
            todo.extend(ast.iter_child_nodes(node))

    def add_outside(self, paths):
        """JavaScript files: a tool's name for one is an answer the key cannot judge."""
        for path in paths:
            names = path.rsplit(".", 1)[0].split("/")
            self.outside_names.update(".".join(names[start:]) for start in range(len(names)))

    def add_folded(self, rows_by_file):
        self.folded.update(rows_by_file)

    def folded_match(self, files, parts):
        """The one function that holds the folded thing these names end in, or None."""
        holders = set()
        for path in files:
            for row in self.folded.get(path, []):
                if row["name"] == parts[-1] and ("." + row["qual"]).endswith("." + ".".join(parts)):
                    holders.add(self.enclosing(path, row["line"]))
        return holders.pop() if len(holders) == 1 else None

    def module_variable(self, ref):
        """`x = make_class(...)` at module level: an answer naming `x` means that module code."""
        path = self.relative(ref.path) if ref.path else ""
        if ref.name.strip() in self.variables.get(path, ()):
            return f"{path}::<module>"
        return None

    def add_files(self, paths):
        """Files with no symbols can still hold module-level code."""
        for path in paths:
            if path not in self.files:
                self.files.add(path)
                self._register(path)

    def _register(self, path):
        """Tools write a package's __init__.py both as `pkg` and as `pkg.__init__`, and a
        folder's index.ts both ways too."""
        stem, dot, extension = path.rpartition(".")
        if extension == "java":  # a package is its folder; the classes are inside the file
            folders = stem.split("/")[:-1]
            for start in range(len(folders)):
                self.dotted.setdefault(".".join(folders[start:]), []).append(path)
        folder_file = EXTENSIONS.get(dot + extension)
        names = (stem if folder_file else path).split("/")
        forms = [names, names[:-1]] if names[-1] == folder_file else [names]
        for form in forms:
            for start in range(len(form)):
                self.dotted.setdefault(".".join(form[start:]), []).append(path)

    def relative(self, path):
        path = path.replace("\\", "/")
        if self.root and path.lower().startswith(self.root.lower()):
            path = path[len(self.root):]
        return path.removeprefix("./")

    def choose(self, ids, sig=None):
        """One id from candidates: the one whose Java signature the tool gave, else the only one.
        Several overloads of one name, and nothing to pick by: `name(*)`."""
        ids = set(ids)
        if sig is not None and len(ids) > 1:
            ids = ({i for i in ids if signature_of(i) == sig}
                   or {i for i in ids if same_count(i, sig)} or ids)
        # Java: `Builder` is the nested class Lib.Builder, not also its constructor.
        ids = {i for i in ids if i.rsplit(".<init>(", 1)[0] == i or i.rsplit(".<init>(", 1)[0] not in ids}
        if len(ids) == 1:
            return ids.pop()
        bases = {i[:i.index("(")] for i in ids if signature_of(i) is not None}
        if len(bases) == 1 and all(signature_of(i) is not None for i in ids):
            return bases.pop() + "(*)"
        return None

    def node(self, ref, fold=True):
        path = self.relative(ref.path) if ref.path else ""
        name = ref.name.strip()
        sig = split_signature(name)[1]
        if path:
            if path not in self.files:
                return None
            if not name or name in ("<module>", path, path.rsplit("/", 1)[-1]):
                return self.enclosing(path, ref.line) if not name else f"{path}::<module>"
            if ref.line and not path.endswith(".py"):
                return self.in_file_folding(path, parts_of(name), ref.line, fold)
            found = self.in_file(path, parts_of(name), ref.line, sig)
            if not found and fold and not path.endswith(".py"):
                found = self.folded_match([path], parts_of(name))
            return found
        return self.dotted_name(name, fold=fold, sig=sig) if name else None

    def in_file(self, path, parts, line, sig=None):
        found = [s for s in self.by_file.get(path, []) if s["parts"][-len(parts):] == parts]
        if path.endswith(".java"):  # `Lib` is the class, not also its constructor `Lib.Lib`
            found = [s for s in found if s["parts"] == parts] or found
            if not found and len(parts) >= 2 and parts[-1] == parts[-2]:  # a default constructor
                return self.in_file(path, parts[:-1], line, None)
        if len(found) > 1 and line:
            holding = [s for s in found if s["start"] <= line <= s["end"]]
            found = sorted(holding, key=lambda s: -s["start"])[:1] or found
        if not found and line:  # a nested function named without the one around it
            found = [s for s in self.by_file.get(path, [])
                     if s["parts"][-1] == parts[-1] and line in (s["line"], s["start"])]
        return self.choose({s["id"] for s in found}, sig)

    def in_file_folding(self, path, parts, line, fold=True):
        """TypeScript: the symbol of this name that holds the line, else the code around it."""
        same = [s for s in self.by_file.get(path, []) if s["parts"][-len(parts):] == parts]
        holding = [s for s in same if s["start"] - 1 <= line <= s["end"]]
        if holding:
            return max(holding, key=lambda s: s["start"])["id"]
        return self.enclosing(path, line) if fold else None

    def is_folded(self, ref):
        """A node finer than the key's symbols (not a module-level variable): in TypeScript a
        callback or object member, in Java a method of an anonymous class (`Lib$1.run`)."""
        if ref.path.endswith(".java"):
            starts = {s["line"] for s in self.by_file.get(self.relative(ref.path), [])}
            return re.search(r"\$\d+", ref.name) is not None or bool(ref.line and ref.line not in starts)
        path = self.relative(ref.path) if ref.path else ""
        if path in self.files and not path.endswith(".py") and not self.module_variable(ref):
            if ref.line:
                return True
            return self.folded_match([path], parts_of(ref.name)) is not None
        if not path and ref.name:  # a name alone: a dotted path to a file, then what is in it
            return self.dotted_name(ref.name, folded_only=True) is not None
        return False

    def is_implicit(self, ref):
        """Java: a record accessor or an enum's values()/valueOf(). `Item.price`, written with
        or without the package and outer classes, and with at least the class."""
        parts = parts_of(ref.name)
        if len(parts) < 2:
            return False
        name = "." + ".".join(parts)
        paths = [self.relative(ref.path)] if ref.path else list(self.implicit)
        return any(name.endswith("." + member) or ("." + member).endswith(name)
                   for path in paths for member in self.implicit.get(path, ()))

    def outside(self, ref):
        """An answer in a file the key does not read, or a method with no source (Java)."""
        if self.implicit and self.is_implicit(ref):
            return True
        if ref.path:
            return self.relative(ref.path).endswith(OUTSIDE)
        parts = parts_of(ref.name)
        return any(".".join(parts[:cut]) in self.outside_names for cut in range(len(parts), 1, -1))

    def enclosing(self, path, line):
        """The innermost function holding the line; a class body is not a caller."""
        holding = [s for s in self.by_file.get(path, [])
                   if s["kind"] not in ("class", "interface") and s["start"] <= line <= s["end"]]
        return max(holding, key=lambda s: s["start"])["id"] if holding else f"{path}::<module>"

    def dotted_name(self, name, folded_only=False, fold=True, sig=None):
        parts = parts_of(name)
        for cut in range(len(parts), 0, -1):  # longest module prefix first
            files = self.dotted.get(".".join(parts[:cut]), [])
            rest = parts[cut:]
            if not rest:
                if len(files) == 1 and cut > 1:
                    return f"{files[0]}::<module>"
                continue
            ids = {s["id"] for f in files for s in self.by_file.get(f, []) if s["parts"] == rest}
            if folded_only:  # only the answer "this is a folded thing"
                if not ids and not any(s["parts"][-len(rest):] == rest for f in files
                                       for s in self.by_file.get(f, [])):
                    held = self.folded_match(files, rest)
                    if held:
                        return held
                continue
            if not ids:  # TypeScript: the tool leaves out the functions the symbol is nested in
                ids = {s["id"] for f in files if not f.endswith(".py")
                       for s in self.by_file.get(f, []) if s["parts"][-len(rest):] == rest}
            if chosen := self.choose(ids, sig):
                return chosen
            if not ids and rest and fold and (held := self.folded_match(files, rest)):
                return held
        if folded_only:
            return None
        ids = {s["id"] for s in self.by_name.get(parts[-1], []) if s["parts"][-len(parts):] == parts}
        return self.choose(ids, sig)
