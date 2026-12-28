import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.stream.Stream;

/**
 * Called at the start of every repo method. Finds who called it and remembers the pair once.
 * Loaded with the JDK's own classes, so code in any class loader or module can call it.
 */
public final class Hook {
    record Method(String owner, String name, String type) {}

    /** caller is null when no repo method is below on the stack: a library started this one. */
    record Edge(int callee, Method caller, int line, boolean external) {}

    record Cover(int callee, int root) {}

    static final Set<String> CLASSES = ConcurrentHashMap.newKeySet();
    static final Set<Method> LOOK_THROUGH = ConcurrentHashMap.newKeySet();
    static final Set<String> ERRORS = ConcurrentHashMap.newKeySet();
    static final Map<Integer, String> METHODS = new ConcurrentHashMap<>();
    static final Set<Edge> EDGES = ConcurrentHashMap.newKeySet();
    static final Set<Cover> COVERS = ConcurrentHashMap.newKeySet();
    static final AtomicInteger NEXT = new AtomicInteger(1);

    /** The repo method at the bottom of this thread's stack: the test, when JUnit started it. */
    static final ThreadLocal<Integer> ROOT = ThreadLocal.withInitial(() -> 0);

    // Method.invoke must be visible, or a call by reflection would look like a direct one.
    // Class references are needed only to read a frame's parameter types.
    static final StackWalker WALKER = StackWalker.getInstance(Set.of(
            StackWalker.Option.SHOW_REFLECT_FRAMES, StackWalker.Option.RETAIN_CLASS_REFERENCE));

    static int add(Method method, String details) {
        int id = NEXT.getAndIncrement();
        METHODS.put(id, method.owner + "\t" + method.name + "\t" + method.type + "\t" + details);
        return id;
    }

    public static void enter(int id) {
        Edge edge = WALKER.walk(frames -> nearestCaller(id, frames));
        if (edge == null) {
            ROOT.set(id);
        } else {
            EDGES.add(edge);
        }
        COVERS.add(new Cover(id, ROOT.get()));
    }

    static Edge nearestCaller(int id, Stream<StackWalker.StackFrame> frames) {
        boolean external = false;
        Iterator<StackWalker.StackFrame> below = frames.skip(2).iterator();  // this method and `id` itself
        while (below.hasNext()) {
            StackWalker.StackFrame frame = below.next();
            if (!CLASSES.contains(frame.getClassName())) {
                external = true;
                continue;
            }
            Method method = new Method(frame.getClassName(), frame.getMethodName(), frame.getDescriptor());
            if (!LOOK_THROUGH.contains(method)) {
                return new Edge(id, method, frame.getLineNumber(), external);
            }
        }
        return null;
    }

    static void start(Path folder) {
        Runtime.getRuntime().addShutdownHook(new Thread(() -> write(folder)));
    }

    /** One tab-separated line per method (M), edge (E), covering pair (C) and error (X). */
    static void write(Path folder) {
        List<String> lines = new ArrayList<>();
        METHODS.forEach((id, text) -> lines.add("M\t" + id + "\t" + text));
        for (Edge e : EDGES) {
            lines.add("E\t" + e.callee + "\t" + e.caller.owner + "\t" + e.caller.name + "\t" + e.caller.type
                    + "\t" + e.line + "\t" + (e.external ? 1 : 0));
        }
        COVERS.forEach(c -> lines.add("C\t" + c.callee + "\t" + c.root));
        ERRORS.forEach(text -> lines.add("X\t" + text.replaceAll("\\s+", " ")));
        if (lines.isEmpty()) {
            return;  // no repo code ran in this process
        }
        Collections.sort(lines);
        lines.add("END");
        try {
            Files.write(folder.resolve("raw-" + ProcessHandle.current().pid() + ".tsv"), lines, StandardCharsets.UTF_8);
        } catch (IOException e) {
            e.printStackTrace();
        }
    }
}
