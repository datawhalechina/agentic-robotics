"""按固定版本准备 R1-7A 单臂模型和独立的马克笔场景。"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen

SCENE_REVISION = "e2faf3ec17f589db2139c51b020592a4a05f836b"
MESH_REVISION = "42af0795621533717003885bdcbe1c88266a1ce4"
UNITREE = "https://raw.githubusercontent.com/unitreerobotics"
HERE = Path(__file__).resolve().parent
MODELS = HERE.parents[1] / "experiments" / "models"
MODEL = MODELS / "unitree_r17a"


def verified_file(path, url, expected, download):
    name = path.name
    if path.exists():
        data = path.read_bytes()
    elif download:
        with urlopen(url, timeout=45) as response:
            data = response.read()
    else:
        raise FileNotFoundError(f"缺少 {name}，请先运行 python assets.py")
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"{name} 与固定版本不符，请检查文件来源。")
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return data


def robot_url(name):
    """场景和网格分别固定版本。本地文件名沿用 scene.xml 的相对路径。"""
    if name == "scene.xml":
        return f"{UNITREE}/R1-7A/{SCENE_REVISION}/assets/r1arm/scene.xml"
    mesh = Path(name)
    if mesh.parent != Path("meshes") or mesh.suffix.lower() != ".stl":
        raise ValueError(f"未知的机械臂资产 {name}")
    # unitree_ros 把 Dex1-1 夹爪的外观和碰撞网格放在 G1 目录下。
    folder = "g1_description" if mesh.name.lower().startswith("dex1_") else "r1_7a_description"
    return f"{UNITREE}/unitree_ros/{MESH_REVISION}/robots/{folder}/{name}"


def check(download=False):
    for name, expected in json.loads((HERE / "sha256.json").read_text()).items():
        verified_file(MODEL / name, robot_url(name), expected, download)
    return MODEL


def camera_mesh(download=False):
    """核对上游许可和相机网格。运行仿真时只读本地文件。"""
    source = json.loads((HERE / "camera-source.json").read_text())
    repo = source["repository"].removeprefix("https://github.com/")
    url = f"https://raw.githubusercontent.com/{repo}/{source['revision']}/{source['directory']}/"
    mesh = None
    for name, expected in source["sha256"].items():
        path = MODELS / "realsense" / Path(name).name
        data = verified_file(path, url + name, expected, download)
        if name.endswith(".stl"):
            mesh = data
    if mesh is None:
        raise ValueError("相机清单缺少 STL 网格")
    return mesh


def bracket_mesh(download=False):
    """核对宇树原始 STEP 和本地生成的 STL。只在准备资产时调用 Gmsh。"""
    source = json.loads((HERE / "camera-source.json").read_text())["bracket"]
    step = MODELS / "realsense" / "dex1.step"
    verified_file(step, source["url"], source["sha256"], download)
    mesh = step.with_suffix(".stl")
    receipt = step.with_suffix(".sha256")
    key = source["sha256"] + " " + hashlib.sha256((HERE / "dex1_mount.py").read_bytes()).hexdigest()

    def signature(data):
        return key + " " + hashlib.sha256(data).hexdigest()

    if mesh.exists() and receipt.exists():
        data = mesh.read_bytes()
        if receipt.read_text().strip() == signature(data):
            return data
    if not download:
        raise FileNotFoundError("支架网格缺失或已变更，请重新运行 simulation/unitree-r17a/assets.py")
    from dex1_mount import convert
    with TemporaryDirectory(dir=step.parent) as tmp:
        output = Path(tmp) / mesh.name
        convert(step, output)
        data = output.read_bytes()
        output.replace(mesh)
        receipt.write_text(signature(data) + "\n")
    return data


def valid_markers(root, hashes):
    return all((root / path).is_file() and
               hashlib.sha256((root / path).read_bytes()).hexdigest() == digest
               for path, digest in hashes.items())


def install_markers(source):
    """只安装清单内的运行文件，不在 models 下保留 Git 仓库。"""
    hashes = source["sha256"]
    MODELS.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=MODELS) as tmp:
        checkout = HERE.parents[2] / "simulation-assets"
        if not valid_markers(checkout, hashes):
            checkout = Path(tmp) / "assets"
            revision = source["revision"]
            subprocess.run(["git", "init", "-q", str(checkout)], check=True)
            subprocess.run(["git", "fetch", "-q", "--depth=1", source["repository"], revision],
                           cwd=checkout, check=True)
            subprocess.run(["git", "checkout", "-q", "--detach", revision], cwd=checkout, check=True)
        stage = Path(tmp) / "install"
        for path in hashes:
            target = stage / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(checkout / path, target)
        if not valid_markers(stage, hashes):
            raise ValueError("马克笔资产未通过 SHA-256 校验")
        (stage / "simulation_assets").rename(MODELS / "simulation_assets")


def marker_library(download=False):
    """从 experiments/models 加载经校验的马克笔场景，返回包的父目录。"""
    source = json.loads((HERE / "marker-source.json").read_text())
    package = MODELS / "simulation_assets"
    if not package.exists():
        if not download:
            raise FileNotFoundError(f"缺少 {package}，请先运行 python simulation/unitree-r17a/assets.py")
        install_markers(source)
    if not valid_markers(MODELS, source["sha256"]):
        raise ValueError(f"{package} 未通过 SHA-256 校验，请移走该目录后重新运行 assets.py")
    if str(MODELS) not in sys.path:
        sys.path.insert(0, str(MODELS))
    return MODELS


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--robot-only", action="store_true", help="仅下载机械臂，供长方块实验使用")
    args = parser.parse_args()
    print("模型校验通过", check(download=True))
    if not args.robot_only:
        camera_mesh(download=True)
        bracket_mesh(download=True)
        print("腕部相机和支架校验通过", MODELS / "realsense")
        print("马克笔资产校验通过", marker_library(download=True) / "simulation_assets")
