import java.io.IOException;
import java.lang.classfile.*;
import java.lang.classfile.constantpool.ClassEntry;
import java.lang.classfile.instruction.*;
import java.lang.constant.*;
import java.lang.instrument.*;
import java.nio.file.*;
import java.security.ProtectionDomain;
import java.util.*;
import java.util.stream.Stream;

/**
 * Loaded by the JVM before the tests (-javaagent:agent.jar=<repo root>,<output folder>).
 * As each class of the repo is loaded, puts `Hook.enter(<number>)` at the start of its methods.
 * Which methods those are in our own ids is worked out later, by java_runtime.py.
 */
public final class Agent {
    static final ClassDesc HOOK = ClassDesc.of("Hook");
    static final MethodTypeDesc TAKES_INT = MethodTypeDesc.of(ConstantDescs.CD_void, ConstantDescs.CD_int);

    public static void premain(String args, Instrumentation instrumentation) throws IOException {
        if (System.getProperty("maven.home") != null) {
            return;  // Maven's own process: it only starts the one that runs the tests
        }
        String[] parts = args.split(",");
        Set<String> repo = compiledClasses(Path.of(parts[0], "target"));
        Hook.start(Path.of(parts[1]));
        instrumentation.addTransformer(new ClassFileTransformer() {
            @Override
            public byte[] transform(ClassLoader loader, String name, Class<?> redefined,
                                    ProtectionDomain domain, byte[] bytes) {
                if (!repo.contains(name)) {
                    return null;  // a library's class, or one made while running (a proxy, a mock)
                }
                try {
                    return addHooks(loader, bytes);
                } catch (Throwable e) {  // the JVM would hide it; the Python script stops on it
                    Hook.ERRORS.add(name + ": " + e);
                    return null;
                }
            }
        });
    }

    /** The repo's own classes: exactly those its build wrote. */
    static Set<String> compiledClasses(Path target) throws IOException {
        Set<String> names = new HashSet<>();
        for (String folder : List.of("classes", "test-classes")) {
            Path root = target.resolve(folder);
            if (Files.isDirectory(root)) {
                try (Stream<Path> walk = Files.walk(root)) {
                    walk.map(p -> root.relativize(p).toString().replace('\\', '/'))
                            .filter(p -> p.endsWith(".class"))
                            .forEach(p -> names.add(p.substring(0, p.length() - ".class".length())));
                }
            }
        }
        return names;
    }

    static byte[] addHooks(ClassLoader loader, byte[] bytes) {
        // Rewriting a method means working out its stack maps again, which needs its class hierarchy.
        ClassFile classFile = ClassFile.of(ClassFile.ClassHierarchyResolverOption.of(
                ClassHierarchyResolver.ofResourceParsing(loader).orElse(ClassHierarchyResolver.defaultResolver())));
        ClassModel model = classFile.parse(bytes);
        String owner = model.thisClass().asInternalName().replace('/', '.');
        Hook.CLASSES.add(owner);
        return classFile.transformClass(model, (builder, element) -> {
            if (!(element instanceof MethodModel method) || method.code().isEmpty()) {
                builder.with(element);
                return;
            }
            Hook.Method key = new Hook.Method(owner, method.methodName().stringValue(),
                    method.methodType().stringValue());
            if (compilerMade(method)) {
                Hook.LOOK_THROUGH.add(key);
                builder.with(element);
                return;
            }
            int id = Hook.add(key, details(model, method));
            builder.transformMethod(method, MethodTransform.transformingCode(new CodeTransform() {
                @Override
                public void atStart(CodeBuilder code) {
                    code.loadConstant(id).invokestatic(HOOK, "enter", TAKES_INT);
                }

                @Override
                public void accept(CodeBuilder code, CodeElement part) {
                    code.with(part);
                }
            }));
        });
    }

    /** Bridges and accessors (access$000): nobody wrote them. A lambda's body is written code. */
    static boolean compilerMade(MethodModel method) {
        return (method.flags().flagsMask() & ClassFile.ACC_SYNTHETIC) != 0
                && !method.methodName().stringValue().startsWith("lambda$");
    }

    /**
     * Source file, first line and, for a constructor, the this(...) or super(...) call in it:
     * its line, class and parameter types. That call is the first <init> call without a `new`.
     * Last, the interface of a class that has exactly one, as `new Shape() { ... }` does.
     */
    static String details(ClassModel model, MethodModel method) {
        String file = model.findAttribute(Attributes.sourceFile()).map(a -> a.sourceFile().stringValue()).orElse("");
        int first = 0, line = 0, news = 0;
        String chained = "0\t\t";
        boolean looking = method.methodName().stringValue().equals("<init>");
        for (CodeElement part : method.code().get()) {
            if (part instanceof LineNumber number) {
                line = number.line();
                first = first == 0 ? line : first;
            } else if (part instanceof NewObjectInstruction) {
                news++;
            } else if (looking && part instanceof InvokeInstruction call && call.opcode() == Opcode.INVOKESPECIAL
                    && call.name().stringValue().equals("<init>")) {
                if (news == 0) {
                    ClassEntry target = call.owner();
                    chained = line + "\t" + target.asInternalName().replace('/', '.') + "\t" + call.type().stringValue();
                    looking = false;
                } else {
                    news--;
                }
            }
        }
        String implemented = model.interfaces().size() == 1
                ? model.interfaces().getFirst().asInternalName().replace('/', '.') : "";
        return file + "\t" + first + "\t" + chained + "\t" + implemented;
    }
}
