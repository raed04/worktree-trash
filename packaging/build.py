"""Make the program that needs no Python, for the system this runs on.

    uv run --no-project --with pyinstaller python packaging/build.py     make dist/worktree-trash-SYSTEM-PROCESSOR.zip or .tar.gz
    python packaging/build.py --sums                                     only write dist/SHA256SUMS again

It is a packed folder and not one single file. A single file unpacks itself into the temp folder at every start: that is
slower, also for tab completion, it leaves rubbish when it is killed, and virus scanners dislike programs that do so.
A folder also has room for a second small program without a window, which the daily run on Windows needs.
"""

import glob
import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(HERE)
DIST = os.path.join(TOP, "dist")
SYSTEMS = {"win32": "windows", "darwin": "macos", "linux": "linux"}
PROCESSORS = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}
ABOUT = """VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3F, flags=0, OS=0x40004, fileType=1, subtype=0),
  kids=[
    StringFileInfo([StringTable("040904B0", [
      StringStruct("FileDescription", "worktree-trash: remove finished git worktrees, and bring them back"),
      StringStruct("FileVersion", "{version}"), StringStruct("ProductVersion", "{version}"),
      StringStruct("ProductName", "worktree-trash"), StringStruct("LegalCopyright", "MIT licence")])]),
    VarFileInfo([VarStruct("Translation", [1033, 1200])])])
"""


def version():
    with open(os.path.join(TOP, "src", "worktree_trash", "__init__.py"), encoding="utf-8") as f:
        return re.search(r'__version__ = "(.+?)"', f.read())[1]


def file_name():
    system, processor = SYSTEMS[sys.platform], PROCESSORS[platform.machine().lower()]
    return f"worktree-trash-{system}-{processor}" + (".zip" if system == "windows" else ".tar.gz")


def python_licence():
    for folder in (sys.base_prefix, os.path.dirname(os.__file__)):
        for name in ("LICENSE.txt", "LICENSE"):
            if os.path.isfile(os.path.join(folder, name)):
                return os.path.join(folder, name)
    raise SystemExit("the licence of Python was not found; it must be in the program's folder")


def pack(folder, file):
    """The folder as "worktree-trash/" in one file. Links inside stay links (Mac), and nobody's user name gets in."""
    if file.endswith(".zip"):
        with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for at, _, names in sorted(os.walk(folder)):
                for name in sorted(names):
                    full = os.path.join(at, name)
                    z.write(full, os.path.join("worktree-trash", os.path.relpath(full, folder)))
        return

    def nobody(entry):
        entry.uid = entry.gid = 0
        entry.uname = entry.gname = ""
        return entry

    with tarfile.open(file, "w:gz", compresslevel=9) as t:
        t.add(folder, "worktree-trash", filter=nobody)


def write_sums(folder):
    """What sha256sum would write, for every file that people download."""
    lines = []
    for file in sorted(glob.glob(os.path.join(folder, "worktree-trash-*")) + glob.glob(os.path.join(folder, "install.*"))):
        if file.endswith((".zip", ".gz", ".ps1", ".sh")):
            with open(file, "rb") as f:
                lines.append(f"{hashlib.file_digest(f, 'sha256').hexdigest()}  {os.path.basename(file)}\n")
    with open(os.path.join(folder, "SHA256SUMS"), "w", encoding="ascii", newline="\n") as f:
        f.writelines(lines)
    return lines


def build():
    work = os.path.join(TOP, "build")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(os.path.join(work, "worktree-trash"))
    os.makedirs(DIST, exist_ok=True)
    numbers = tuple([*(int(n) for n in re.findall(r"\d+", version())), 0, 0, 0][:4])
    with open(os.path.join(work, "worktree-trash", "about.txt"), "w", encoding="utf-8") as f:
        f.write(ABOUT.format(version=version(), numbers=numbers))
    made = os.path.join(work, "program")
    command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN", "--distpath", made, "--workpath", work]
    subprocess.run([*command, os.path.join(HERE, "worktree-trash.spec")], check=True)
    folder = os.path.join(made, "worktree-trash")
    shutil.copy(os.path.join(TOP, "LICENSE"), os.path.join(folder, "LICENSE.txt"))
    shutil.copy(python_licence(), os.path.join(folder, "PYTHON-LICENSE.txt"))
    said = subprocess.run(
        [os.path.join(folder, "worktree-trash"), "--version"], capture_output=True, text=True, check=True
    ).stdout
    if said.strip() != f"worktree-trash {version()}":
        raise SystemExit(f"the new program says {said!r}, not version {version()}")
    pack(folder, os.path.join(DIST, file_name()))


if __name__ == "__main__":
    if sys.argv[1:] != ["--sums"]:
        build()
    print(*write_sums(DIST), sep="", end="")
