"""Detect what a project is built with from its manifests and lockfiles. Standard library only.

    from stack_detect import detect
    detect(".")  ->  [{"language": "python", "path": "api", "runtime": ">=3.12", "manager": "uv", "deps": [...], ...}, ...]

Python, JavaScript/TypeScript, .NET, Java/Kotlin/Android, Go, Rust and Swift/iOS. TOML manifests need Python 3.11
(tomllib); on older Python they are skipped. Nothing is installed or executed.
"""
from __future__ import annotations

import functools
import json
import os
import pathlib
import re
import xml.etree.ElementTree as ET

try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None

SKIP = {"node_modules", "venv", "env", "__pycache__", "dist", "build", "target", "bin", "obj", "Pods", "vendor", "DerivedData"}
MAX_DEPTH = 4

# The libraries worth naming first in the note, per ecosystem (lower-case; a trailing * is a prefix match).
KNOWN = {
    "PyPI": ["fastapi", "django", "flask", "starlette", "pydantic", "sqlalchemy", "alembic", "celery", "pandas", "numpy",
             "torch", "langchain", "openai", "httpx", "pytest"],
    "npm": ["next", "react", "react-native", "expo", "vue", "nuxt", "svelte", "@sveltejs/kit", "@angular/core", "vite",
            "express", "fastify", "hono", "@nestjs/core", "tailwindcss", "typescript", "prisma", "drizzle-orm",
            "@tanstack/react-query", "vitest", "jest", "@playwright/test"],
    "NuGet": ["microsoft.entityframeworkcore*", "microsoft.aspnetcore.*", "microsoft.maui*", "xunit", "nunit", "mstest*"],
    "Maven": ["org.springframework.boot:spring-boot-starter-parent", "org.springframework.boot:spring-boot-gradle-plugin",
              "org.springframework.boot:spring-boot-starter*", "io.quarkus*", "io.micronaut*", "io.ktor*",
              "org.jetbrains.kotlin:kotlin-gradle-plugin", "androidx.compose*", "com.google.dagger:hilt*", "androidx.room*",
              "org.junit*"],
    "Go": ["github.com/gin-gonic/gin", "github.com/labstack/echo*", "github.com/gofiber/fiber*", "github.com/go-chi/chi*",
           "gorm.io/gorm", "github.com/spf13/cobra", "google.golang.org/grpc"],
    "crates.io": ["tokio", "axum", "actix-web", "rocket", "serde", "sqlx", "diesel", "clap", "tauri", "leptos", "bevy"],
    "SwiftURL": ["github.com/apple/swift-nio", "github.com/vapor/vapor", "github.com/alamofire/alamofire",
                 "github.com/firebase/firebase-ios-sdk"],
}
PYTHON_TEST = {"uv": "uv run pytest", "poetry": "poetry run pytest", "pdm": "pdm run pytest", "pipenv": "pipenv run pytest",
               "pip": "python -m pytest"}
PYTHON_ADD = {"uv": "uv add <name>", "poetry": "poetry add <name>", "pdm": "pdm add <name>", "pipenv": "pipenv install <name>",
              "pip": "pip install <name> (pin the version it installed)"}
JS_ADD = {"npm": "npm install <name>", "pnpm": "pnpm add <name>", "yarn": "yarn add <name>", "bun": "bun add <name>",
          "deno": "deno add npm:<name>"}
JS_TEST = {"npm": "npm test", "pnpm": "pnpm test", "yarn": "yarn test", "bun": "bun run test", "deno": "deno task test"}
JS_BUILD = {"npm": "npm run build", "pnpm": "pnpm build", "yarn": "yarn build", "bun": "bun run build", "deno": "deno task build"}


# --- reading ---------------------------------------------------------------------------------------------------------

def read(path):
    try:
        return pathlib.Path(path).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def load_json(path):
    try:
        return json.loads(read(path))
    except ValueError:
        return None


def load_toml(path):
    if tomllib is None:
        return {}
    try:
        return tomllib.loads(read(path))
    except (tomllib.TOMLDecodeError, ValueError):
        return {}


