// Lists every Java symbol and call site in a repository: the Java counterpart of
// truth/typescript/list_symbols.js. Parse only (no types, no classpath), using the JDK's own
// parser, so it needs nothing but a JDK. Rules in docs/truth-java.md.
//
//     java truth/java/ListSymbols.java <repo root> <out.json>
//
// Symbols: named classes, interfaces, enums and records, and the methods and constructors
// declared directly in them. Anything inside a method body (lambdas, anonymous and local
// classes) folds into that method. Field initialisers and initialiser blocks belong to
// Class.<clinit> (static) or Class.<initializer> (instance).
// Call sites: method calls, super(...)/this(...), `new C(...)` and method references, each with
// the position of the name that "go to definition" is asked about.

import com.sun.source.tree.*;
import com.sun.source.util.*;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.regex.*;
import java.util.stream.*;
import javax.lang.model.element.Modifier;
import javax.tools.*;

public class ListSymbols {
    static final Set<String> SKIP = Set.of(".git", "target", "build", "node_modules", "out", ".mvn", ".idea");
    static final Set<String> TEST_ANNOTATIONS =
            Set.of("Test", "ParameterizedTest", "RepeatedTest", "TestFactory", "TestTemplate");

    public static void main(String[] args) throws IOException {
        Path root = Paths.get(args[0]).toRealPath();
        List<Path> files;
        try (Stream<Path> walk = Files.walk(root)) {
            files = walk.filter(p -> p.toString().endsWith(".java") && Files.isRegularFile(p))
                    .filter(p -> root.relativize(p).getNameCount() == 1
                            || StreamSupport.stream(root.relativize(p).getParent().spliterator(), false)
                                    .noneMatch(part -> SKIP.contains(part.toString())))
                    .sorted(Comparator.comparing(p -> rel(root, p)))
                    .collect(Collectors.toList());
        }
        JavaCompiler compiler = ToolProvider.getSystemJavaCompiler();
        StringBuilder out = new StringBuilder();
        out.append("{\"java\": ").append(str(System.getProperty("java.version"))).append(", \"files\": {");
        boolean first = true;
        for (Path file : files) {
            String rel = rel(root, file);
            out.append(first ? "\n" : ",\n").append(str(rel)).append(": ");
            first = false;
            out.append(listFile(compiler, file, rel));
        }
        out.append("\n}}\n");
        Files.writeString(Paths.get(args[1]), out.toString(), StandardCharsets.UTF_8);
    }

    static String rel(Path root, Path p) {
        return root.relativize(p).toString().replace('\\', '/');
    }

    static String listFile(JavaCompiler compiler, Path file, String rel) throws IOException {
        String text = Files.readString(file, StandardCharsets.UTF_8);
        if (!text.isEmpty() && text.charAt(0) == '\uFEFF') {
            text = " " + text.substring(1);  // keep offsets: the BOM becomes a space
        }
        final String source = text;
        JavaFileObject unit = new SimpleJavaFileObject(file.toUri(), JavaFileObject.Kind.SOURCE) {
            @Override
            public CharSequence getCharContent(boolean ignoreEncodingErrors) {
                return source;
            }
        };
        DiagnosticCollector<JavaFileObject> problems = new DiagnosticCollector<>();
        JavacTask task = (JavacTask) compiler.getTask(null, null, problems,
                List.of("-proc:none", "--release", "25", "--enable-preview"), null, List.of(unit));
        CompilationUnitTree cu = task.parse().iterator().next();
        String error = problems.getDiagnostics().stream()
                .filter(d -> d.getKind() == Diagnostic.Kind.ERROR)
                .map(d -> d.getLineNumber() + ": " + d.getMessage(Locale.ROOT))
                .findFirst().orElse(null);
        Lister lister = new Lister(rel, source, cu, Trees.instance(task).getSourcePositions());
        lister.scan(new TreePath(cu), null);
        return "{\"error\": " + (error == null ? "null" : str(error))
                + ", \"symbols\": [" + String.join(", ", lister.symbols)
                + "], \"sites\": [" + String.join(", ", lister.sites) + "]}";
    }

