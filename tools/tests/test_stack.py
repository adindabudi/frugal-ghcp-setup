import contextlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import types
import unittest
import urllib.error

ROOT = pathlib.Path(__file__).resolve().parents[2]
SKILL = ROOT / "optional" / "extras" / ".github" / "skills" / "docs-lookup"
sys.path.insert(0, str(SKILL))
import docs  # noqa: E402
import stack  # noqa: E402
import stack_detect  # noqa: E402

needs_toml = unittest.skipIf(stack_detect.tomllib is None, "TOML manifests need Python 3.11")


def project(files):
    folder = tempfile.TemporaryDirectory()
    for name, text in files.items():
        path = pathlib.Path(folder.name) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return folder


def one(files, language=None):
    with project(files) as folder:
        found = stack_detect.detect(folder)
    matches = [s for s in found if language is None or s["language"] == language]
    assert len(matches) == 1, [s["language"] for s in found]
    return matches[0]


def deps(item):
    return {d["name"]: d for d in item["deps"]}


@needs_toml
class PythonTest(unittest.TestCase):
    def test_pyproject_with_uv_lock_gives_ranges_and_installed_versions(self):
        item = one({
            "pyproject.toml": '[project]\nname="x"\nrequires-python=">=3.12"\ndependencies=["fastapi>=0.110", "pydantic==2.10.3", '
                              '"uvicorn[standard]>=0.30", "typing_extensions"]\n[dependency-groups]\ndev=["pytest>=8"]\n[tool.uv]\n',
            "uv.lock": '[[package]]\nname="fastapi"\nversion="0.115.6"\n[[package]]\nname="pydantic"\nversion="2.10.3"\n'
                       '[[package]]\nname="pytest"\nversion="8.3.4"\n[[package]]\nname="typing-extensions"\nversion="4.12.2"\n'})
        d = deps(item)
        self.assertEqual((item["manager"], item["runtime"], item["ecosystem"]), ("uv", ">=3.12", "PyPI"))
        self.assertEqual((d["fastapi"]["declared"], d["fastapi"]["version"]), (">=0.110", "0.115.6"))
        self.assertEqual(d["pydantic"]["version"], "2.10.3")
        self.assertTrue(d["pytest"]["dev"] and d["pytest"]["version"] == "8.3.4")
        self.assertIn("typing-extensions", d)
        self.assertEqual(item["commands"], {"add": "uv add <name>", "test": "uv run pytest"})

    def test_requirements_txt_pins_comments_markers_and_options(self):
        item = one({"requirements.txt": "Django==5.1.4\nrequests>=2.31  # http\n-r other.txt\n# comment\n"
                                        "flask[async]==3.0.0 ; python_version>\"3.8\"\ngit+https://x/y.git\n"})
        d = deps(item)
        self.assertEqual(sorted(d), ["django", "flask", "requests"])
        self.assertEqual((d["django"]["version"], d["flask"]["version"], d["requests"]["version"]), ("5.1.4", "3.0.0", None))
        self.assertEqual((item["manager"], item["commands"].get("test")), ("pip", None))

    def test_poetry_with_lock(self):
        item = one({
            "pyproject.toml": '[tool.poetry.dependencies]\npython="^3.11"\nfastapi="^0.115.0"\nhttpx={version="0.27.2", extras=["http2"]}\n'
                              '[tool.poetry.group.dev.dependencies]\npytest="^8.0"\n',
            "poetry.lock": '[[package]]\nname="fastapi"\nversion="0.115.6"\n'})
        d = deps(item)
        self.assertEqual((item["manager"], item["runtime"]), ("poetry", "^3.11"))
        self.assertEqual((d["fastapi"]["version"], d["httpx"]["version"]), ("0.115.6", "0.27.2"))
        self.assertTrue(d["pytest"]["dev"])
        self.assertEqual(item["commands"]["test"], "poetry run pytest")

    def test_pipfile_and_its_lock(self):
        item = one({"Pipfile": '[packages]\nflask="*"\nrequests={version="==2.31.0"}\n[dev-packages]\npytest="*"\n',
                    "Pipfile.lock": json.dumps({"default": {"flask": {"version": "==3.0.3"}}, "develop": {"pytest": {"version": "==8.2.0"}}})})
        d = deps(item)
        self.assertEqual((item["manager"], d["flask"]["version"], d["requests"]["version"], d["pytest"]["version"]),
                         ("pipenv", "3.0.3", "2.31.0", "8.2.0"))

    def test_python_version_file_when_nothing_else_says(self):
        self.assertEqual(one({"requirements.txt": "flask==3.0.0\n", ".python-version": "3.12.4\n"})["runtime"], "3.12.4")


