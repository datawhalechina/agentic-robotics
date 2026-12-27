"""宇树 Dex1-1 支架的课程装配。STEP 坐标用毫米，Link7 坐标用米。"""
from math import cos, radians, sin

import numpy as np

# 根据两只通孔的轴线与背板贴合面确定相机姿态。
X = np.array([1., 0., 0.])
Y = np.array([0., np.sqrt(.75), .5])
Z = np.array([0., -.5, np.sqrt(.75)])
CENTER = Y * 65.1051177665151 - Z * 26.33012701892219
# 抱箍中心和绕腕轴的转角是课程仿真设定。
c, s = cos(radians(40)), sin(radians(40))
ROTATION = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]]) @ np.array([[-1., 0., 0.], [0., 0., -1.], [0., -1., 0.]])
POSITION = np.array([0., -.054, 0.])


def camera_pose():
    pose = np.eye(4)
    pose[:3, :3] = ROTATION @ np.stack([-X, -Y, Z], axis=1)
    # D405 网格中，背面两孔中点在光心坐标系的 (9, 0, -23) mm。
    pose[:3, 3] = POSITION + ROTATION @ (CENTER + 9*X + 23*Z) * .001
    return pose


def convert(source, output):
    """仅在准备资产时转换。为相机外壳的两个圆角局部让位，保留原始文件。"""
    import gmsh
    gmsh.initialize(readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        plate, clamp = occ.importShapes(str(source))
        cutters = []
        for sign in (-1, 1):
            start = CENTER + sign*15.5*X + 15*Y - .01*Z
            cutters.append((3, occ.addCylinder(*start, *(10.02*Z), 6.35)))
        modified, _ = occ.cut([plate], cutters)
        occ.synchronize()
        if len(modified) != 1 or len(gmsh.model.getEntities(3)) != 2:
            raise ValueError("支架转换后的零件数量异常")
        gmsh.option.setNumber("Mesh.Binary", 1)
        gmsh.option.setNumber("Mesh.MeshSizeMax", 1.15)
        gmsh.option.setNumber("Mesh.MeshSizeMin", .22)
        gmsh.option.setNumber("Mesh.Algorithm", 5)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(output))
    finally:
        gmsh.finalize()