    static class Lister extends TreePathScanner<Void, Void> {
        final String rel, source;
        final CompilationUnitTree cu;
        final SourcePositions positions;
        final LineMap lines;
        final List<String> symbols = new ArrayList<>(), sites = new ArrayList<>();
        final Deque<String> classes = new ArrayDeque<>();  // named classes we are inside
        final Deque<Boolean> interfaces = new ArrayDeque<>();
        final Deque<List<String>> components = new ArrayDeque<>();  // a record's, else empty
        final Deque<Boolean> testCase = new ArrayDeque<>();  // extends JUnit 3's TestCase
        String caller = null;  // null: at class level, outside any method or initialiser

        Lister(String rel, String source, CompilationUnitTree cu, SourcePositions positions) {
            this.rel = rel;
            this.source = source;
            this.cu = cu;
            this.positions = positions;
            this.lines = cu.getLineMap();
        }

        long start(Tree t) {
            return positions.getStartPosition(cu, t);
        }

        long end(Tree t) {
            return positions.getEndPosition(cu, t);
        }

        int line(long pos) {
            return (int) lines.getLineNumber(pos);
        }

        int col(long pos) {  // UTF-16 units from the start of the line, as LSP counts them
            return (int) (pos - lines.getStartPosition(lines.getLineNumber(pos)));
        }

        String owner() {
            return String.join(".", (Iterable<String>) classes::descendingIterator);
        }

        /** Where the identifier `name` first appears at or after `from`, skipping comments. */
        long find(String name, long from, Pattern pattern) {
            Matcher m = pattern.matcher(source);
            int at = (int) Math.max(from, 0);
            while (m.find(at)) {
                if (!inComment(m.start(1))) {
                    return m.start(1);
                }
                at = m.end();
            }
            return -1;
        }

        boolean inComment(int pos) {
            int lineStart = source.lastIndexOf('\n', pos - 1) + 1;
            if (source.substring(lineStart, pos).contains("//")) {
                return true;
            }
            int open = source.lastIndexOf("/*", pos), close = source.lastIndexOf("*/", pos);
            return open >= 0 && open > close;
        }

        static Pattern identifier(String name) {
            return Pattern.compile("(?<![\\w$])(" + Pattern.quote(name) + ")(?![\\w$])");
        }

        void symbol(String id, String kind, long namePos, Tree tree, String extra) {
            symbols.add("{\"id\": " + str(id) + ", \"kind\": " + str(kind)
                    + ", \"line\": " + line(namePos) + ", \"col\": " + col(namePos)
                    + ", \"start\": " + line(start(tree)) + ", \"end\": " + line(end(tree)) + extra + "}");
        }

        void site(String kind, long namePos, String name) {
            if (caller == null || namePos < 0) {
                return;
            }
            sites.add("{\"kind\": " + str(kind) + ", \"line\": " + line(namePos) + ", \"col\": " + col(namePos)
                    + ", \"name\": " + str(name) + ", \"caller\": " + str(caller) + "}");
        }

        long afterModifiers(Tree tree, ModifiersTree modifiers) {
            long end = end(modifiers);
            return end > 0 ? end : start(tree);
        }