class JavaScriptTest(unittest.TestCase):
    PACKAGE = json.dumps({"name": "web", "packageManager": "pnpm@9.12.0", "engines": {"node": ">=20"},
                          "scripts": {"test": "vitest", "build": "vite build"},
                          "dependencies": {"react": "^18.2.0", "@tanstack/react-query": "^5.0.0"},
                          "devDependencies": {"vite": "^5.0.0", "typescript": "~5.6.0"}})

    def test_pnpm_lock_v9_and_typescript(self):
        lock = ("lockfileVersion: '9.0'\nimporters:\n  .:\n    dependencies:\n      '@tanstack/react-query':\n        specifier: ^5.0.0\n"
                "        version: 5.59.0(react@18.3.1)\n      react:\n        specifier: ^18.2.0\n        version: 18.3.1\n"
                "    devDependencies:\n      vite:\n        specifier: ^5.0.0\n        version: 5.4.8(@types/node@22.7.4)\n")
        item = one({"package.json": self.PACKAGE, "pnpm-lock.yaml": lock})
        d = deps(item)
        self.assertEqual((item["language"], item["manager"], item["runtime"], item["runtime_name"]), ("typescript", "pnpm", ">=20", "node"))
        self.assertEqual((d["react"]["version"], d["@tanstack/react-query"]["version"], d["vite"]["version"]), ("18.3.1", "5.59.0", "5.4.8"))
        self.assertEqual(d["react"]["declared"], "^18.2.0")
        self.assertEqual(item["commands"], {"add": "pnpm add <name>", "test": "pnpm test", "build": "pnpm build"})

    def test_package_lock_v3_takes_the_hoisted_copy(self):
        lock = json.dumps({"lockfileVersion": 3, "packages": {"": {}, "node_modules/express": {"version": "4.21.1"},
                                                              "node_modules/express/node_modules/qs": {"version": "6.0.0"}}})
        item = one({"package.json": json.dumps({"name": "api", "dependencies": {"express": "^4.18.0"}}), "package-lock.json": lock})
        self.assertEqual((item["manager"], item["language"], deps(item)["express"]["version"]), ("npm", "javascript", "4.21.1"))

    def test_yarn_classic_and_berry_lockfiles(self):
        classic = 'react@^18.2.0, react@^18.0.0:\n  version "18.3.1"\n  resolved "x"\n\n"@babel/core@^7.0.0":\n  version "7.25.2"\n'
        berry = '"react@npm:^18.2.0":\n  version: 18.3.1\n  resolution: "react@npm:18.3.1"\n\n"@babel/core@npm:^7.0.0":\n  version: 7.25.2\n'
        for lock in (classic, berry):
            item = one({"package.json": json.dumps({"name": "x", "dependencies": {"react": "^18.2.0", "@babel/core": "^7.0.0"}}), "yarn.lock": lock})
            self.assertEqual((item["manager"], deps(item)["react"]["version"], deps(item)["@babel/core"]["version"]), ("yarn", "18.3.1", "7.25.2"))

    def test_bun_lock_and_runtime(self):
        lock = '{\n  "packages": {\n    "hono": ["hono@4.6.5", "", {}, "sha512-x"],\n    "@scope/pkg": ["@scope/pkg@1.2.3", "", {}, "x"],\n  }\n}\n'
        item = one({"package.json": json.dumps({"name": "x", "dependencies": {"hono": "^4.0.0", "@scope/pkg": "^1.0.0"}}), "bun.lock": lock})
        self.assertEqual((item["manager"], item["runtime_name"], deps(item)["hono"]["version"], deps(item)["@scope/pkg"]["version"]),
                         ("bun", "bun", "4.6.5", "1.2.3"))

    def test_workspace_member_uses_the_lockfile_of_the_root(self):
        files = {"package.json": json.dumps({"name": "root", "private": True}),
                 "package-lock.json": json.dumps({"packages": {"node_modules/vue": {"version": "3.5.12"}}}),
                 "apps/web/package.json": json.dumps({"name": "web", "dependencies": {"vue": "^3.4.0"}})}
        with project(files) as folder:
            found = stack_detect.detect(folder)
        web = next(s for s in found if s["path"] == "apps/web")
        self.assertEqual(deps(web)["vue"]["version"], "3.5.12")

    def test_marker_package_json_and_installed_packages_are_ignored(self):
        files = {"package.json": json.dumps({"type": "module"}), "node_modules/left-pad/package.json": json.dumps({"name": "left-pad", "version": "1.0.0"}),
                 "sub/.hidden/package.json": json.dumps({"name": "h"})}
        with project(files) as folder:
            self.assertEqual(stack_detect.detect(folder), [])


class DotnetTest(unittest.TestCase):
    CSPROJ = ('<Project Sdk="Microsoft.NET.Sdk.Web"><PropertyGroup><TargetFramework>net9.0</TargetFramework></PropertyGroup><ItemGroup>'
              '<PackageReference Include="Microsoft.EntityFrameworkCore" Version="9.0.1" />'
              '<PackageReference Include="Serilog"><Version>4.1.0</Version></PackageReference>'
              '<PackageReference Include="Central.Pkg" />'
              '<PackageReference Include="xunit" Version="2.9.2" /></ItemGroup></Project>')

    def test_csproj_with_central_package_management(self):
        central = '<Project><ItemGroup><PackageVersion Include="Central.Pkg" Version="1.4.0" /></ItemGroup></Project>'
        item = one({"src/Api/Api.csproj": self.CSPROJ, "Directory.Packages.props": central})
        d = deps(item)
        self.assertEqual((item["language"], item["runtime"], item["manager"], item["platform"]), ("csharp", "net9.0", "dotnet", ["ASP.NET Core"]))
        self.assertEqual((d["Microsoft.EntityFrameworkCore"]["version"], d["Serilog"]["version"], d["Central.Pkg"]["version"]),
                         ("9.0.1", "4.1.0", "1.4.0"))
        self.assertTrue(d["xunit"]["dev"])

    def test_target_framework_from_directory_build_props(self):
        item = one({"A/A.csproj": '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup /></Project>',
                    "Directory.Build.props": "<Project><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>"})
        self.assertEqual(item["runtime"], "net10.0")


