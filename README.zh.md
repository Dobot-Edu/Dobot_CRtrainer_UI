# CRtrainer 单臂工作台

[中文](README.zh.md) | [English](README.md)

![Ubuntu](https://img.shields.io/badge/OS-Ubuntu-E95420?logo=ubuntu&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.11%20%2F%203.12-3776AB?logo=python&logoColor=white)
![Node.js](https://img.shields.io/badge/Node.js-22.12%2B-43853D?logo=nodedotjs&logoColor=white)
![LeRobot](https://img.shields.io/badge/LeRobot-v3-F9C642)
![Dobot CR5A](https://img.shields.io/badge/Dobot-CR5A-0054C6)
![RealSense](https://img.shields.io/badge/RealSense-Top%20%2B%20Wrist-0877F9)
![ACT and Pi0.5](https://img.shields.io/badge/Policy-ACT%20%2F%20Pi0.5-6953B8)

通过 Dynamixel 主手遥操 Dobot CR5A，用顶视和腕视相机采集轨迹。工作台支持 LeRobot v3 数据转换、ACT 和 π0.5 训练与推理。

如需使用 VR 遥操，请参考 [Dobot-Edu/Dobot_CRtrainer](https://github.com/Dobot-Edu/Dobot_CRtrainer)。

![单臂采集、数据转换、训练和模型推理](operator_ui/public/assets/workflow-crtrainer.png)

| 策略 | 工作站训练 | SSH 远程训练 | 工作站推理 |
| --- | --- | --- | --- |
| ACT | 支持 | 支持 | 支持 |
| π0.5 | 禁用 | 支持，需要预训练权重 | 支持 RTC 和语言提示词 |

## 部署篇

### 1. 准备环境

推荐 Ubuntu 24.04 LTS。安装 Git、Python 3.10+、Conda 和适配 [PyTorch](requirements.txt) 的 NVIDIA 驱动。

### 2. 安装依赖

前端需要 Node.js 22.12+ 和 npm。使用 [nvm](https://github.com/nvm-sh/nvm) 安装时运行以下命令。

```bash
nvm install 22
nvm use 22
```

在项目根目录安装两个 Conda 环境。若 Conda 不在 `$HOME/miniforge3`，先设置 `CONDA_ROOT`。

```bash
bash install_env/install_dobot_crtrainer.sh
bash install_env/install_dobot_lerobot.sh
```

### 3. 启动工作台

```bash
bash operator_ui/start_ui.sh
```

打开 [本机工作台](http://127.0.0.1:4173/)，在「工作台设置」中选择 `dobot-crtrainer` 用于采集，选择 `dobot-lerobot` 用于转换、训练和推理。

### 4. 接入设备

设备配置保存在 [teleop.ini](dobot_config/teleop.ini)。首次使用时，按现场设备核对机械臂 IP、主手标定、工作空间和初始位姿，在「工作台设置」中填写顶视和腕视相机序列号。

网页保存配置会更新该文件，旧配置备份在 `outputs/config_backups/`。提交前请检查现场参数。

## 平台使用篇

### 1. 数据采集

![数据采集，按编号完成主手设置、目录选择、双相机预览和采集](operator_ui/docs/platform-usage/collection.png)

1. 点击「串口识别」。首次接入或更换主手时，先用「主手调试」检查按键，再按[标定说明](data_collection/WORKFLOW.md)锁定主手、张开夹爪，在「主手标定」中读取并保存偏移量。
2. 「数据集保存目录」选父目录，另填「数据集名称」。采集频率为 30 Hz，任务提示词可留空。轨迹保存在 `父目录/数据集名称/episodes/`。
3. 点击「启动预览」，核对顶视和腕视画面。确认运动范围内无人、无障碍物后，点击「开始采集」并确认，工作台会连接并使能机械臂。
4. 长按 A 键开始对齐或停止跟随，对齐后短按 A 键锁定或解锁主手。短按 B 键开始或结束一条轨迹。整场结束后点击「停止采集」。

![采集记录，查看轨迹并将不需要的记录移入回收站](operator_ui/docs/platform-usage/collection-records.png)

在「采集记录」中核对轨迹编号，点击垃圾桶图标可将已保存的轨迹移入系统回收站。

### 2. 数据转换

![数据转换，选择 episodes、输出目录、帧率和提示词并检查进度](operator_ui/docs/platform-usage/conversion.png)

1. 「原始数据目录」选 `episodes/`，「输出数据集目录」填一个新目录，帧率与采集时保持一致。
2. 选择「单任务」并填写提示词，或按需选择「质检分段」。点击「开始转换」，在右侧查看进度。

### 3. 模型训练

**本地 ACT 训练**

![本地 ACT 训练，选择策略、数据集、实验目录和训练参数](operator_ui/docs/platform-usage/training.png)

1. 选择 ACT 和「本地训练」，选择转换后的 LeRobot 数据集，填写实验名称和输出目录。
2. 设置批大小、训练步数和动作块长度，点击「启动训练」。在「训练监控」查看进度和 Loss 曲线。

**远程 ACT 和 π0.5 训练**

![远程训练，配置 SSH 和远程环境、上传数据集并下载权重](operator_ui/docs/platform-usage/training-remote.png)

1. 在服务器上准备项目和 `dobot-lerobot` 环境。填写 SSH 信息，选择远程 Python 和项目目录，点击「测试连接」。
2. 上传或选择远程数据集，填写实验名称和输出目录。π0.5 仅支持远程训练，还需选择预训练权重目录。
3. 点击「启动训练」。完成后点击「下载权重」，选择检查点中的 `pretrained_model/` 和本机保存父目录。

### 4. 模型推理

![模型推理，检查相机、模型权重、起始位姿和运行条件](operator_ui/docs/platform-usage/inference.png)

1. 预览两路相机，选择 ACT 或 π0.5 和对应的 `pretrained_model/` 目录。π0.5 的提示词模式应与训练时一致。
2. 需要从数据集起点开始时，关联或选择 `doc/state_center.json` 并预览位姿。点击「运行前检查」，通过后确认路径安全，再点击「启动推理」。

![机械臂工具，重置到标定位姿或读取并复现一条原始轨迹](operator_ui/docs/platform-usage/robot-tools.png)

「重置机械臂」要求机械臂已使能，会初始化夹爪并回到标定位姿。复现时选择一条 `episode_*`，点击「读取轨迹」，确认起点对齐、路径畅通后点击「开始复现」。复现时夹爪保持原状。

工作台会记住表单内容，SSH 密码除外。可在「工作台设置」中点击「清空记忆」。详见[工作台说明](operator_ui/README.md)。

## 代码使用篇

从项目根目录运行命令，将 `< >` 内的内容连同尖括号换成实际值。运行真机脚本前，先停止网页任务和相机预览。

### 1. 数据采集

**识别串口**

```bash
conda activate dobot-crtrainer
python data_collection/1_find_port.py
```

**调试主手**

```bash
python data_collection/3_just_buttonA.py
```

短按 A 键解锁，摆好标定姿态并完全张开夹爪，再短按 A 键锁定。按 `Ctrl+C` 退出后主手保持锁定。

**标定主手**

```bash
python data_collection/2_get_offset.py
```

默认只读取关节角。需要重新标定时，确认主手已按[标定流程](data_collection/WORKFLOW.md)锁定，再追加 `--calibrate --confirm` 保存。

**检查从臂状态**

```bash
python data_collection/launch_nodes.py --skip-pose-init
```

[初始化脚本](data_collection/launch_nodes.py)加 `--skip-pose-init` 只读状态。省略该参数会使能并移动机械臂，还会测试已启用的夹爪。

**启动采集**

![采集脚本，dry-run 控制使能和执行开关，task 指定任务名](operator_ui/docs/code-usage/run-control.png)

用[采集脚本](data_collection/run_control.py#L21-L36)的 `--task` 指定任务名，先检查主手输入。

```bash
python data_collection/run_control.py --dry-run --no-gripper --task "<任务名>"
```

**去掉 `--dry-run --no-gripper` 会启用真机和夹爪控制，默认速度因子为 100%。** 确认姿态、限位和现场安全后再运行。A、B 键用法与网页一致。

### 2. 数据转换

![转换脚本，默认目录、任务名、质检分段开关和数据帧率](operator_ui/docs/code-usage/convert-dataset.png)

在[转换脚本](data_collection/convert_to_lerobot.py#L42-L104)中，`--dataset-dir` 填数据集父目录，`--task` 填任务名。单任务转换使用固定提示词。

```bash
conda activate dobot-lerobot
python data_collection/convert_to_lerobot.py \
  --dataset-dir "<数据集父目录>" --task "<任务名>" --output-dir "<输出目录>" \
  --repo-id "local/<输出目录名>" --use-videos \
  --no-cosmetics-stage-labels --task-prompt "<任务提示词>"
```

### 3. 模型训练

**ACT 训练**

![ACT 训练，数据集路径、实验名、训练步数、日志与保存间隔](operator_ui/docs/code-usage/train-act.png)

在 `dobot-lerobot` 环境中运行 [ACT 训练脚本](ModelTrain/train_act.py#L294-L298)，选择转换后的数据集和新的输出目录。

```bash
python ModelTrain/train_act.py --dataset-root "<训练数据集目录>" --output-dir "<输出目录>"
```

**π0.5 训练**

![π0.5 训练，策略入口、SSH 会话检查和预训练权重路径](operator_ui/docs/code-usage/train-pi05.png)

通过 SSH 登录训练服务器，激活 `dobot-lerobot`，运行 [π0.5 训练脚本](ModelTrain/train_pi0.5.py#L2-L5)。所有路径均使用服务器上的目录。

```bash
python ModelTrain/train_pi0.5.py --dataset-root "<训练数据集目录>" \
  --output-dir "<输出目录>" --pretrained-path "<预训练权重目录>"
```

### 4. 模型推理

在工作站激活 `dobot-lerobot`。两种策略都支持本机推理，只有显式传入 `--execute` 才会请求机械臂运动。

**ACT 推理**

![ACT 推理脚本，权重、计算设备、起始位姿和检查开关](operator_ui/docs/code-usage/inference-act.png)

[ACT 脚本](Run_Inference/run_inference_act.py#L20-L27)使用 `--check-only` 检查权重，运行推理时去掉该参数。

```bash
python Run_Inference/run_inference_act.py --checkpoint "<模型权重目录>" --check-only
```

**π0.5 推理**

![π0.5 推理，提示词模式、预设起点、RTC 和执行参数](operator_ui/docs/code-usage/inference-pi05.png)

在 [π0.5 脚本](Run_Inference/run_inference_pi05.py#L64-L74)中核对 `TASK_MODE`、`TASK_PROMPT` 和[起始位姿](Run_Inference/run_inference_pi05.py#L125-L127)。单任务使用 `fixed` 模式。

```bash
python Run_Inference/run_inference_pi05.py --checkpoint "<模型权重目录>"
```

### 5. 机械臂重置和轨迹复现

**回到采集初始化位姿**

```bash
conda activate dobot-crtrainer
python scripts/restore_initial_pose.py --dry-run
```

[重置脚本](scripts/restore_initial_pose.py)默认只读。执行复位前，确认机械臂已使能，核对目标位姿和速度，再将 `--dry-run` 替换为 `--execute`。

**复现一条采集轨迹**

![轨迹复现脚本，先读取帧数与起始关节角，再判断是否执行](operator_ui/docs/code-usage/replay-trajectory.png)

```bash
python scripts/replay_trajectory.py "<单条轨迹目录>"
```

[复现脚本](scripts/replay_trajectory.py#L99-L107)默认显示帧数和起始关节角。确认起点对齐、路径畅通后，追加 `--execute` 复现。

## 测试与许可

```bash
conda activate dobot-crtrainer
python -B -m unittest discover -s tests
npm ci --prefix operator_ui
npm test --prefix operator_ui
npm run build --prefix operator_ui
```

项目采用 [MIT 许可](LICENSE)。工作台改编自 [Dobot Xtrainer](https://github.com/Dobot-Edu/dobot_xtrainer)，见[界面许可](operator_ui/LICENSE)。内置的 [LeRobot](ModelTrain/lerobot-main/) 保留其 [Apache 2.0 许可](ModelTrain/lerobot-main/LICENSE)。