        @Override
        public Void visitClass(ClassTree tree, Void unused) {
            if (caller != null || tree.getSimpleName().isEmpty()) {
                return super.visitClass(tree, null);  // local or anonymous: folds into its method
            }
            String name = tree.getSimpleName().toString();
            Tree.Kind k = tree.getKind();
            boolean isInterface = k == Tree.Kind.INTERFACE || k == Tree.Kind.ANNOTATION_TYPE;
            long namePos = find(name, afterModifiers(tree, tree.getModifiers()),
                    Pattern.compile("(?:class|interface|enum|record)\\s+(" + Pattern.quote(name) + ")(?![\\w$])"));
            classes.push(name);
            interfaces.push(isInterface);
            List<String> recordComponents = new ArrayList<>();
            if (k == Tree.Kind.RECORD) {  // in a record, the instance fields are its components
                for (Tree member : tree.getMembers()) {
                    if (member instanceof VariableTree v && !v.getModifiers().getFlags().contains(Modifier.STATIC)) {
                        recordComponents.add(typeText(v.getType()));
                    }
                }
            }
            components.push(recordComponents);
            testCase.push(tree.getExtendsClause() != null && typeText(tree.getExtendsClause()).equals("TestCase"));
            StringBuilder extra = new StringBuilder();
            extra.append(", \"type\": ").append(str(k.toString().toLowerCase(Locale.ROOT)));
            if (tree.getExtendsClause() != null) {
                extra.append(", \"extends\": ").append(str(typeText(tree.getExtendsClause())));
            }
            extra.append(", \"implements\": [").append(tree.getImplementsClause().stream()
                    .map(t -> str(typeText(t))).collect(Collectors.joining(", "))).append("]");
            // Methods Java writes itself, with no source to point at: a record's accessors and an
            // enum's values()/valueOf(). The key cannot judge an answer that names one.
            List<String> implicit = new ArrayList<>();
            if (k == Tree.Kind.ENUM) {
                implicit.addAll(List.of("values", "valueOf"));
            }
            for (Tree member : tree.getMembers()) {
                if (k == Tree.Kind.RECORD && member instanceof VariableTree v
                        && !v.getModifiers().getFlags().contains(Modifier.STATIC)) {
                    implicit.add(v.getName().toString());
                }
            }
            extra.append(", \"implicit\": [").append(implicit.stream().map(ListSymbols::str)
                    .collect(Collectors.joining(", "))).append("]");
            symbol(rel + "::" + owner(), isInterface ? "interface" : "class", namePos, tree, extra.toString());
            for (Tree member : tree.getMembers()) {
                if (member instanceof VariableTree field) {
                    // Enum constants and interface fields are static too.
                    boolean isStatic = isInterface || field.getModifiers().getFlags().contains(Modifier.STATIC)
                            || (k == Tree.Kind.ENUM && field.getInitializer() instanceof NewClassTree nc
                                && end(field.getModifiers()) <= 0 && nc.getIdentifier().toString().equals(name));
                    inInitialiser(isStatic, field);
                } else if (member instanceof BlockTree block) {
                    inInitialiser(block.isStatic(), block);
                } else {
                    scan(member, null);
                }
            }
            testCase.pop();
            components.pop();
            interfaces.pop();
            classes.pop();
            return null;
        }

        void inInitialiser(boolean isStatic, Tree tree) {
            caller = rel + "::" + owner() + (isStatic ? ".<clinit>" : ".<initializer>");
            scan(tree, null);
            caller = null;
        }

        @Override
        public Void visitMethod(MethodTree tree, Void unused) {
            if (caller != null) {
                return super.visitMethod(tree, null);  // a method of a local or anonymous class
            }
            boolean ctor = tree.getReturnType() == null;
            String name = ctor ? classes.peek() : tree.getName().toString();
            long from = afterModifiers(tree, tree.getModifiers());
            for (Tree t : tree.getTypeParameters()) {
                from = Math.max(from, end(t));
            }
            if (!ctor) {
                from = Math.max(from, end(tree.getReturnType()));
            }
            long namePos = find(name, from, identifier(name));
            List<String> params = new ArrayList<>();
            for (VariableTree p : tree.getParameters()) {
                params.add(typeText(p.getType()));
            }
            if (ctor && params.isEmpty() && !components.peek().isEmpty() && compact(namePos, name)) {
                params.addAll(components.peek());  // `Point { ... }` takes the record's components
            }
            String id = rel + "::" + owner() + "." + (ctor ? "<init>" : name) + "(" + String.join(",", params) + ")";
            Set<Modifier> flags = tree.getModifiers().getFlags();
            // JUnit 4 and 5 mark tests with an annotation; JUnit 3 runs public testX() methods
            // of a TestCase subclass.
            boolean isTest = tree.getModifiers().getAnnotations().stream()
                    .map(a -> typeText(a.getAnnotationType()))
                    .anyMatch(TEST_ANNOTATIONS::contains)
                    || (testCase.peek() && name.startsWith("test") && tree.getParameters().isEmpty()
                        && flags(tree).contains(Modifier.PUBLIC));
            boolean isAbstract = flags.contains(Modifier.ABSTRACT)
                    || (interfaces.peek() && tree.getBody() == null);
            String extra = (ctor ? ", \"constructs\": true" : "")
                    + (flags.contains(Modifier.STATIC) ? ", \"static\": true" : "")
                    + (isAbstract ? ", \"abstract\": true" : "")
                    + (isTest ? ", \"test\": true" : "");
            symbol(id, "method", namePos, tree, extra);
            caller = id;
            scan(tree.getDefaultValue(), null);
            scan(tree.getBody(), null);
            caller = null;
            return null;
        }