class JvmTest(unittest.TestCase):
    POM = ('<project xmlns="http://maven.apache.org/POM/4.0.0"><parent><groupId>org.springframework.boot</groupId>'
           '<artifactId>spring-boot-starter-parent</artifactId><version>3.4.1</version></parent>'
           '<properties><java.version>21</java.version><jackson.version>2.18.2</jackson.version></properties><dependencies>'
           '<dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-web</artifactId></dependency>'
           '<dependency><groupId>com.fasterxml.jackson.core</groupId><artifactId>jackson-databind</artifactId><version>${jackson.version}</version></dependency>'
           '<dependency><groupId>org.junit.jupiter</groupId><artifactId>junit-jupiter</artifactId><version>5.11.4</version><scope>test</scope></dependency>'
           '</dependencies></project>')

    def test_maven_pom_with_parent_and_properties(self):
        item = one({"pom.xml": self.POM, "mvnw": ""})
        d = deps(item)
        self.assertEqual((item["language"], item["runtime"], item["manager"]), ("java", "21", "maven"))
        self.assertEqual(d["org.springframework.boot:spring-boot-starter-parent"]["version"], "3.4.1")
        self.assertIsNone(d["org.springframework.boot:spring-boot-starter-web"]["version"])
        self.assertEqual(d["com.fasterxml.jackson.core:jackson-databind"]["version"], "2.18.2")
        self.assertTrue(d["org.junit.jupiter:junit-jupiter"]["dev"])
        self.assertEqual(item["commands"], {"test": "./mvnw test", "build": "./mvnw package"})

    @needs_toml
    def test_gradle_kotlin_android_module_with_a_version_catalog(self):
        files = {
            "gradle/libs.versions.toml": '[versions]\nagp="8.7.2"\nkotlin="2.0.21"\ncompose="1.7.5"\n[libraries]\n'
                                         'androidx-compose-ui={module="androidx.compose.ui:ui", version.ref="compose"}\n'
                                         'okhttp={group="com.squareup.okhttp3", name="okhttp", version="4.12.0"}\n[plugins]\n'
                                         'android-application={id="com.android.application", version.ref="agp"}\n'
                                         'kotlin-android={id="org.jetbrains.kotlin.android", version.ref="kotlin"}\n',
            "gradle/wrapper/gradle-wrapper.properties": "distributionUrl=https\\://services.gradle.org/distributions/gradle-8.10-bin.zip\n",
            "app/build.gradle.kts": 'plugins { alias(libs.plugins.android.application)\n alias(libs.plugins.kotlin.android) }\n'
                                    'android { compileSdk = 35\n defaultConfig { minSdk = 26\n targetSdk = 35 } }\n'
                                    'kotlin { jvmToolchain(17) }\ndependencies { implementation(libs.androidx.compose.ui)\n'
                                    ' implementation(libs.okhttp)\n implementation("io.coil-kt:coil:2.7.0")\n testImplementation("junit:junit:4.13.2") }\n'}
        with project(files) as folder:
            found = stack_detect.detect(folder)
        item = next(s for s in found if s["path"] == "app")
        d = deps(item)
        self.assertEqual((item["language"], item["runtime"]), ("kotlin", "17"))
        self.assertEqual(item["platform"], ["Android compileSdk 35, minSdk 26, targetSdk 35, AGP 8.7.2"])
        self.assertEqual((d["androidx.compose.ui:ui"]["version"], d["com.squareup.okhttp3:okhttp"]["version"], d["io.coil-kt:coil"]["version"]),
                         ("1.7.5", "4.12.0", "2.7.0"))
        self.assertTrue(d["junit:junit"]["dev"])
        self.assertEqual(d["org.jetbrains.kotlin:kotlin-gradle-plugin"]["version"], "2.0.21")
        self.assertEqual(item["commands"]["test"], "./gradlew testDebugUnitTest")

    def test_gradle_groovy_spring_boot_plugin(self):
        item = one({"build.gradle": "plugins {\n  id 'java'\n  id 'org.springframework.boot' version '3.3.5'\n}\n"
                                    "sourceCompatibility = '21'\ndependencies {\n  implementation 'org.springframework.boot:spring-boot-starter-web'\n"
                                    "  implementation 'com.google.guava:guava:33.3.1-jre'\n}\n"})
        d = deps(item)
        self.assertEqual((item["language"], item["runtime"]), ("java", "21"))
        self.assertEqual(d["org.springframework.boot:spring-boot-gradle-plugin"]["version"], "3.3.5")
        self.assertEqual(d["com.google.guava:guava"]["version"], "33.3.1-jre")