def find_up(folder, root, name):
    """The nearest file called `name` in `folder` or an ancestor, never above `root`."""
    folder = pathlib.Path(folder)
    while True:
        if (folder / name).is_file():
            return folder / name
        if folder == root or folder.parent == folder:
            return None
        folder = folder.parent


def xml_root(path):
    try:
        tree = ET.fromstring(read(path))
    except ET.ParseError:
        return None
    for element in tree.iter():
        element.tag = element.tag.split("}")[-1]
    return tree


def first_version(text):
    match = re.search(r"\d+(?:\.\d+){0,3}", text or "")
    return match.group(0) if match else None


def exact(spec):
    """The version when `spec` names exactly one (1.2.3, =1.2.3, ==1.2.3), else None."""
    match = re.fullmatch(r"\s*={0,3}\s*v?(\d+(?:\.\d+)*(?:[-+][\w.]+)?)\s*", spec or "")
    return match.group(1) if match else None


def dep(name, declared=None, version=None, dev=False):
    return {"name": name, "declared": declared, "version": version, "dev": dev}


def merge_deps(deps):
    """One entry per name: the first, taking an exact version from a later one when the first has none."""
    seen = {}
    for d in deps:
        if d["name"] not in seen:
            seen[d["name"]] = dict(d)
            continue
        kept = seen[d["name"]]
        kept["version"] = kept["version"] or d["version"]
        kept["dev"] = kept["dev"] and d["dev"]
    return list(seen.values())


def stack(language, folder, root, files, deps, ecosystem, runtime=None, manager=None, commands=None, **extra):
    result = {"language": language, "path": pathlib.Path(folder).relative_to(root).as_posix() or ".", "runtime": runtime,
              "manager": manager, "ecosystem": ecosystem, "files": sorted(set(files)), "deps": merge_deps(deps),
              "commands": commands or {}, "platform": []}
    result.update(extra)
    return result


# --- Python ----------------------------------------------------------------------------------------------------------