        static Set<Modifier> flags(MethodTree tree) {
            return tree.getModifiers().getFlags();
        }

        /** A record's compact constructor: its name is followed by `{`, not by `(`. */
        boolean compact(long namePos, String name) {
            int at = (int) namePos + name.length();
            while (at < source.length() && Character.isWhitespace(source.charAt(at))) {
                at++;
            }
            return at < source.length() && source.charAt(at) == '{';
        }

        @Override
        public Void visitMethodInvocation(MethodInvocationTree tree, Void unused) {
            ExpressionTree select = tree.getMethodSelect();
            if (select instanceof IdentifierTree id) {
                String name = id.getName().toString();
                String kind = name.equals("super") ? "super" : name.equals("this") ? "this" : "call";
                site(kind, start(id), name);
            } else if (select instanceof MemberSelectTree ms) {
                String name = ms.getIdentifier().toString();
                site("call", end(ms) - name.length(), name);
            }
            return super.visitMethodInvocation(tree, null);
        }

        @Override
        public Void visitNewClass(NewClassTree tree, Void unused) {
            Tree type = tree.getIdentifier();
            while (true) {
                if (type instanceof ParameterizedTypeTree p) {
                    type = p.getType();
                } else if (type instanceof AnnotatedTypeTree a) {
                    type = a.getUnderlyingType();
                } else {
                    break;
                }
            }
            if (type instanceof IdentifierTree id) {
                site("ctor", start(id), id.getName().toString());
            } else if (type instanceof MemberSelectTree ms) {
                String name = ms.getIdentifier().toString();
                site("ctor", end(ms) - name.length(), name);
            }
            return super.visitNewClass(tree, null);
        }

        @Override
        public Void visitMemberReference(MemberReferenceTree tree, Void unused) {
            String name = tree.getName().toString();
            String written = name.equals("<init>") ? "new" : name;
            site("reference", end(tree) - written.length(), written);
            return super.visitMemberReference(tree, null);
        }

        /** A parameter type as written, erased: no type arguments, last name only, arrays kept. */
        static String typeText(Tree t) {
            if (t instanceof ParameterizedTypeTree p) {
                return typeText(p.getType());
            }
            if (t instanceof ArrayTypeTree a) {
                return typeText(a.getType()) + "[]";
            }
            if (t instanceof AnnotatedTypeTree a) {
                return typeText(a.getUnderlyingType());
            }
            if (t instanceof MemberSelectTree m) {
                return m.getIdentifier().toString();
            }
            if (t instanceof IdentifierTree i) {
                return i.getName().toString();
            }
            return String.valueOf(t);
        }
    }

    static String str(String s) {
        StringBuilder b = new StringBuilder("\"");
        for (char c : s.toCharArray()) {
            switch (c) {
                case '"' -> b.append("\\\"");
                case '\\' -> b.append("\\\\");
                case '\n' -> b.append("\\n");
                case '\r' -> b.append("\\r");
                case '\t' -> b.append("\\t");
                default -> {
                    if (c < 0x20 || c > 0x7e) {
                        b.append(String.format("\\u%04x", (int) c));
                    } else {
                        b.append(c);
                    }
                }
            }
        }
        return b.append('"').toString();
    }
}