class GoRustSwiftTest(unittest.TestCase):
    def test_go_mod_ignores_indirect_modules(self):
        item = one({"go.mod": "module x\n\ngo 1.23.0\n\ntoolchain go1.23.4\n\nrequire github.com/gin-gonic/gin v1.10.0\n\n"
                              "require (\n\tgorm.io/gorm v1.25.12\n\tgolang.org/x/net v0.30.0 // indirect\n)\n"})
        d = deps(item)
        self.assertEqual((item["runtime"], sorted(d)), ("1.23.0", ["github.com/gin-gonic/gin", "gorm.io/gorm"]))
        self.assertEqual(d["gorm.io/gorm"]["version"], "1.25.12")

    @needs_toml
    def test_cargo_with_lock_workspace_inheritance_and_path_dependencies(self):
        files = {"Cargo.toml": '[workspace]\nmembers=["crates/api"]\n[workspace.package]\nedition="2021"\n[workspace.dependencies]\ntokio={version="1", features=["full"]}\n',
                 "Cargo.lock": '[[package]]\nname="tokio"\nversion="1.41.0"\n[[package]]\nname="axum"\nversion="0.7.7"\n',
                 "crates/api/Cargo.toml": '[package]\nname="api"\nedition.workspace=true\nrust-version="1.80"\n[dependencies]\ntokio={workspace=true}\n'
                                          'axum="0.7"\nlocal={path="../local"}\n[dev-dependencies]\ntempfile="3"\n'}
        with project(files) as folder:
            found = stack_detect.detect(folder)
        member = next(s for s in found if s["path"] == "crates/api")
        d = deps(member)
        self.assertEqual(member["runtime"], "edition 2021, rust 1.80")
        self.assertEqual((d["tokio"]["version"], d["axum"]["version"], d["axum"]["declared"]), ("1.41.0", "0.7.7", "0.7"))
        self.assertNotIn("local", d)
        self.assertTrue(d["tempfile"]["dev"] and d["tempfile"]["version"] is None)

    def test_swift_package_with_resolved_pins_and_platform(self):
        resolved = json.dumps({"version": 2, "pins": [{"identity": "swift-nio", "location": "https://github.com/apple/swift-nio.git", "state": {"version": "2.77.0"}},
                                                      {"identity": "x", "location": "git@github.com:Org/Other.git", "state": {"version": "1.0.1"}}]})
        item = one({"Package.swift": '// swift-tools-version: 5.9\nimport PackageDescription\nlet package = Package(name: "x", platforms: [.iOS(.v16)],\n'
                                     'dependencies: [.package(url: "https://github.com/apple/swift-nio.git", from: "2.60.0"),\n'
                                     '.package(url: "git@github.com:Org/Other.git", exact: "1.0.1")])\n',
                    "Package.resolved": resolved})
        d = deps(item)
        self.assertEqual((item["language"], item["runtime"], item["platform"], item["manager"]), ("swift", "5.9", ["iOS 16+"], "swiftpm"))
        self.assertEqual((d["github.com/apple/swift-nio"]["version"], d["github.com/org/other"]["version"]), ("2.77.0", "1.0.1"))
        self.assertEqual(item["commands"]["test"], "swift test")

    def test_xcode_project_and_podfile(self):
        files = {"App.xcodeproj/project.pbxproj": "SWIFT_VERSION = 5.0;\nIPHONEOS_DEPLOYMENT_TARGET = 16.4;\n",
                 "Podfile": "platform :ios, '16.0'\npod 'Alamofire', '~> 5.8'\npod 'Kingfisher'\n",
                 "Podfile.lock": "PODS:\n  - Alamofire (5.8.1)\n  - Kingfisher (7.12.0)\n"}
        item = one(files, "swift")
        d = deps(item)
        self.assertEqual((item["runtime"], item["platform"], item["manager"]), ("5.0", ["iOS 16.4+"], "cocoapods"))
        self.assertEqual((d["pod:Alamofire"]["version"], d["pod:Alamofire"]["declared"], d["pod:Kingfisher"]["version"]), ("5.8.1", "~> 5.8", "7.12.0"))


@needs_toml
class FindAndNoteTest(unittest.TestCase):
    def setUp(self):
        self.files = {
            "api/pyproject.toml": '[project]\nrequires-python=">=3.12"\ndependencies=["fastapi==0.115.6", "sqlalchemy==2.0.36"]\n[tool.pytest.ini_options]\n',
            "web/package.json": json.dumps({"name": "web", "dependencies": {"react": "18.3.1"}, "devDependencies": {"typescript": "5.6.3"},
                                            "scripts": {"test": "vitest"}}),
            "web/package-lock.json": "{}"}

    def test_find_dependency_by_the_name_a_person_writes(self):
        with project(self.files) as folder:
            found = stack_detect.detect(folder)
        self.assertEqual(stack_detect.find_dependency(found, "React")[1]["version"], "18.3.1")
        self.assertEqual(stack_detect.find_dependency(found, "fastapi")[0]["language"], "python")
        self.assertIsNone(stack_detect.find_dependency(found, "left-pad"))
        maven = one({"pom.xml": JvmTest.POM})
        hit = stack_detect.find_dependency([maven], "spring boot")
        self.assertEqual(hit[1]["name"], "org.springframework.boot:spring-boot-starter-parent")

    def test_note_names_versions_and_commands(self):
        with project(self.files) as folder:
            text = stack.note(stack_detect.detect(folder), budget=2000)
        self.assertIn("- Python >=3.12 (api/) with pip: fastapi 0.115.6, sqlalchemy 2.0.36. Test `python -m pytest`", text)
        self.assertIn("- TypeScript on node (web/) with npm: react 18.3.1, typescript 5.6.3. Test `npm test`. Add `npm install <name>`", text)
        self.assertIn("never from memory", text)
        self.assertIn("docs.py project", text)

    def test_note_is_short_by_default(self):
        with project(self.files) as folder:
            text = stack.note(stack_detect.detect(folder))
        self.assertLessEqual(len(text), 600)
        self.assertEqual(len([line for line in text.splitlines() if line.startswith("- ")]), 2)

    def test_note_is_trimmed_to_its_budget(self):
        many = [{"language": lang, "path": "packages/" + "x" * 30 + str(i), "runtime": "1", "manager": "m", "ecosystem": "npm", "files": [],
                 "deps": [stack_detect.dep("library-number-%d" % n, "^1", "1.%d.0" % n) for n in range(12)], "commands": {"test": "t", "add": "a"},
                 "platform": []} for i, lang in enumerate(["python", "java", "go", "rust", "swift", "csharp"])]
        text = stack.note(many)
        self.assertLessEqual(len(text), 800)
        self.assertEqual(len([line for line in text.splitlines() if line.startswith("- ")]), 6)
        self.assertGreater(len(stack.note(many, budget=5000)), len(text))

    def test_write_note_is_idempotent_and_leaves_alone_when_nothing_is_found(self):
        with project(self.files) as folder:
            found = stack_detect.detect(folder)
            self.assertIs(stack.write_note(folder, found), True)
            self.assertIs(stack.write_note(folder, found), False)
            text = (pathlib.Path(folder) / stack.NOTE_PATH).read_text(encoding="utf-8")
        self.assertTrue(text.startswith('---\napplyTo: "**"\n---\n' + stack.START))
        self.assertNotIn("\r", text)
        with project({"readme.md": "x"}) as folder:
            self.assertIsNone(stack.write_note(folder, stack_detect.detect(folder)))
            self.assertFalse((pathlib.Path(folder) / stack.NOTE_PATH).exists())