REQ_FILE = re.compile(r"requirements([-_.][\w.-]+)?\.txt$")
PEP508 = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*(\(?\s*[<>=!~][^;]*)?(?:;.*)?$")


def py_name(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def py_requirement(text, dev=False):
    match = PEP508.match(re.split(r"\s#", text.strip())[0])
    if not match:
        return None
    spec = re.sub(r"[\s()]", "", match.group(2) or "")
    pinned = exact(spec) if spec.startswith("==") and "*" not in spec else None
    return dep(py_name(match.group(1)), spec or None, pinned, dev)


def poetry_dep(name, spec, dev):
    declared = spec if isinstance(spec, str) else (spec or {}).get("version")
    pinned = exact(declared) if declared and re.fullmatch(r"\d[\w.]*", declared) else None
    return dep(py_name(name), declared, pinned, dev)


def toml_packages(path):
    return {py_name(p["name"]): p["version"] for p in load_toml(path).get("package", []) if "name" in p and "version" in p}


def pyproject_deps(data):
    """(dependencies, python version, manager, pytest configured) from a parsed pyproject.toml."""
    project, tool = data.get("project", {}), data.get("tool", {})
    deps = [d for d in (py_requirement(t) for t in project.get("dependencies", [])) if d]
    for group in project.get("optional-dependencies", {}).values():
        deps += [d for d in (py_requirement(t, True) for t in group) if d]
    for group in data.get("dependency-groups", {}).values():
        deps += [d for d in (py_requirement(t, True) for t in group if isinstance(t, str)) if d]
    poetry, runtime = tool.get("poetry", {}), None
    for name, spec in poetry.get("dependencies", {}).items():
        if name.lower() == "python":
            runtime = spec if isinstance(spec, str) else None
        else:
            deps.append(poetry_dep(name, spec, False))
    for group in poetry.get("group", {}).values():
        deps += [poetry_dep(n, s, True) for n, s in group.get("dependencies", {}).items()]
    deps += [poetry_dep(n, s, True) for n, s in poetry.get("dev-dependencies", {}).items()]
    manager = "uv" if "uv" in tool else "poetry" if poetry else "pdm" if "pdm" in tool else None
    return deps, runtime or project.get("requires-python"), manager, "pytest" in tool


def scan_python(folder, files, dirs, root):
    requirements = [f for f in files if REQ_FILE.match(f)]
    if not ("pyproject.toml" in files or "Pipfile" in files or requirements):
        return []
    deps, manifests, runtime, manager, pytest_configured = [], [], None, None, False
    if "pyproject.toml" in files:
        manifests.append("pyproject.toml")
        deps, runtime, manager, pytest_configured = pyproject_deps(load_toml(folder / "pyproject.toml"))
    if "Pipfile" in files:
        manifests.append("Pipfile")
        manager = manager or "pipenv"
        data = load_toml(folder / "Pipfile")
        for section, dev in (("packages", False), ("dev-packages", True)):
            for name, spec in data.get(section, {}).items():
                declared = spec if isinstance(spec, str) else (spec or {}).get("version")
                declared = None if declared == "*" else declared
                deps.append(dep(py_name(name), declared, exact(declared) if declared and declared.startswith("==") else None, dev))
    for name in requirements:
        manifests.append(name)
        for line in read(folder / name).splitlines():
            if line.strip() and not line.lstrip().startswith(("#", "-")):
                found = py_requirement(line, "dev" in name or "test" in name)
                if found:
                    deps.append(found)
    locked = {}
    for lock, owner in (("uv.lock", "uv"), ("poetry.lock", "poetry"), ("pdm.lock", "pdm")):
        if find_up(folder, root, lock):
            locked.update(toml_packages(find_up(folder, root, lock)))
            manifests.append(lock)
            manager = manager or owner
    pipfile_lock = find_up(folder, root, "Pipfile.lock")
    data = load_json(pipfile_lock) if pipfile_lock else None
    if isinstance(data, dict):
        manifests.append("Pipfile.lock")
        for section in ("default", "develop"):
            for name, entry in (data.get(section) or {}).items():
                version = exact((entry or {}).get("version") or "")
                if version:
                    locked.setdefault(py_name(name), version)
    for d in deps:
        d["version"] = d["version"] or locked.get(d["name"])
    manager = manager or "pip"
    commands = {"add": PYTHON_ADD[manager]}
    if pytest_configured or any(d["name"] == "pytest" for d in deps):
        commands["test"] = PYTHON_TEST[manager]
    return [stack("python", folder, root, manifests, deps, "PyPI", runtime or first_version(read(folder / ".python-version")),
                  manager, commands)]


# --- JavaScript and TypeScript ---------------------------------------------------------------------------------------

JS_LOCKS = {"package-lock.json": "npm", "pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn", "bun.lock": "bun"}


@functools.lru_cache(maxsize=None)
def js_locked(path):
    """name -> installed version from one lockfile."""
    path, text, out = pathlib.Path(path), read(path), {}
    if path.name == "package-lock.json":
        data = load_json(path)
        data = data if isinstance(data, dict) else {}
        for key, entry in (data.get("packages") or {}).items():
            if key.startswith("node_modules/") and key.count("node_modules/") == 1 and isinstance(entry, dict):
                out.setdefault(key[len("node_modules/"):], entry.get("version"))
        for name, entry in (data.get("dependencies") or {}).items():
            if isinstance(entry, dict):
                out.setdefault(name, entry.get("version"))
    elif path.name == "pnpm-lock.yaml":
        for m in re.finditer(r"^[ ]+['\"]?(@?[\w./@-]+?)['\"]?:\n[ ]+specifier: [^\n]+\n[ ]+version: ([^\s(]+)", text, re.M):
            out.setdefault(m.group(1), m.group(2))
    elif path.name == "yarn.lock":
        names = []
        for line in text.splitlines():
            if line and not line.startswith((" ", "#")) and line.rstrip().endswith(":"):
                names = []
                for part in line.rstrip()[:-1].split(","):
                    part = part.strip().strip('"')
                    if part.rfind("@") > 0:
                        names.append(part[:part.rfind("@")])
            elif names:
                m = re.match(r'\s+version:?\s+"?([^"\s]+)"?', line)
                if m:
                    for name in names:
                        out.setdefault(name, m.group(1))
                    names = []
    elif path.name == "bun.lock":
        for m in re.finditer(r'"(@?[^"@\s]+(?:/[^"@\s]+)?)":\s*\["\1@([^"]+)"', text):
            out.setdefault(m.group(1), m.group(2))
    return {k: v for k, v in out.items() if v}


def scan_js(folder, files, dirs, root):
    if "package.json" not in files:
        return []
    data = load_json(folder / "package.json")
    if not isinstance(data, dict) or not any(data.get(k) for k in ("name", "dependencies", "devDependencies", "scripts")):
        return []
    locks = [p for p in (find_up(folder, root, name) for name in JS_LOCKS) if p]
    declared_manager = (data.get("packageManager") or "").split("@")[0]
    if declared_manager in JS_ADD:
        manager = declared_manager
    elif locks:
        manager = JS_LOCKS[locks[0].name]
    else:
        manager = "bun" if {"bun.lockb", "bunfig.toml"} & set(files) else "deno" if {"deno.json", "deno.jsonc"} & set(files) else "npm"
    locked = {}
    for path in locks:
        for name, version in js_locked(str(path)).items():
            locked.setdefault(name, version)
    deps = []
    for section, dev in (("dependencies", False), ("peerDependencies", False), ("optionalDependencies", False), ("devDependencies", True)):
        for name, spec in (data.get(section) or {}).items():
            if isinstance(spec, str):
                deps.append(dep(name, spec, locked.get(name) or exact(spec), dev))
    node = (data.get("engines") or {}).get("node") or first_version(read(folder / ".nvmrc") or read(folder / ".node-version")) \
        or (data.get("volta") or {}).get("node")
    runtime_name = manager if manager in ("bun", "deno") else "node"
    scripts = data.get("scripts") or {}
    commands = {"add": JS_ADD[manager]}
    if "test" in scripts:
        commands["test"] = JS_TEST[manager]
    if "build" in scripts:
        commands["build"] = JS_BUILD[manager]
    language = "typescript" if "tsconfig.json" in files or any(d["name"] == "typescript" for d in deps) else "javascript"
    return [stack(language, folder, root, ["package.json"] + [p.name for p in locks], deps, "npm",
                  node if runtime_name == "node" else None, manager, commands, runtime_name=runtime_name)]


# --- .NET ------------------------------------------------------------------------------------------------------------

def central_versions(folder, root):
    path = find_up(folder, root, "Directory.Packages.props")
    tree = xml_root(path) if path else None
    return {e.get("Include"): e.get("Version") for e in (tree.iter("PackageVersion") if tree is not None else [])
            if e.get("Include") and e.get("Version")}


def build_props_framework(folder, root):
    path = find_up(folder, root, "Directory.Build.props")
    tree = xml_root(path) if path else None
    return next((e.text.strip() for tag in ("TargetFramework", "TargetFrameworks") for e in (tree.iter(tag) if tree is not None else []) if e.text), None)


def scan_dotnet(folder, files, dirs, root):
    out, central = [], central_versions(folder, root)
    for name in [f for f in files if f.endswith((".csproj", ".fsproj"))]:
        tree = xml_root(folder / name)
        if tree is None:
            continue
        framework = next((e.text.strip() for tag in ("TargetFramework", "TargetFrameworks") for e in tree.iter(tag) if e.text), None) \
            or build_props_framework(folder, root)
        deps = []
        for ref in tree.iter("PackageReference"):
            package = ref.get("Include") or ref.get("Update")
            version = ref.get("Version") or (ref.findtext("Version") or "").strip() or central.get(package)
            if package:
                is_test = any(word in package.lower() for word in ("test", "xunit", "nunit", "moq", "coverlet"))
                deps.append(dep(package, version, version if version and re.fullmatch(r"\d[\w.\-+]*", version) else None, is_test))
        platform = []
        if (tree.get("Sdk") or "").endswith(".Web"):
            platform.append("ASP.NET Core")
        if tree.findtext(".//UseMaui") == "true":
            platform.append(".NET MAUI")
        out.append(stack("fsharp" if name.endswith(".fsproj") else "csharp", folder, root, [name], deps, "NuGet", framework,
                         "dotnet", {"test": "dotnet test", "build": "dotnet build", "add": "dotnet add package <name>"},
                         platform=platform))
    return out


# --- Java, Kotlin and Android ----------------------------------------------------------------------------------------

GRADLE_DEP = re.compile(r"""\b(implementation|api|compileOnly|runtimeOnly|testImplementation|testRuntimeOnly|kapt|ksp|
    annotationProcessor|androidTestImplementation|debugImplementation|developmentOnly)\s*\(?\s*(?:platform\(\s*)?
    ["']([\w.\-]+):([\w.\-]+)(?::([^"')\s]+))?["']""", re.X)
GRADLE_PLUGIN = re.compile(r"""\bid\s*\(?\s*["']([\w.\-]+)["']\s*\)?\s*version\s*["']([^"']+)["']|
    \bkotlin\s*\(\s*["'](\w+)["']\s*\)\s*version\s*["']([^"']+)["']""", re.X)
JAVA_VERSION = [r"jvmToolchain\(\s*(\d+)\s*\)", r"JavaLanguageVersion\.of\(\s*(\d+)\s*\)", r"JavaVersion\.VERSION_(\d+)",
                r"sourceCompatibility\s*=?\s*[\"']?(\d+)"]
PLUGIN_COORDS = {"org.springframework.boot": "org.springframework.boot:spring-boot-gradle-plugin",
                 "org.jetbrains.kotlin.jvm": "org.jetbrains.kotlin:kotlin-gradle-plugin",
                 "org.jetbrains.kotlin.android": "org.jetbrains.kotlin:kotlin-gradle-plugin"}


def maven_stack(folder, root):
    tree = xml_root(folder / "pom.xml")
    if tree is None:
        return None
    props = {child.tag: (child.text or "").strip() for block in tree.iter("properties") for child in block}

    def resolve(text):
        return re.sub(r"\$\{([^}]+)\}", lambda m: props.get(m.group(1), m.group(0)), (text or "").strip()) or None
    deps, parent = [], tree.find("parent")
    if parent is not None and parent.findtext("artifactId"):
        version = resolve(parent.findtext("version"))
        deps.append(dep("%s:%s" % (parent.findtext("groupId"), parent.findtext("artifactId")), version, exact(version or "")))
    for d in tree.iter("dependency"):
        group, artifact = d.findtext("groupId"), (d.findtext("artifactId") or "").strip()
        if group and artifact:
            version = resolve(d.findtext("version"))
            deps.append(dep("%s:%s" % (group.strip(), artifact), version, exact(version or ""), d.findtext("scope") == "test"))
    runtime = next((props[k] for k in ("java.version", "maven.compiler.release", "maven.compiler.source", "release") if props.get(k)), None)
    command = "./mvnw" if (folder / "mvnw").exists() else "mvn"
    language = "kotlin" if any("kotlin" in d["name"] for d in deps) else "java"
    return stack(language, folder, root, ["pom.xml"], deps, "Maven", runtime, "maven",
                 {"test": command + " test", "build": command + " package"})


def gradle_catalog(folder, root):
    path = find_up(folder, root, "gradle/libs.versions.toml")
    data = load_toml(path) if path else {}
    versions, libraries, plugins = data.get("versions", {}), {}, {}

    def key(alias):
        return re.sub(r"[._]", "-", alias)

    def version_of(entry):
        version = entry.get("version")
        return versions.get(version.get("ref")) if isinstance(version, dict) else version
    for alias, lib in data.get("libraries", {}).items():
        if isinstance(lib, dict):
            libraries[key(alias)] = (lib.get("module") or "%s:%s" % (lib.get("group"), lib.get("name")), version_of(lib))
    for alias, plugin in data.get("plugins", {}).items():
        if isinstance(plugin, dict):
            plugins[key(alias)] = (plugin.get("id"), version_of(plugin))
    return libraries, plugins


def gradle_stack(folder, root, files):
    names = [f for f in files if f in ("build.gradle", "build.gradle.kts")]
    if not names:
        return None
    libraries, catalog_plugins = gradle_catalog(folder, root)
    deps, plugins, runtime, language, android = [], [], None, "java", {}
    for name in names:
        text = read(folder / name)
        for m in GRADLE_DEP.finditer(text):
            deps.append(dep("%s:%s" % (m.group(2), m.group(3)), m.group(4), exact(m.group(4) or ""), m.group(1).lower().startswith(("test", "androidtest"))))
        for ref in re.findall(r"\blibs\.(?!plugins\.|versions\.|bundles\.)([\w.]+)", text):
            hit = libraries.get(re.sub(r"[._]", "-", ref))
            if hit:
                deps.append(dep(hit[0], hit[1], exact(hit[1] or "")))
        for ref in re.findall(r"\blibs\.plugins\.([\w.]+)", text):
            hit = catalog_plugins.get(re.sub(r"[._]", "-", ref))
            if hit:
                plugins.append(hit)
        for m in GRADLE_PLUGIN.finditer(text):
            plugins.append((m.group(1), m.group(2)) if m.group(1) else ("org.jetbrains.kotlin." + m.group(3), m.group(4)))
        if re.search(r"org\.jetbrains\.kotlin|\bkotlin\(\s*[\"']|id\(\s*[\"']kotlin|apply plugin: ['\"]kotlin", text) \
                or any(plugin_id.startswith("org.jetbrains.kotlin") for plugin_id, _ in plugins):
            language = "kotlin"
        runtime = runtime or next((m.group(1) for pattern in JAVA_VERSION for m in [re.search(pattern, text)] if m), None)
        if re.search(r"com\.android\.(application|library)", text) or any(p[0] in ("com.android.application", "com.android.library") for p in plugins):
            for key in ("compileSdk", "minSdk", "targetSdk"):
                m = re.search(r"\b%s(?:Version)?\s*=?\s*(\d+)" % key, text)
                if m:
                    android[key] = m.group(1)
    for plugin_id, version in plugins:
        if plugin_id in PLUGIN_COORDS:
            deps.append(dep(PLUGIN_COORDS[plugin_id], version, exact(version or "")))
        elif plugin_id in ("com.android.application", "com.android.library") and version:
            android["agp"] = version
    wrapper = re.search(r"gradle-(\d+(?:\.\d+)*)-", read(folder / "gradle" / "wrapper" / "gradle-wrapper.properties"))
    platform = []
    if android:
        platform.append("Android " + ", ".join("%s %s" % (k, android[k]) for k in ("compileSdk", "minSdk", "targetSdk") if k in android))
        if "agp" in android:
            platform[0] += ", AGP " + android["agp"]
    commands = {"test": "./gradlew testDebugUnitTest" if android else "./gradlew test",
                "build": "./gradlew assembleDebug" if android else "./gradlew build"}
    return stack(language, folder, root, names, deps, "Maven", runtime, "gradle" + (" " + wrapper.group(1) if wrapper else ""),
                 commands, platform=platform)


def scan_jvm(folder, files, dirs, root):
    found = [maven_stack(folder, root) if "pom.xml" in files else None, gradle_stack(folder, root, files)]
    return [item for item in found if item]


# --- Go --------------------------------------------------------------------------------------------------------------

def scan_go(folder, files, dirs, root):
    if "go.mod" not in files:
        return []
    text = read(folder / "go.mod")
    version = re.search(r"^go\s+(\d+(?:\.\d+)*)", text, re.M)
    blocks = re.findall(r"^require\s*\((.*?)^\)", text, re.M | re.S) + re.findall(r"^require\s+([^(\n].*)$", text, re.M)
    deps = []
    for block in blocks:
        for line in block.splitlines():
            m = re.match(r"\s*(\S+)\s+(v\S+)(\s*//\s*indirect)?", line)
            if m and not m.group(3):
                deps.append(dep(m.group(1), m.group(2), m.group(2).lstrip("v")))
    return [stack("go", folder, root, ["go.mod"], deps, "Go", version.group(1) if version else None, "go",
                  {"test": "go test ./...", "build": "go build ./...", "add": "go get <module>@latest"})]


# --- Rust ------------------------------------------------------------------------------------------------------------

def scan_rust(folder, files, dirs, root):
    data = load_toml(folder / "Cargo.toml") if "Cargo.toml" in files else {}
    if not data:
        return []
    workspace = data.get("workspace", {})
    if not workspace and folder != root:
        parent = find_up(folder.parent, root, "Cargo.toml")
        workspace = load_toml(parent).get("workspace", {}) if parent else {}
    shared = workspace.get("dependencies", {})
    lock = find_up(folder, root, "Cargo.lock")
    locked = {}
    for entry in load_toml(lock).get("package", []) if lock else []:
        locked.setdefault(entry.get("name"), entry.get("version"))
    deps = []
    for table, dev in ((data.get("dependencies", {}), False), (shared, False), (data.get("dev-dependencies", {}), True),
                       (data.get("build-dependencies", {}), True)):
        for name, spec in table.items():
            if isinstance(spec, dict) and spec.get("workspace"):
                spec = shared.get(name, {})
            declared = spec if isinstance(spec, str) else (spec or {}).get("version")
            if declared is None and isinstance(spec, dict) and ("path" in spec or "git" in spec):
                continue
            deps.append(dep(name, declared, locked.get(name) or (exact(declared) if declared and declared.startswith("=") else None), dev))
    package = data.get("package", {})
    edition = package.get("edition")
    edition = workspace.get("package", {}).get("edition") if isinstance(edition, dict) else edition
    runtime = ("edition %s" % edition) if edition else None
    if isinstance(package.get("rust-version"), str):
        runtime = (runtime + ", " if runtime else "") + "rust " + package["rust-version"]
    return [stack("rust", folder, root, ["Cargo.toml"] + (["Cargo.lock"] if lock else []), deps, "crates.io", runtime, "cargo",
                  {"test": "cargo test", "build": "cargo build", "add": "cargo add <name>"})]


# --- Swift and iOS ---------------------------------------------------------------------------------------------------

def swift_name(url):
    url = re.sub(r"\.git$", "", url.strip())
    url = re.sub(r"^(?:https?|ssh|git)://", "", url)
    return re.sub(r"^git@([^:]+):", r"\1/", url).lower()


def swift_pins(folder, root):
    paths = [find_up(folder, root, "Package.resolved")] + sorted(folder.glob("*.xc*/**/swiftpm/Package.resolved"))
    out = {}
    for path in [p for p in paths if p]:
        data = load_json(path)
        for pin in (data.get("pins") or (data.get("object") or {}).get("pins") or []) if isinstance(data, dict) else []:
            version = (pin.get("state") or {}).get("version")
            if version:
                out.setdefault(swift_name(pin.get("location") or pin.get("repositoryURL") or ""), version)
    return out


def scan_swift(folder, files, dirs, root):
    projects = [d for d in dirs if d.endswith(".xcodeproj")]
    if not ("Package.swift" in files or "Podfile" in files or projects):
        return []
    pins = swift_pins(folder, root)
    deps, manifests, runtime, platform = [], [], None, []
    if "Package.swift" in files:
        text = read(folder / "Package.swift")
        manifests.append("Package.swift")
        tools = re.search(r"swift-tools-version:\s*([\d.]+)", text)
        runtime = tools.group(1) if tools else None
        for m in re.finditer(r"\.package\(\s*url:\s*\"([^\"]+)\"\s*,\s*(?:\.upToNext\w+\(\s*)?(from|exact):\s*\"([^\"]+)\"", text):
            name = swift_name(m.group(1))
            deps.append(dep(name, ("==" if m.group(2) == "exact" else ">=") + m.group(3), pins.get(name) or (m.group(3) if m.group(2) == "exact" else None)))
        found = re.findall(r"\.(iOS|macOS|tvOS|watchOS)\(\s*\.v?([\d_.]+)", text)
        platform = ["%s %s+" % (name, version.replace("_", ".")) for name, version in found]
    for project in projects:
        text = read(folder / project / "project.pbxproj")
        manifests.append(project)
        swift = re.search(r"SWIFT_VERSION = ([\d.]+);", text)
        target = re.search(r"IPHONEOS_DEPLOYMENT_TARGET = ([\d.]+);", text)
        runtime = runtime or (swift.group(1) if swift else None)
        if target and not platform:
            platform = ["iOS %s+" % target.group(1)]
    for name, version in pins.items():
        if not any(d["name"] == name for d in deps):
            deps.append(dep(name, None, version))
    if "Podfile" in files:
        manifests.append("Podfile")
        locked = dict(re.findall(r"^\s+- ([\w./+-]+) \(([\d.]+)\)", read(folder / "Podfile.lock"), re.M))
        for m in re.finditer(r"^\s*pod\s+'([^']+)'(?:\s*,\s*'([^']+)')?", read(folder / "Podfile"), re.M):
            deps.append(dep("pod:" + m.group(1), m.group(2), locked.get(m.group(1))))
    spm = "Package.swift" in files
    commands = {"test": "swift test", "add": "swift package add-dependency <url> --from <version>"} if spm else {}
    return [stack("swift", folder, root, manifests, deps, "SwiftURL", runtime, "swiftpm" if spm else "cocoapods", commands, platform=platform)]


PARSERS = [scan_python, scan_js, scan_dotnet, scan_jvm, scan_go, scan_rust, scan_swift]


# --- detect ----------------------------------------------------------------------------------------------------------

def walk(root):
    todo = [(pathlib.Path(root), 0)]
    while todo:
        folder, depth = todo.pop()
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            continue
        files = [e.name for e in entries if e.is_file()]
        dirs = [e.name for e in entries if e.is_dir(follow_symlinks=False)]
        yield folder, files, dirs
        if depth < MAX_DEPTH:
            todo.extend((folder / d, depth + 1) for d in reversed(dirs) if d not in SKIP and not d.startswith("."))


def detect(project="."):
    root = pathlib.Path(project).resolve()
    found = []
    for folder, files, dirs in walk(root):
        for parser in PARSERS:
            found.extend(parser(folder, files, dirs, root))
    return found


def squash(name):
    """'Next.js' and 'next' compare equal; so do 'spring boot' and 'spring-boot'."""
    return re.sub(r"js$", "", re.sub(r"[^a-z0-9]", "", name.lower()))


def find_dependency(found, name):
    """(stack, dependency) for a library as a person writes it ('react', 'next.js', 'spring boot'): an exact name or last
    segment first, then any name that contains it; a hit that has an exact version wins."""
    wanted = squash(name)
    if not wanted:
        return None
    exact_hits, partial_hits = [], []
    for item in found:
        for d in item["deps"]:
            full = d["name"].lower()
            if wanted in (squash(full), squash(re.split(r"[:/]", full)[-1])):
                exact_hits.append((item, d))
            elif wanted in squash(full):
                partial_hits.append((item, d))
    for hits in (exact_hits, partial_hits):
        if hits:
            return next((h for h in hits if h[1]["version"]), hits[0])
    return None


def key_libraries(item, limit=6):
    """The dependencies worth naming: known frameworks first, then the rest in manifest order; no unknown dev-only ones."""
    patterns = KNOWN.get(item["ecosystem"], [])

    def rank(d):
        name = d["name"].lower()
        for i, pattern in enumerate(patterns):
            if name == pattern or (pattern.endswith("*") and name.startswith(pattern[:-1])):
                return i
        return len(patterns) + (1 if d["dev"] else 0)
    return sorted((d for d in item["deps"] if rank(d) <= len(patterns)), key=rank)[:limit]
