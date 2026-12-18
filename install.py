"""Check an unpacked release or install this skill without modifying shared instructions."""
import argparse
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
NAME = "rusp-base"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify():
    expected = {}
    manifest = ROOT / "SHA256SUMS"
    if manifest.is_symlink():
        raise ValueError("Нужен обычный файл списка контрольных сумм")
    for line in manifest.read_text(encoding="utf-8").splitlines():
        sha, name = line.split("  ", 1)
        path = ROOT / name
        if not (re.fullmatch("[0-9a-f]{64}",sha) and name not in expected
                and PurePosixPath(name).as_posix() == name and not PurePosixPath(name).is_absolute() and not set(("..",".")).intersection(path.parts)
                and not (set(name) & set("\\:")) and path.resolve() == path
                and path.is_relative_to(ROOT) and path.is_file() and digest(path) == sha):
            raise ValueError(f"Контрольная сумма или путь не совпали — {name}")
        expected[name] = sha
    for name in ("README.md", "LICENSE", "NOTICE.md", "install.py", "skills/rusp-base/SKILL.md",
                 "skills/rusp-base/scripts/check.py","skills/rusp-base/scripts/research.py"):
        if name not in expected:
            raise ValueError("Нет записи " + name)
    folder=ROOT / "skills" / NAME
    if any(p.resolve()!=p or (p.is_file() and p.relative_to(ROOT).as_posix() not in expected)
           for p in folder.rglob("*") if "__pycache__" not in p.parts):
        raise ValueError("Обнаружены посторонние файлы в папке навыка. Распакуйте архив заново.")
    print("Контрольные суммы совпали. Проверено файлов", len(expected))
    return {p.split("/",2)[2]:v for p,v in expected.items() if p.startswith("skills/"+NAME+"/")}


def install(files):
    personal = Path.home() / ".agents" / "skills"
    previous = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "skills"
    identical = None
    for folder in dict.fromkeys((personal,previous, Path.home() / ".codex" / "skills")):
        legacy = folder / "russian-architecture"
        if (legacy / "SKILL.md").is_file():
            raise ValueError(f"Найден прежний навык {legacy}. Сохраните его вне активных навыков перед установкой.")
        target = folder / NAME
        if target.exists() or target.is_symlink():
            if (target.is_dir() and not target.is_symlink()
                    and {p.relative_to(target).as_posix():digest(p) for p in target.rglob("*")
                         if p.is_file() and "__pycache__" not in p.parts} == files):
                identical = target
                continue
            raise ValueError(f"Уже есть другая копия {target}. Сохраните её вне каталога активных навыков.")
    if identical is not None:
        print("Уже установлена эта версия.", identical)
        return
    personal.mkdir(parents=True,exist_ok=True)
    target=personal / NAME
    with tempfile.TemporaryDirectory(dir=personal.parent) as temp:
        stage=Path(temp) / NAME
        for rel,checksum in files.items():
            dest=stage / rel
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(ROOT/"skills"/NAME/rel, dest)
            if digest(dest)!=checksum:
                raise ValueError("Ошибка копирования "+rel)
        if target.exists() or target.is_symlink():
            raise ValueError("Папка уже занята")
        stage.rename(target)
    print("Установлен RUSP_base.",target)
    print("Откройте новый диалог Codex и вызовите $rusp-base. Общие инструкции остались без изменений.")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    args=cli.add_mutually_exclusive_group()
    args.add_argument("--check", action="store_true",help="Проверить файлы без установки")
    args.add_argument("--install", action="store_true",help="Проверить и установить личный навык Codex")
    opts=cli.parse_args()
    if sys.version_info<(3,10):
        cli.error("Требуется Python 3.10 или новее")
    try:
        files=verify()
        if opts.install:
            install(files)
    except (OSError,ValueError) as exc:
        cli.error(str(exc))