class FakeRegistry:
    """Answers registry and osv.dev requests from a table of url -> payload and remembers what was asked."""
    def __init__(self, table):
        self.table, self.asked = table, []

    def __call__(self, url, data=None, headers=None, timeout=15):
        self.asked.append(url)
        for prefix, payload in self.table.items():
            if url.startswith(prefix):
                if isinstance(payload, Exception):
                    raise payload
                return payload(url, data) if callable(payload) else payload
        raise AssertionError("unexpected request " + url)


class FakeManager:
    """Stands in for subprocess.run: answers by the tool's file name (an exit code and stdout, or an exception) and remembers
    every command with its folder. A tool without an answer behaves like a tool that is not installed."""
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, command, cwd=None, **kwargs):
        self.calls.append((command, cwd))
        answer = self.answers.get(pathlib.Path(command[0]).name)
        if answer is None:
            raise FileNotFoundError(command[0])
        if isinstance(answer, Exception):
            raise answer
        code, out = answer(command) if callable(answer) else answer
        return types.SimpleNamespace(returncode=code, stdout=out)


BLOCKED = urllib.error.URLError("[SSL: SSLV3_ALERT_HANDSHAKE_FAILURE] sslv3 alert handshake failure (_ssl.c:1010)")


class VersionsTest(unittest.TestCase):
    def setUp(self):
        self.original, self.which, self.run = stack.FETCH, stack.WHICH, stack.RUN
        stack.WHICH = lambda tool: "/usr/bin/" + tool
        stack.RUN = FakeManager({})

    def tearDown(self):
        stack.FETCH, stack.WHICH, stack.RUN = self.original, self.which, self.run

    def test_each_registry_is_asked_the_right_way_and_gives_the_latest_stable_version(self):
        fake = stack.FETCH = FakeRegistry({
            "https://registry.npmjs.org/@scope%2Fpkg/latest": json.dumps({"version": "2.0.0"}),
            "https://pypi.org/pypi/fastapi/json": json.dumps({"info": {"version": "0.121.0"}}),
            "https://crates.io/api/v1/crates/tokio": json.dumps({"crate": {"max_stable_version": "1.48.0", "newest_version": "2.0.0-alpha"}}),
            "https://api.nuget.org/v3-flatcontainer/serilog.aspnetcore/index.json": json.dumps({"versions": ["8.0.0", "9.0.0", "10.0.0-rc.1"]}),
            "https://proxy.golang.org/github.com/!burnt!sushi/toml/@latest": json.dumps({"Version": "v1.5.0"}),
            "https://repo1.maven.org/maven2/org/springframework/boot/spring-boot-starter-parent/maven-metadata.xml":
                "<metadata><versioning><versions><version>3.4.1</version><version>4.0.0</version><version>4.1.0-M1</version>"
                "<version>3.5.7</version></versions></versioning></metadata>"})
        self.assertEqual(stack.latest_version("npm", "@scope/pkg"), "2.0.0")
        self.assertEqual(stack.latest_version("PyPI", "fastapi"), "0.121.0")
        self.assertEqual(stack.latest_version("crates.io", "tokio"), "1.48.0")
        self.assertEqual(stack.latest_version("NuGet", "Serilog.AspNetCore"), "9.0.0")
        self.assertEqual(stack.latest_version("Go", "github.com/BurntSushi/toml"), "1.5.0")
        self.assertEqual(stack.latest_version("Maven", "org.springframework.boot:spring-boot-starter-parent"), "4.0.0")
        self.assertEqual(stack.latest_version("SwiftURL", "github.com/apple/swift-nio"), None)
        self.assertEqual(len(fake.asked), 6)

    def test_behind_names_how_far(self):
        self.assertEqual([stack.behind("1.2.3", v) for v in ("1.2.3", "1.2.9", "1.4.0", "2.0.0", "1.2.0")],
                         ["current", "patch", "minor", "major", "current"])
        self.assertEqual(stack.behind(None, "1.0.0"), "unknown")

    def test_latest_report_is_sorted_by_how_far_behind_and_survives_a_failing_registry(self):
        found = [stack_detect.stack("python", "/p", "/p", ["r"], [stack_detect.dep("fastapi", "==0.100.0", "0.100.0"),
                                                                 stack_detect.dep("httpx", ">=0.27", None),
                                                                 stack_detect.dep("flask", "==3.0.0", "3.0.0"),
                                                                 stack_detect.dep("broken", "==1.0", "1.0")], "PyPI")]
        stack.FETCH = FakeRegistry({"https://pypi.org/pypi/fastapi/": json.dumps({"info": {"version": "0.121.0"}}),
                                    "https://pypi.org/pypi/httpx/": json.dumps({"info": {"version": "0.27.5"}}),
                                    "https://pypi.org/pypi/flask/": json.dumps({"info": {"version": "3.0.0"}}),
                                    "https://pypi.org/pypi/broken/": OSError("down")})
        rows = stack.latest(found)
        self.assertEqual([(r["name"], r["behind"]) for r in rows],
                         [("fastapi", "minor"), ("httpx", "patch"), ("broken", "error"), ("flask", "current")])
        self.assertIn("minor", stack.show_latest(rows))
        self.assertEqual([command[-1] for command, _ in stack.RUN.calls], ["broken"])

    def test_a_blocked_registry_is_replaced_by_the_package_manager_the_project_uses(self):
        stack.FETCH = FakeRegistry({"https://registry.npmjs.org/": BLOCKED, "https://pypi.org/": BLOCKED,
                                    "https://api.nuget.org/": BLOCKED, "https://proxy.golang.org/": BLOCKED})
        manager = stack.RUN = FakeManager({
            "npm": (0, "4.17.21\n"),
            "pip": (0, "requests (2.34.2)\nAvailable versions: 3.0.0rc1, 2.34.2, 2.34.1\n"),
            "dotnet": (0, 'Welcome to .NET\n{"version": 2, "problems": [], "searchResult": [{"sourceName": "feed", "packages": '
                          '[{"id": "Serilog", "version": "4.0.0-beta1"}, {"id": "Serilog", "version": "3.1.1"}, {"id": "Serilog", "version": "4.2.0"}]}]}'),
            "go": (0, '{"Path": "github.com/x/y", "Version": "v1.12.0"}')})
        for ecosystem, name, newest in [("npm", "lodash", "4.17.21"), ("PyPI", "requests", "2.34.2"),
                                        ("NuGet", "Serilog", "4.2.0"), ("Go", "github.com/x/y", "1.12.0")]:
            self.assertEqual(stack.from_package_manager(ecosystem, name, "/p"), newest, ecosystem)
        self.assertEqual([command for command, _ in manager.calls], [
            ["/usr/bin/npm", "view", "lodash", "version"],
            ["/usr/bin/pip", "index", "versions", "requests"],
            ["/usr/bin/dotnet", "package", "search", "Serilog", "--exact-match", "--format", "json"],
            ["/usr/bin/go", "list", "-m", "-json", "github.com/x/y@latest"]])

    def test_pip_is_run_as_a_module_of_this_python_when_there_is_no_pip_command(self):
        stack.WHICH = lambda tool: None
        self.assertEqual(stack.manager_command("PyPI", "requests"), [sys.executable, "-m", "pip", "index", "versions", "requests"])
        self.assertIsNone(stack.manager_command("npm", "lodash"))

    def test_report_says_where_each_version_came_from_and_why_a_lookup_failed(self):
        found = [stack_detect.stack("typescript", "/p/web", "/p", ["package.json"],
                                    [stack_detect.dep("lodash", "4.17.15", "4.17.15"), stack_detect.dep("react", "18.3.1", "18.3.1")], "npm")]
        stack.FETCH = FakeRegistry({"https://registry.npmjs.org/": BLOCKED})
        manager = stack.RUN = FakeManager({"npm": lambda command: (0, "4.17.21\n") if command[2] == "lodash" else (1, "")})
        rows = {r["name"]: r for r in stack.latest(found, root="/proj")}
        self.assertEqual((rows["lodash"]["latest"], rows["lodash"]["via"], rows["lodash"]["behind"]), ("4.17.21", "package manager", "patch"))
        self.assertEqual((rows["react"]["latest"], rows["react"]["via"], rows["react"]["behind"]), (None, None, "error"))
        self.assertIn("handshake failure", rows["react"]["error"])
        self.assertTrue(manager.calls)
        for _, where in manager.calls:  # never in the project, whose .npmrc or global.json could steer the lookup
            self.assertNotIn(pathlib.Path("/proj"), [pathlib.Path(where), *pathlib.Path(where).parents])
        text = stack.show_latest(list(rows.values()))
        self.assertIn("came from `npm view`", text)
        self.assertIn("1 of 2 lookups failed, for example react: URLError", text)

    def test_a_dependency_name_that_could_be_an_option_or_shell_syntax_never_reaches_a_command_line(self):
        manager = stack.RUN = FakeManager({"npm": (0, "1.0.0\n"), "pip": (0, "x (1.0.0)\nAvailable versions: 1.0.0\n"),
                                           "dotnet": (0, "{}"), "go": (0, "{}")})
        for ecosystem, name in [("npm", "--registry=https://evil.example"), ("npm", "-g"), ("npm", "a&calc"), ("npm", "a b"), ("npm", "$(x)"),
                                ("npm", "a\nb"), ("npm", "@scope/"), ("PyPI", "--index-url=https://evil.example"), ("PyPI", "x;y"),
                                ("NuGet", "-x"), ("NuGet", "a|b"), ("Go", "-modfile=x"), ("Go", "a%b"), ("Maven", "g:a"), ("crates.io", "serde")]:
            self.assertIsNone(stack.from_package_manager(ecosystem, name, "/p"), (ecosystem, name))
        self.assertEqual(manager.calls, [])
        self.assertEqual(stack.from_package_manager("npm", "@scope/pkg", "/p"), "1.0.0")
        self.assertEqual(stack.from_package_manager("Go", "github.com/Burnt-Sushi/toml", "/p"), None)
        self.assertEqual(len(manager.calls), 2)

    def test_a_package_manager_that_is_missing_fails_hangs_or_talks_nonsense_leaves_an_error_row(self):
        found = [stack_detect.stack("typescript", "/p", "/p", ["package.json"], [stack_detect.dep("lodash", "4.17.15", "4.17.15")], "npm")]
        stack.FETCH = FakeRegistry({"https://registry.npmjs.org/": BLOCKED})
        for answers in ({}, {"npm": (1, "")}, {"npm": subprocess.TimeoutExpired("npm", 45)}, {"npm": (0, "not a version\n")},
                        {"npm": (0, "")}, {"npm": PermissionError("denied")}):
            stack.RUN = FakeManager(answers)
            row = stack.latest(found)[0]
            self.assertEqual((row["behind"], row["latest"], row["via"]), ("error", None, None), answers)
            self.assertIn("URLError", row["error"])

    def test_the_package_manager_is_not_asked_when_the_registry_answers_or_has_no_answer_to_give(self):
        found = [stack_detect.stack("typescript", "/p", "/p", ["package.json"], [stack_detect.dep("lodash", "4.17.15", "4.17.15")], "npm"),
                 stack_detect.stack("swift", "/p/ios", "/p", ["Package.swift"], [stack_detect.dep("Alamofire", "5.0.0", "5.0.0")], "SwiftURL")]
        stack.FETCH = FakeRegistry({"https://registry.npmjs.org/": json.dumps({"version": "4.17.21"})})
        rows = {r["name"]: r for r in stack.latest(found)}
        self.assertEqual((rows["lodash"]["via"], rows["lodash"]["error"]), ("registry", None))
        self.assertEqual((rows["Alamofire"]["behind"], rows["Alamofire"]["via"]), ("unsupported", None))
        self.assertEqual(stack.RUN.calls, [])

    def test_latest_command_runs_the_package_manager_outside_the_project_folder(self):
        with project({"web/package.json": json.dumps({"dependencies": {"lodash": "4.17.15"}})}) as folder, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            stack.FETCH = FakeRegistry({"https://registry.npmjs.org/": BLOCKED})
            manager = stack.RUN = FakeManager({"npm": (0, "4.17.21\n")})
            self.assertEqual(stack.main(["latest", "--project", folder]), 0)
            self.assertTrue(manager.calls)
            for _, where in manager.calls:
                self.assertNotIn(pathlib.Path(folder).resolve(), [pathlib.Path(where).resolve(), *pathlib.Path(where).resolve().parents])
        self.assertIn("4.17.21", out.getvalue())

    def test_limit_bounds_how_many_dependencies_are_looked_up(self):
        files = {"package.json": json.dumps({"dependencies": {"lodash": "4.17.15", "react": "18.3.1", "vite": "5.4.8"}})}
        with project(files) as folder, contextlib.redirect_stdout(io.StringIO()):
            stack.FETCH = FakeRegistry({"https://registry.npmjs.org/": json.dumps({"version": "9.9.9"})})
            self.assertEqual(stack.main(["latest", "--project", folder, "--limit", "2"]), 0)
            self.assertEqual(len(stack.FETCH.asked), 2)

    def test_audit_reports_advisories_with_fixed_versions_and_lists_what_it_could_not_check(self):
        found = [stack_detect.stack("python", "/p", "/p", ["r"], [stack_detect.dep("django", "==3.0", "3.0"), stack_detect.dep("flask", "==3.0.0", "3.0.0"),
                                                                 stack_detect.dep("requests", ">=2", None)], "PyPI")]

        def batch(url, data):
            queries = json.loads(data)["queries"]
            self.assertEqual([q["package"]["name"] for q in queries], ["django", "flask"])
            self.assertEqual(queries[0], {"package": {"name": "django", "ecosystem": "PyPI"}, "version": "3.0"})
            return json.dumps({"results": [{"vulns": [{"id": "GHSA-1"}, {"id": "GHSA-2"}]}, {}]})
        details = {"GHSA-1": {"summary": "SQL injection", "database_specific": {"severity": "CRITICAL"},
                              "affected": [{"package": {"name": "django"},
                                            "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "2.2.11"}, {"introduced": "3.0"}, {"fixed": "3.0.4"}]},
                                                       {"type": "GIT", "events": [{"fixed": "9d34ad0e"}]}]}]},
                   "GHSA-2": {"summary": "minor thing", "database_specific": {"severity": "LOW"}, "affected": []}}
        stack.FETCH = FakeRegistry({"https://api.osv.dev/v1/querybatch": batch,
                                    "https://api.osv.dev/v1/vulns/": lambda url, data: json.dumps(details[url.rsplit("/", 1)[1]])})
        report = stack.audit(found)
        self.assertEqual(report["not_checked"], ["requests"])
        hit = report["vulnerable"][0]
        self.assertEqual((hit["name"], hit["version"]), ("django", "3.0"))
        self.assertEqual([(a["id"], a["severity"], a["fixed"]) for a in hit["advisories"]],
                         [("GHSA-1", "CRITICAL", ["3.0.4"]), ("GHSA-2", "LOW", [])])
        text = stack.show_audit(report)
        self.assertIn("fixed in 3.0.4", text)
        self.assertIn("not checked", text)

    def test_advisories_are_listed_worst_first_and_packages_too(self):
        found = [stack_detect.stack("python", "/p", "/p", ["r"], [stack_detect.dep("a", "==1.0", "1.0"), stack_detect.dep("b", "==1.0", "1.0")], "PyPI")]
        stack.FETCH = FakeRegistry({
            "https://api.osv.dev/v1/querybatch": json.dumps({"results": [{"vulns": [{"id": "A-LOW"}, {"id": "A-HIGH"}]}, {"vulns": [{"id": "B-CRIT"}]}]}),
            "https://api.osv.dev/v1/vulns/": lambda url, data: json.dumps({"database_specific": {"severity": {"A-LOW": "LOW", "A-HIGH": "HIGH", "B-CRIT": "CRITICAL"}[url.rsplit("/", 1)[1]]}})})
        report = stack.audit(found)
        self.assertEqual([h["name"] for h in report["vulnerable"]], ["b", "a"])
        self.assertEqual([a["id"] for a in report["vulnerable"][1]["advisories"]], ["A-HIGH", "A-LOW"])

    def test_audit_command_exits_1_only_when_something_is_vulnerable(self):
        quiet = contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())
        with project({"requirements.txt": "django==3.0\n"}) as folder, quiet[0], quiet[1]:
            stack.FETCH = FakeRegistry({"https://api.osv.dev/v1/querybatch": json.dumps({"results": [{"vulns": [{"id": "X"}]}]}),
                                        "https://api.osv.dev/v1/vulns/": json.dumps({"summary": "s"})})
            self.assertEqual(stack.main(["audit", "--project", folder]), 1)
            stack.FETCH = FakeRegistry({"https://api.osv.dev/v1/querybatch": json.dumps({"results": [{}]})})
            self.assertEqual(stack.main(["audit", "--project", folder]), 0)
            stack.FETCH = FakeRegistry({"https://api.osv.dev/v1/querybatch": OSError("offline")})
            self.assertEqual(stack.main(["audit", "--project", folder]), 2)


