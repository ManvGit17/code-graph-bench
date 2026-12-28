// Lists the methods of anonymous and local classes, which the key folds into the code around them: the Java
// counterpart of truth/typescript/list_folded.js. Used only to read tools' answers.
//
//     java truth/java/ListFolded.java <repo root> <out.json> <file> ...
//
// Out: {file: [{"name": "read", "qual": "Excluder$1.read", "line": 128}]}. The number counts the
// anonymous classes written directly in a class, in source order, as in Java's class file names.
// A class `Helper` declared inside a method is `Outer$1Helper`.

import com.sun.source.tree.*;
import com.sun.source.util.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import javax.tools.*;

public class ListFolded {
    public static void main(String[] args) throws Exception {
        JavaCompiler compiler = ToolProvider.getSystemJavaCompiler();
        List<String> files = new ArrayList<>();
        for (String rel : Arrays.asList(args).subList(2, args.length)) {
            List<String> rows = new ArrayList<>();
            StandardJavaFileManager manager = compiler.getStandardFileManager(null, null, StandardCharsets.UTF_8);
            JavacTask task = (JavacTask) compiler.getTask(null, manager, d -> {}, List.of("-proc:none"), null,
                    manager.getJavaFileObjects(Paths.get(args[0], rel)));
            CompilationUnitTree unit = task.parse().iterator().next();
            SourcePositions positions = Trees.instance(task).getSourcePositions();
            new TreeScanner<Void, Void>() {
                final Deque<String> classes = new ArrayDeque<>();  // `Outer$Inner$1`, innermost first
                final Map<String, Integer> count = new HashMap<>();
                final Set<Tree> members = Collections.newSetFromMap(new IdentityHashMap<>());

                @Override
                public Void visitClass(ClassTree tree, Void unused) {
                    String outer = classes.peek();
                    String name = tree.getSimpleName().toString();
                    if (outer != null && !members.contains(tree)) {  // anonymous or local
                        name = count.merge(outer + "$" + name, 1, Integer::sum) + name;
                    }
                    members.addAll(tree.getMembers());
                    classes.push(outer == null ? name : outer + "$" + name);
                    super.visitClass(tree, unused);
                    classes.pop();
                    return null;
                }

                @Override
                public Void visitMethod(MethodTree tree, Void unused) {
                    if (classes.peek().matches(".*\\$\\d.*")) {
                        long line = unit.getLineMap().getLineNumber(positions.getStartPosition(unit, tree));
                        rows.add(String.format("{\"name\": \"%s\", \"qual\": \"%s.%s\", \"line\": %d}",
                                tree.getName(), classes.peek(), tree.getName(), line));
                    }
                    return super.visitMethod(tree, unused);
                }
            }.scan(unit, null);
            files.add("\"" + rel + "\": [" + String.join(", ", rows) + "]");
        }
        Files.writeString(Paths.get(args[1]), "{" + String.join(",\n", files) + "}\n");
    }
}
