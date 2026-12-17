# 随章仿真实验的第三方资产

本清单覆盖 SO-101、宇树 R1-7A 和马克笔场景。课程组于 2026 年 12 月 17 日核对了 R1-7A 的资产来源。第三方模型、数据、影像和软件各自适用上游条款。

## 运行实验时下载的模型

| 模型 | 来源与版本 | 本仓库提供的内容 | 许可与发布范围 |
|---|---|---|---|
| SO-101 | Google DeepMind [MuJoCo Menagerie 中的 The Robot Studio SO-101](https://github.com/google-deepmind/mujoco_menagerie/tree/98a70c569c4c1b6da467a20012f766ee1f8dc521/robotstudio_so101) | [下载脚本](experiments/robots/so101/fetch_model.py)和[固定版本及校验清单](experiments/robots/so101/model-source.json)。学员从上游下载模型和许可文件 | 模型目录采用 [Apache-2.0](https://github.com/google-deepmind/mujoco_menagerie/blob/98a70c569c4c1b6da467a20012f766ee1f8dc521/robotstudio_so101/LICENSE) |
| R1-7A 机械臂和 Dex1-1 夹爪网格 | 宇树 [unitree_ros 机械臂目录](https://github.com/unitreerobotics/unitree_ros/tree/42af0795621533717003885bdcbe1c88266a1ce4/robots/r1_7a_description/meshes)和[夹爪所在的 G1 目录](https://github.com/unitreerobotics/unitree_ros/tree/42af0795621533717003885bdcbe1c88266a1ce4/robots/g1_description/meshes) | [下载脚本](simulation/unitree-r17a/assets.py)按 [SHA-256 清单](simulation/unitree-r17a/sha256.json)校验 8 个机械臂网格和 5 个夹爪网格。仓库不包含 STL 原件 | [上游 BSD-3-Clause 许可](https://github.com/unitreerobotics/unitree_ros/blob/42af0795621533717003885bdcbe1c88266a1ce4/LICENSE) · [随课程提供的许可全文](simulation/unitree-r17a/LICENSE.unitree_ros) |
| R1-7A 仿真场景 | 宇树 [R1-7A 仓库的 scene.xml](https://github.com/unitreerobotics/R1-7A/blob/e2faf3ec17f589db2139c51b020592a4a05f836b/assets/r1arm/scene.xml) | 脚本按需下载，运行时在内存中替换示例物体、调整仿真设置并添加腕部相机。仓库不包含原始或修改后的场景文件 | [该版本说明](https://github.com/unitreerobotics/R1-7A/blob/e2faf3ec17f589db2139c51b020592a4a05f836b/README.md)注明根目录未提供许可证。未查到该文件的单独许可 |

上述 13 个网格的版权归 HangZhou YuShu TECHNOLOGY CO.,LTD.（Unitree Robotics，2016–2022）所有。如再分发这些网格，请按 BSD-3-Clause 条款保留版权声明、许可条件和免责声明。未经事先书面许可，不得使用权利人或贡献者的名义为衍生产品背书或推广。

教程中的仿真截图、动图和视频由课程组自行渲染。上表的 BSD-3-Clause 许可仅对应来自 `unitree_ros` 的网格。我们未查到涵盖整套场景渲染输出的单独条款。

<a id="d405"></a>

### 腕部相机和支架

[R1-7A 马克笔场景](docs/simulation/unitree-r17a/index.md)的相机外壳取自 MuJoCo Menagerie 中 [I2RT YAM 的 D405 和支架](https://github.com/google-deepmind/mujoco_menagerie/tree/c78175e250ba36b0c131b8886bdce64eb77bb22a/i2rt_yam)，文件为 `assets/linear_4310/d405_wrist_linear_4310.stl`。上游标注 Copyright (c) 2025 i2rt robotics，采用 [MIT 许可](https://github.com/google-deepmind/mujoco_menagerie/blob/c78175e250ba36b0c131b8886bdce64eb77bb22a/i2rt_yam/LICENSE)。[下载脚本](simulation/unitree-r17a/assets.py)按[固定版本](simulation/unitree-r17a/camera-source.json)从上游下载网格和许可文件，校验后保存在本地。仿真只取该网格中的机身和镜片，分别设置颜色。

灰色支架取自宇树为 G1 Dex1-1 发布的 [D405 支架说明](https://github.com/unitreerobotics/xr_teleoperate/blob/7e5026e4732cf166bcd1210d7958a75575d5fc95/Device.md#523-g1-wrist-realsense-d405)及[原始 STEP](https://drive.google.com/file/d/1YmQHXSf-elHDRNwJMGQlAI7aqd9TGmN5/view)。未查到该外链文件适用[项目 Apache-2.0 许可](https://github.com/unitreerobotics/xr_teleoperate/blob/7e5026e4732cf166bcd1210d7958a75575d5fc95/LICENSE)的明确说明。准备资产时从上游下载原件，[转换脚本](simulation/unitree-r17a/dex1_mount.py)在本地为外壳的两个圆角留出空间。原始 STEP 和转换后的网格均不随仓库分发。

## 随仓库提供的标定数据

宇树科技在 [Unitree RobotSkills](https://github.com/unitreerobotics/unitree_robotskills/blob/792580f049a14448b479454ad314b259b59c9167/README.md) 中发布了 [JR0002 样机标定示例](https://github.com/unitreerobotics/unitree_robotskills/blob/792580f049a14448b479454ad314b259b59c9167/skills/r17a-marker-sort/config/calib.example.json)。课程组从示例中提取图像大小、相机模型、内参、畸变和相机到 Link7 的变换，保留这五项原值，省略关节零偏、标定板和误差统计等字段。

分发[标定数据](simulation/unitree-r17a/calibration/jr0002.json)时，请一并保留[上游 Apache-2.0 许可全文](simulation/unitree-r17a/calibration/LICENSE)、来源和修改说明。单独打包实验时也要带上这些文件。涉及 Apache-2.0 材料的再分发，按[第 4 条](https://www.apache.org/licenses/LICENSE-2.0)保留适用声明、标注改动，并随附上游要求保留的 NOTICE 内容（如有）。

## 场景参数与演示素材

课程组独立编写了[马克笔和笔盒生成器](https://github.com/robots-hub/simulation-assets/blob/defd3b1cda9c887be1bd56cafe8ee68f6ac83dad/simulation_assets/objects/markers.py)，由 Bo Kang（robotshub）在 [simulation-assets](https://github.com/robots-hub/simulation-assets) 公开维护。教程按[版本清单](simulation/unitree-r17a/marker-source.json)下载固定提交中的代码和场景配置，逐个核对文件的 SHA-256。

按[资产库许可](https://github.com/robots-hub/simulation-assets/blob/defd3b1cda9c887be1bd56cafe8ee68f6ac83dad/LICENSE)，生成器代码采用 Apache-2.0，原创模型、场景预设和贴图采用 CC BY-NC-SA 4.0。导出文件中包含的原创资产也适用后者。分享时请保留署名、来源和许可链接，注明改动。机械臂网格和仿真场景的许可情况见上表。

下列资料用于选择参数、观察任务和核对外观。

| 资料 | 用途和处理方式 |
|---|---|
| Calli 等人的 [YCB 物体参数表，编号 040](https://people.eecs.berkeley.edu/~pabbeel/papers/2015-RAM-YCB-object-set.pdf#page=7) | 取 15.8 g 作为默认质量。未引入扫描模型 |
| NVIDIA RoboLab 的 [YCB 白板笔](https://github.com/NVlabs/RoboLab/blob/364f1b8888b6e15f45a87bc918f815cc5ac845ab/assets/objects/ycb/dry_erase_marker.usd) | [落笔测试](https://github.com/robots-hub/simulation-assets/blob/defd3b1cda9c887be1bd56cafe8ee68f6ac83dad/tests/test_marker_scene.py)取 20 g 作对照。未引入 USD、网格、贴图或任务代码。若以后分发该模型，按[该目录的 MIT 许可](https://github.com/NVlabs/RoboLab/blob/364f1b8888b6e15f45a87bc918f815cc5ac845ab/assets/objects/ycb/LICENSE)保留 Yu Xiang 的版权及许可声明 |

两档质量均为工程参考值，得力单笔的质量仍待实测。几何尺寸、摩擦假设和落笔对照见[建模记录](https://github.com/robots-hub/simulation-assets/blob/defd3b1cda9c887be1bd56cafe8ee68f6ac83dad/simulation_assets/scenes/marker_sort/README.md)。仿真引擎 [MuJoCo](https://github.com/google-deepmind/mujoco/blob/3.8.1/LICENSE) 采用 Apache-2.0，按[课程依赖清单](experiments/requirements.txt)安装。