NEXT = {"id": "/vercel/next.js", "title": "Next.js", "trustScore": 10,
        "versions": ["v14.3.0-canary.87", "v13.5.11", "v15.1.8", "v15.4.0-canary.82", "v12.3.7"]}
SPRING = [{"id": "/websites/spring_io_spring-boot", "versions": [], "trustScore": 10},
          {"id": "/websites/spring_io_spring-boot_3_4", "versions": [], "trustScore": 10},
          {"id": "/websites/spring_io_spring-boot_4_0-snapshot", "versions": [], "trustScore": 10}]


class DocsTest(unittest.TestCase):
    def test_picks_the_tag_that_fits_and_prefers_a_release_over_a_prerelease(self):
        pick = docs.pick_library([NEXT], "15.1.3")
        self.assertEqual((pick["id"], pick["match"], pick["tag"], pick["base"]), ("/vercel/next.js/v15.1.8", "same major.minor", "v15.1.8", "/vercel/next.js"))
        pydantic = {"id": "/pydantic/pydantic", "trustScore": 9.6, "versions": ["v2.9.2", "v1.10.18", "v2.10.6", "v2.11.0"]}
        self.assertEqual(docs.pick_library([pydantic], "2.10.3")["id"], "/pydantic/pydantic/v2.10.6")
        react = {"id": "/react/react", "versions": ["v19.2.7", "v18.2.0", "v18.3.1"]}
        self.assertEqual((docs.pick_library([react], "18.3.1")["id"], docs.pick_library([react], "18.3.1")["match"]), ("/react/react/v18.3.1", "exact"))
        both = {"id": "/vercel/next.js", "versions": ["v15.4.0-canary.82", "v15.4.1"]}
        self.assertEqual(docs.pick_library([both], "15.4.2")["id"], "/vercel/next.js/v15.4.1")

    def test_same_major_is_better_than_the_latest_of_another_major(self):
        pick = docs.pick_library([{"id": "/react/react", "versions": ["v19.2.7", "v18.2.0"]}], "18.3.1")
        self.assertEqual((pick["id"], pick["match"]), ("/react/react/v18.2.0", "same major"))

    def test_branch_tags_are_not_used_as_versions(self):
        pick = docs.pick_library([{"id": "/reactjs/react.dev", "versions": ["__branch__v18"], "title": "React"}], "18.3.1")
        self.assertEqual((pick["id"], pick["match"]), ("/reactjs/react.dev", "latest-only"))

    def test_picks_a_library_whose_id_carries_the_version(self):
        pick = docs.pick_library(SPRING, "3.4.1")
        self.assertEqual((pick["id"], pick["match"]), ("/websites/spring_io_spring-boot_3_4", "same major.minor"))

    def test_falls_back_to_the_top_result_and_says_so(self):
        pick = docs.pick_library([{"id": "/websites/fastapi_tiangolo", "versions": [], "title": "FastAPI"}], "0.115.6")
        self.assertEqual((pick["id"], pick["match"], pick["tag"]), ("/websites/fastapi_tiangolo", "latest-only", None))
        self.assertIsNone(docs.pick_library([], "1.0"))
        self.assertEqual(docs.pick_library([NEXT], None)["match"], "latest-only")

    def run_project_docs(self, files, library, answers):
        calls = []

        def fake_http(url, data=None, headers=None, timeout=60):
            calls.append(url)
            answer = answers(url)
            if isinstance(answer, Exception):
                raise answer
            return answer
        original, docs.http = docs.http, fake_http
        try:
            with project(files) as folder:
                return docs.project_docs(library, "dependency with yield", 1500, folder), calls
        finally:
            docs.http = original

    def test_project_docs_reads_the_pinned_version_and_reports_what_it_chose(self):
        text, calls = self.run_project_docs(
            {"requirements.txt": "fastapi==0.115.6\n"}, "fastapi",
            lambda url: json.dumps({"results": [{"id": "/websites/fastapi_tiangolo", "versions": [], "title": "FastAPI"}]}) if "/libs/search" in url else "DOCS BODY")
        self.assertIn("# Context7 /websites/fastapi_tiangolo (latest-only; this project: fastapi 0.115.6)", text)
        self.assertIn("check what changed since 0.115.6", text)
        self.assertTrue(text.endswith("DOCS BODY"))
        self.assertIn("libraryId=%2Fwebsites%2Ffastapi_tiangolo", calls[1])

    def test_a_version_tag_without_matching_docs_falls_back_to_the_library(self):
        missing = urllib.error.HTTPError("u", 404, "Not Found", {}, None)

        def answers(url):
            if "/libs/search" in url:
                return json.dumps({"results": [NEXT]})
            return missing if "v15.1.8" in url else "CURRENT DOCS"
        text, calls = self.run_project_docs({"package.json": json.dumps({"name": "x", "dependencies": {"next": "15.1.3"}})}, "next.js", answers)
        self.assertIn("# Context7 /vercel/next.js (no docs for tag v15.1.8 matched this question", text)
        self.assertTrue(text.endswith("CURRENT DOCS"))
        self.assertEqual(len(calls), 3)


if __name__ == "__main__":
    unittest.main()
